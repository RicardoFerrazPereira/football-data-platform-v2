# =============================================================================
# collect_lineups.py
# =============================================================================
# Coleta as escalações das partidas do SofaScore utilizando Playwright.
#
# Fluxo:
#   matches.parquet
#        ↓
#   filtro por ano
#        ↓
#   seleção opcional por --limit ou --match-id
#        ↓
#   consulta ao endpoint de escalações
#        ↓
#   JSON bruto em data/raw/lineups
#
# O processo é incremental:
# - escalações confirmadas com jogadores são ignoradas;
# - escalações provisórias são consultadas novamente;
# - arquivos sem jogadores permanecem como pendentes;
# - respostas vazias não substituem arquivos anteriores com jogadores;
# - arquivos JSON são gravados atomicamente.
#
# Uso:
#   python .\scripts\extract\collect_lineups.py 2026
#
# Teste limitado:
#   python .\scripts\extract\collect_lineups.py 2026 --limit 5
#
# Teste de uma partida específica:
#   python .\scripts\extract\collect_lineups.py 2026 --match-id 15235414
# =============================================================================


# =============================================================================
# IMPORTS
# =============================================================================

import argparse
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import pandas as pd
from playwright.sync_api import sync_playwright


# =============================================================================
# LOGGING
# =============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)


# =============================================================================
# CONFIGURAÇÕES
# =============================================================================

PROJECT_ROOT = Path(__file__).resolve().parents[2]

BASE_URL = "https://www.sofascore.com/api/v1/event"

MATCHES_PATH = (
    PROJECT_ROOT / "data" / "processed" / "matches.parquet"
)

SAVE_PATH = (
    PROJECT_ROOT / "data" / "raw" / "lineups"
)

DEFAULT_FILTER_YEAR = 2026

HEADLESS = True

SLEEP_BETWEEN_REQUESTS = 2
MAX_RETRIES = 3
NAVIGATION_TIMEOUT = 30_000


# =============================================================================
# EXCEÇÕES PERSONALIZADAS
# =============================================================================

class FatalHTTPError(Exception):
    """Erro HTTP que deve interromper imediatamente a coleta."""


class NonRetryableHTTPError(Exception):
    """Erro HTTP que não deve ser repetido."""


class CollectionError(Exception):
    """Erro técnico que pode ser submetido à política de retry."""


# =============================================================================
# ARGUMENTOS DA LINHA DE COMANDO
# =============================================================================

def parse_arguments() -> argparse.Namespace:
    """
    Lê e valida os argumentos fornecidos pela linha de comando.

    --match-id tem prioridade sobre --limit.
    """

    parser = argparse.ArgumentParser(
        description="Coleta escalações das partidas do SofaScore."
    )

    parser.add_argument(
        "year",
        nargs="?",
        type=int,
        default=DEFAULT_FILTER_YEAR,
        help=f"Ano das partidas. Padrão: {DEFAULT_FILTER_YEAR}.",
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limita a quantidade de partidas processadas.",
    )

    parser.add_argument(
        "--match-id",
        type=int,
        default=None,
        help="Processa exclusivamente uma partida específica.",
    )

    parser.add_argument(
        "--team-id",
        type=int,
        default=None,
        help="Filtra partidas de um clube específico pelo ID.",
    )

    args = parser.parse_args()

    if not 1 <= args.year <= 9999:
        parser.error("O ano deve estar entre 1 e 9999.")

    if args.limit is not None and args.limit <= 0:
        parser.error("--limit deve ser maior que zero.")

    if args.match_id is not None and args.match_id <= 0:
        parser.error("--match-id deve ser maior que zero.")

    if args.team_id is not None and args.team_id <= 0:
        parser.error("--team-id deve ser maior que zero.")

    return args


# =============================================================================
# CARREGAMENTO DAS PARTIDAS
# =============================================================================

def load_matches(year: int) -> pd.DataFrame:
    """
    Carrega as partidas e filtra pelo ano informado.

    Valida os campos essenciais, remove registros inválidos,
    elimina duplicidades e ordena cronologicamente.
    """

    if not MATCHES_PATH.exists():
        raise FileNotFoundError(
            f"Arquivo de partidas não encontrado: {MATCHES_PATH}\n"
            "Execute primeiro a transformação das partidas."
        )

    df = pd.read_parquet(MATCHES_PATH)

    logger.info("Matches carregados: %s", len(df))

    required_columns = {
        "match_id",
        "match_date",
    }

    missing_columns = required_columns - set(df.columns)

    if missing_columns:
        raise ValueError(
            "Colunas obrigatórias ausentes no arquivo de partidas: "
            f"{sorted(missing_columns)}"
        )

    # Normaliza as datas para garantir consistência no filtro por ano.
    df["match_date"] = pd.to_datetime(
        df["match_date"],
        utc=True,
        errors="coerce",
    )

    invalid_dates = df["match_date"].isna().sum()

    if invalid_dates:
        logger.warning(
            "Partidas descartadas por data inválida: %s",
            invalid_dates,
        )

    df = df[df["match_date"].notna()].copy()

    # Filtra pelo ano solicitado.
    df = df[df["match_date"].dt.year == year].copy()

    # Remove partidas sem identificador.
    df = df[df["match_id"].notna()].copy()

    # Normaliza os identificadores numéricos.
    numeric_ids = pd.to_numeric(
        df["match_id"],
        errors="coerce",
    )

    valid_ids = (
        numeric_ids.notna()
        & (numeric_ids > 0)
        & (numeric_ids % 1 == 0)
    )

    invalid_ids = (~valid_ids).sum()

    if invalid_ids:
        logger.warning(
            "Partidas descartadas por Match ID inválido: %s",
            invalid_ids,
        )

    df = df.loc[valid_ids].copy()

    df["match_id"] = numeric_ids.loc[valid_ids].astype("int64")

    # Evita requisições duplicadas.
    df = df.drop_duplicates(
        subset=["match_id"],
        keep="first",
    )

    # Ordena cronologicamente.
    df = df.sort_values(
        by=["match_date", "match_id"],
        ascending=[True, True],
    ).reset_index(drop=True)

    logger.info(
        "Matches selecionados para %s: %s",
        year,
        len(df),
    )

    return df


# =============================================================================
# CONTAGEM DE JOGADORES
# =============================================================================

def count_players(data: dict[str, Any]) -> int:
    """
    Conta os jogadores das escalações mandante e visitante.

    São considerados:
    - players;
    - substitutes.

    A função aceita estruturas incompletas porque o SofaScore
    pode retornar escalações provisórias.
    """

    total_players = 0

    for side in ("home", "away"):

        team_data = data.get(side)

        if not isinstance(team_data, dict):
            continue

        players = team_data.get("players", [])

        if isinstance(players, list):
            total_players += len(players)

        substitutes = team_data.get("substitutes", [])

        if isinstance(substitutes, list):
            total_players += len(substitutes)

    return total_players


# =============================================================================
# VALIDAÇÃO ESTRUTURAL DO JSON
# =============================================================================

def is_valid_lineup_json(data: Any) -> bool:
    """
    Verifica se o conteúdo possui uma estrutura mínima válida.

    Não exige jogadores: uma resposta sem escalações pode ser
    válida quando os dados ainda não foram disponibilizados.
    """

    if not isinstance(data, dict):
        return False

    # Pelo menos um dos lados precisa existir.
    if "home" not in data and "away" not in data:
        return False

    # Quando presentes, os lados devem ser objetos.
    for side in ("home", "away"):

        if side in data and not isinstance(data[side], dict):
            return False

    return True


# =============================================================================
# CARREGAMENTO DE JSON EXISTENTE
# =============================================================================

def load_existing_json(
    output_file: Path,
) -> tuple[bool, dict[str, Any] | None]:
    """
    Carrega e valida um JSON de escalação existente.

    Retorna:
        (True, data): arquivo existente e estruturalmente válido.
        (False, None): arquivo inexistente ou inválido.
    """

    if not output_file.exists():
        return False, None

    try:
        with output_file.open(
            "r",
            encoding="utf-8",
        ) as file:

            data = json.load(file)

    except (
        OSError,
        json.JSONDecodeError,
        UnicodeDecodeError,
    ) as exc:

        logger.warning(
            "Arquivo JSON inválido: %s | Erro: %s",
            output_file,
            exc,
        )

        return False, None

    if not is_valid_lineup_json(data):

        logger.warning(
            "Arquivo JSON com estrutura inválida: %s",
            output_file,
        )

        return False, None

    return True, data


# =============================================================================
# REQUISIÇÃO DE UMA ESCALAÇÃO
# =============================================================================


def fetch_lineup(
    page: Any,
    match_id: int,
) -> dict[str, Any] | None:
    """
    Consulta o endpoint de escalações de uma partida.

    Retorna:
        dict: resposta JSON válida.
        None: HTTP 404.

    Levanta:
        FatalHTTPError: HTTP 403 ou 429.
        NonRetryableHTTPError: outros erros HTTP 4xx.
        CollectionError: falhas técnicas e erros HTTP 5xx.

    Diagnóstico:
        Quando recebe HTTP 403, registra informações da resposta
        para ajudar a identificar a origem da recusa de acesso.
    """

    url = f"{BASE_URL}/{match_id}/lineups"

    try:
        response = page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=NAVIGATION_TIMEOUT,
        )

    except Exception as exc:
        raise CollectionError(
            f"Erro de navegação no Match ID {match_id}: {exc}"
        ) from exc

    if response is None:
        raise CollectionError(
            f"Nenhuma resposta HTTP para Match ID {match_id}."
        )

    status = response.status

    # -------------------------------------------------------------------------
    # DIAGNÓSTICO HTTP 403
    # -------------------------------------------------------------------------
    # Registra informações da resposta para identificar possíveis restrições
    # de acesso, páginas de proteção ou recusas do servidor.
    #
    # Por segurança, somente cabeçalhos selecionados são registrados.
    # Cookies e cabeçalhos de autenticação não são coletados.
    # -------------------------------------------------------------------------

    if status == 403:

        headers = response.headers

        logger.error("=" * 60)
        logger.error("DIAGNÓSTICO HTTP 403")
        logger.error("=" * 60)

        logger.error("Match ID: %s", match_id)
        logger.error("URL consultada: %s", response.url)
        logger.error("Status HTTP: %s", status)

        diagnostic_headers = (
            "content-type",
            "server",
            "retry-after",
            "cf-ray",
            "via",
            "x-cache",
            "date",
            "x-request-id",
        )

        for header_name in diagnostic_headers:

            header_value = headers.get(header_name)

            if header_value:
                logger.error(
                    "Cabeçalho %s: %s",
                    header_name,
                    header_value,
                )

        # Tenta ler o corpo da resposta para identificar se o servidor
        # devolveu JSON, HTML ou alguma mensagem de proteção.
        try:
            response_body = response.text()

            # Limita o tamanho do conteúdo registrado no log.
            if len(response_body) > 1500:
                response_body = (
                    response_body[:1500]
                    + "\n[CONTEÚDO TRUNCADO — LIMITE DE 1500 CARACTERES]"
                )

        except Exception as exc:
            response_body = (
                f"Não foi possível ler o corpo da resposta: {exc}"
            )

        logger.error("Corpo da resposta:")
        logger.error("%s", response_body)

        logger.error("=" * 60)
        logger.error("FIM DO DIAGNÓSTICO HTTP 403")
        logger.error("=" * 60)

    # -------------------------------------------------------------------------
    # HTTP 200: processa o JSON.
    # -------------------------------------------------------------------------

    if status == 200:

        try:
            data = response.json()

        except Exception as exc:
            raise CollectionError(
                f"Resposta não pôde ser convertida para JSON "
                f"(Match ID {match_id})."
            ) from exc

        if not is_valid_lineup_json(data):
            raise CollectionError(
                f"JSON de escalação inválido (Match ID {match_id})."
            )

        return data

    # -------------------------------------------------------------------------
    # HTTP 404: escalação não encontrada.
    # -------------------------------------------------------------------------

    if status == 404:
        return None

    # -------------------------------------------------------------------------
    # HTTP 403/429: interrompe a coleta por bloqueio ou restrição de acesso.
    # -------------------------------------------------------------------------

    if status in (403, 429):
        raise FatalHTTPError(
            f"HTTP {status} — acesso negado ou limite de requisições "
            f"atingido (Match ID {match_id})."
        )

    # -------------------------------------------------------------------------
    # Outros erros HTTP 4xx não são repetidos.
    # -------------------------------------------------------------------------

    if 400 <= status < 500:
        raise NonRetryableHTTPError(
            f"HTTP {status} para Match ID {match_id}."
        )

    # -------------------------------------------------------------------------
    # Erros HTTP 5xx podem ser temporários.
    # -------------------------------------------------------------------------

    if 500 <= status < 600:
        raise CollectionError(
            f"HTTP {status} para Match ID {match_id}."
        )

    raise CollectionError(
        f"Status HTTP inesperado {status} "
        f"para Match ID {match_id}."
    )


# =============================================================================
# RETRY DA CONSULTA
# =============================================================================

def fetch_with_retry(
    page: Any,
    match_id: int,
) -> tuple[str, dict[str, Any] | None]:
    """
    Executa a consulta aplicando a política de retry.

    Retorna:
        ("ok", data): consulta realizada com sucesso.
        ("not_found", None): HTTP 404.
        ("error", None): falha não recuperável para a partida.

    Erros 403/429 são propagados para interromper a execução.
    """

    for attempt in range(1, MAX_RETRIES + 1):

        try:
            data = fetch_lineup(
                page,
                match_id,
            )

            if data is None:
                return "not_found", None

            return "ok", data

        except FatalHTTPError:
            raise

        except NonRetryableHTTPError as exc:

            logger.error(
                "Erro não recuperável | Match ID: %s | %s",
                match_id,
                exc,
            )

            return "error", None

        except CollectionError as exc:

            logger.warning(
                "Tentativa %s/%s falhou | Match ID: %s | %s",
                attempt,
                MAX_RETRIES,
                match_id,
                exc,
            )

            if attempt < MAX_RETRIES:

                wait_seconds = 2 ** (attempt - 1)

                logger.info(
                    "Aguardando %s segundo(s) antes da nova tentativa...",
                    wait_seconds,
                )

                time.sleep(wait_seconds)

            else:

                logger.error(
                    "Todas as tentativas falharam | Match ID: %s",
                    match_id,
                )

    return "error", None


# =============================================================================
# SALVAMENTO ATÔMICO
# =============================================================================

def save_json_atomic(
    data: dict[str, Any],
    output_file: Path,
) -> None:
    """
    Salva o JSON em arquivo temporário e depois substitui o definitivo.

    O arquivo temporário é removido caso ocorra uma falha durante
    a gravação ou substituição.
    """

    output_file.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temp_file = output_file.with_suffix(
        output_file.suffix + ".tmp"
    )

    try:
        with temp_file.open(
            "w",
            encoding="utf-8",
        ) as file:

            json.dump(
                data,
                file,
                ensure_ascii=False,
                indent=2,
            )

        os.replace(
            temp_file,
            output_file,
        )

    finally:
        if temp_file.exists():
            temp_file.unlink()


# =============================================================================
# PROCESSAMENTO DE UMA PARTIDA
# =============================================================================

def process_match(
    page: Any,
    match_id: int,
) -> str:
    """
    Processa uma única partida.

    Regras:
    1. Escalação confirmada com jogadores: ignora.
    2. Escalação provisória: consulta novamente.
    3. Escalação existente sem jogadores: consulta novamente.
    4. Arquivo inexistente ou inválido: realiza nova coleta.
    5. Resposta sem jogadores: mantém como pendente.
    6. Resposta vazia não substitui arquivo anterior com jogadores.

    Retorna uma categoria utilizada pelos contadores.
    """

    output_file = SAVE_PATH / f"{match_id}.json"

    file_exists, existing_data = load_existing_json(
        output_file
    )

    # Verifica se já existe uma escalação confirmada com jogadores.
    if file_exists and existing_data is not None:

        player_count = count_players(existing_data)

        confirmed = existing_data.get(
            "confirmed",
            False,
        )

        if confirmed is True and player_count > 0:

            logger.info(
                "Escalação confirmada existente — pulando | "
                "Jogadores: %s",
                player_count,
            )

            return "skipped"

        logger.info(
            "Escalação provisória existente — refazendo coleta | "
            "Jogadores atuais: %s",
            player_count,
        )

    else:

        logger.info(
            "Escalação inexistente ou inválida — realizando nova coleta."
        )

    # Consulta a escalação atualizada.
    status, data = fetch_with_retry(
        page,
        match_id,
    )

    if status == "not_found":

        logger.warning(
            "Escalação não encontrada (HTTP 404)."
        )

        return "not_found"

    if status == "error" or data is None:

        logger.error(
            "Falha técnica na coleta."
        )

        return "failed"

    player_count = count_players(data)

    confirmed = data.get(
        "confirmed",
        False,
    )

    # Resposta sem jogadores: não substitui dados anteriores úteis.
    if player_count == 0:

        if file_exists and existing_data is not None:

            existing_player_count = count_players(
                existing_data
            )

            if existing_player_count > 0:

                logger.warning(
                    "Nova resposta sem jogadores. "
                    "Arquivo anterior preservado | "
                    "Jogadores anteriores: %s",
                    existing_player_count,
                )

                return "pending"

        save_json_atomic(
            data,
            output_file,
        )

        logger.warning(
            "Escalação salva como pendente — sem jogadores."
        )

        return "pending"

    # Há jogadores: salva a resposta.
    save_json_atomic(
        data,
        output_file,
    )

    if file_exists:

        logger.info(
            "Escalação atualizada | Jogadores: %s | Confirmada: %s",
            player_count,
            confirmed,
        )

        return "updated"

    logger.info(
        "Nova escalação coletada | Jogadores: %s | Confirmada: %s",
        player_count,
        confirmed,
    )

    return "new"


# =============================================================================
# FUNÇÃO PRINCIPAL
# =============================================================================

def main() -> None:
    """Executa o processo completo de coleta de escalações."""

    args = parse_arguments()

    logger.info("=" * 60)
    logger.info("COLETA DE ESCALAÇÕES")
    logger.info("=" * 60)

    logger.info("Ano selecionado: %s", args.year)
    logger.info("Diretório de saída: %s", SAVE_PATH)

    # Carrega as partidas do ano solicitado.
    matches = load_matches(args.year)

   # --match-id tem prioridade sobre os demais filtros.
    if args.match_id is not None:

        matches = matches[
            matches["match_id"] == args.match_id
        ].copy()

        if matches.empty:
            raise ValueError(
                f"Match ID {args.match_id} não encontrado "
                f"entre as partidas de {args.year}."
            )

        logger.info(
            "Modo de teste: match-id=%s | Partidas selecionadas: 1",
            args.match_id,
        )

    else:

        # Aplica o filtro opcional por clube.
        if args.team_id is not None:

            matches = matches[
                (matches["home_team_id"] == args.team_id)
                | (matches["away_team_id"] == args.team_id)
            ].copy()

            logger.info(
                "Filtro por clube aplicado | "
                "Team ID=%s | Partidas encontradas=%s",
                args.team_id,
                len(matches),
            )

        # Aplica o limite somente às partidas pendentes.
        if args.limit is not None:

            available_matches = len(matches)

            pending_match_ids = []

            for match_id in matches["match_id"]:

                output_file = SAVE_PATH / f"{match_id}.json"

                file_exists, existing_data = load_existing_json(
                    output_file
                )

                if file_exists and existing_data is not None:

                    confirmed = existing_data.get(
                        "confirmed",
                        False,
                    )

                    player_count = count_players(existing_data)

                    if confirmed is True and player_count > 0:
                        continue

                pending_match_ids.append(match_id)

            matches = matches[
                matches["match_id"].isin(pending_match_ids)
            ].head(args.limit).copy()

            logger.info(
                "Modo de teste: limit=%s | "
                "Partidas disponíveis=%s | "
                "Partidas pendentes=%s | "
                "Partidas selecionadas=%s",
                args.limit,
                available_matches,
                len(pending_match_ids),
                len(matches),
            )

        else:

            logger.info(
                "Modo normal | Partidas a processar: %s",
                len(matches),
            )


    if matches.empty:
        logger.warning(
            "Nenhuma partida selecionada para processamento."
        )
        return

    # Inicializa os contadores.
    counters = {
        "new": 0,
        "updated": 0,
        "skipped": 0,
        "pending": 0,
        "not_found": 0,
        "failed": 0,
    }

    # Garante que o diretório de saída exista.
    SAVE_PATH.mkdir(
        parents=True,
        exist_ok=True,
    )

    # Inicializa Playwright e administra os recursos do navegador.
    with sync_playwright() as playwright:

        browser = playwright.chromium.launch(
            headless=HEADLESS
        )

        try:
            context = browser.new_context(
                locale="pt-BR"
            )

            try:
                page = context.new_page()

                page.set_default_navigation_timeout(
                    NAVIGATION_TIMEOUT
                )

                total_matches = len(matches)

                # enumerate garante uma posição sequencial correta,
                # mesmo quando o DataFrame foi filtrado por Match ID.
                for position, row in enumerate(
                    matches.itertuples(index=False),
                    start=1,
                ):

                    match_id = int(row.match_id)

                    logger.info(
                        "[%s/%s] Match ID: %s",
                        position,
                        total_matches,
                        match_id,
                    )

                    try:
                        result = process_match(
                            page,
                            match_id,
                        )

                        counters[result] += 1

                    except FatalHTTPError:

                        logger.critical(
                            "Erro fatal encontrado. Coleta interrompida."
                        )

                        raise

                    except Exception:

                        logger.exception(
                            "Erro inesperado no Match ID %s.",
                            match_id,
                        )

                        counters["failed"] += 1

                    # Aguarda entre partidas, exceto após a última.
                    if position < total_matches:
                        time.sleep(SLEEP_BETWEEN_REQUESTS)

            finally:
                context.close()

        finally:
            browser.close()

    # Relatório final.
    logger.info("")
    logger.info("=" * 60)
    logger.info("COLETA DE ESCALAÇÕES FINALIZADA")
    logger.info("=" * 60)

    logger.info("Ano: %s", args.year)
    logger.info("Partidas processadas: %s", len(matches))
    logger.info("Novas coletas: %s", counters["new"])
    logger.info("Atualizadas: %s", counters["updated"])
    logger.info(
        "Ignoradas (escalação confirmada): %s",
        counters["skipped"],
    )
    logger.info(
        "Pendentes sem jogadores: %s",
        counters["pending"],
    )
    logger.info(
        "Não encontradas (HTTP 404): %s",
        counters["not_found"],
    )
    logger.info("Falhas técnicas: %s", counters["failed"])
    logger.info("Diretório: %s", SAVE_PATH)

    logger.info("=" * 60)


# =============================================================================
# PONTO DE ENTRADA
# =============================================================================

if __name__ == "__main__":
    main()
