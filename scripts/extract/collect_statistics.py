# =============================================================================
# collect_statistics.py
# =============================================================================
# Coleta estatísticas das partidas do SofaScore utilizando Playwright.
#
# Fluxo:
#   matches.parquet
#        ↓
#   filtro por ano
#        ↓
#   seleção opcional por --limit ou --match-id
#        ↓
#   consulta ao endpoint de estatísticas
#        ↓
#   JSON bruto em data/raw/statistics
#
# O processo é incremental:
# - arquivos JSON válidos existentes são ignorados;
# - arquivos inválidos são coletados novamente;
# - HTTP 404 é tratado como estatísticas não encontradas;
# - HTTP 403/429 interrompe a coleta;
# - erros técnicos e HTTP 5xx podem ser repetidos;
# - arquivos JSON são gravados atomicamente.
#
# Uso:
#   python scripts/extract/collect_statistics.py 2026
#
# Teste limitado:
#   python scripts/extract/collect_statistics.py 2026 --limit 5
#
# Teste de uma partida específica:
#   python scripts/extract/collect_statistics.py 2026 --match-id 15138021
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
    PROJECT_ROOT / "data" / "raw" / "statistics"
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
    """Erro HTTP 4xx que não deve ser repetido."""


class CollectionError(Exception):
    """Erro técnico que pode ser submetido à política de retry."""


# =============================================================================
# ARGUMENTOS DA LINHA DE COMANDO
# =============================================================================

def parse_arguments() -> argparse.Namespace:
    """Lê e valida os argumentos fornecidos pela linha de comando."""

    parser = argparse.ArgumentParser(
        description="Coleta estatísticas das partidas do SofaScore."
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
        help=(
            "Processa somente uma partida específica. "
            "Tem prioridade sobre --limit."
        ),
    )

    args = parser.parse_args()

    if not 1 <= args.year <= 9999:
        parser.error("O ano deve estar entre 1 e 9999.")

    if args.limit is not None and args.limit <= 0:
        parser.error("--limit deve ser maior que zero.")

    if args.match_id is not None and args.match_id <= 0:
        parser.error("--match-id deve ser maior que zero.")

    return args


# =============================================================================
# CARREGAMENTO DAS PARTIDAS
# =============================================================================

def load_matches(year: int) -> pd.DataFrame:
    """
    Carrega matches.parquet, valida as colunas e filtra pelo ano.

    Remove identificadores inválidos e duplicidades, preservando
    apenas partidas com Match ID inteiro e positivo.
    """

    if not MATCHES_PATH.exists():
        raise FileNotFoundError(
            f"Arquivo de partidas não encontrado: {MATCHES_PATH}\n"
            "Execute primeiro a transformação das partidas."
        )

    df = pd.read_parquet(MATCHES_PATH)

    logger.info(
        "Matches carregados: %s",
        len(df),
    )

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

    # Normaliza as datas para permitir o filtro por ano.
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

    # Converte os identificadores para formato numérico.
    numeric_ids = pd.to_numeric(
        df["match_id"],
        errors="coerce",
    )

    # Aceita somente identificadores inteiros e positivos.
    valid_ids = (
        numeric_ids.notna()
        & (numeric_ids > 0)
        & (numeric_ids % 1 == 0)
        & (numeric_ids <= 2**63 - 1)
    )

    invalid_ids = (~valid_ids).sum()

    if invalid_ids:
        logger.warning(
            "Partidas descartadas por Match ID inválido: %s",
            invalid_ids,
        )

    df = df.loc[valid_ids].copy()

    df["match_id"] = numeric_ids.loc[valid_ids].astype("int64")

    # Remove possíveis duplicidades.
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
# VALIDAÇÃO ESTRUTURAL DO JSON
# =============================================================================

def is_valid_statistics_json(data: Any) -> bool:
    """
    Valida a estrutura mínima da resposta do endpoint de estatísticas.

    Estrutura esperada:

        statistics
            └── period
                 └── groups
                      └── statisticsItems

    Não exige homeTotal ou awayTotal, pois esses campos não aparecem
    necessariamente em todos os indicadores.
    """

    if not isinstance(data, dict):
        return False

    statistics = data.get("statistics")

    if not isinstance(statistics, list):
        return False

    for period in statistics:

        if not isinstance(period, dict):
            return False

        if not isinstance(period.get("period"), str):
            return False

        groups = period.get("groups")

        if not isinstance(groups, list):
            return False

        for group in groups:

            if not isinstance(group, dict):
                return False

            if not isinstance(group.get("groupName"), str):
                return False

            items = group.get("statisticsItems")

            if not isinstance(items, list):
                return False

            for item in items:

                if not isinstance(item, dict):
                    return False

                required_fields = {
                    "key",
                    "name",
                    "home",
                    "away",
                }

                if not required_fields.issubset(item):
                    return False

    return True


# =============================================================================
# CARREGAMENTO DE JSON EXISTENTE
# =============================================================================

def load_existing_json(
    output_file: Path,
) -> tuple[bool, dict[str, Any] | None]:
    """
    Carrega e valida um JSON de estatísticas existente.

    Retorna:
        (True, data): arquivo válido.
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

    if not is_valid_statistics_json(data):

        logger.warning(
            "Arquivo JSON com estrutura inválida: %s",
            output_file,
        )

        return False, None

    return True, data


# =============================================================================
# REQUISIÇÃO DE ESTATÍSTICAS
# =============================================================================

def fetch_statistics(
    page: Any,
    match_id: int,
) -> dict[str, Any] | None:
    """
    Consulta as estatísticas de uma partida utilizando Playwright.

    Retorna:
        dict: resposta JSON válida.
        None: HTTP 404.

    Levanta:
        FatalHTTPError: HTTP 403 ou 429.
        NonRetryableHTTPError: outros erros 4xx.
        CollectionError: erros técnicos e HTTP 5xx.
    """

    url = f"{BASE_URL}/{match_id}/statistics"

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

    # HTTP 200: processa o JSON.
    if status == 200:

        try:
            data = response.json()

        except Exception as exc:
            raise CollectionError(
                f"Resposta não pôde ser convertida para JSON "
                f"(Match ID {match_id})."
            ) from exc

        if not is_valid_statistics_json(data):
            raise CollectionError(
                f"JSON de estatísticas com estrutura inválida "
                f"(Match ID {match_id})."
            )

        return data

    # HTTP 404: estatísticas não encontradas.
    if status == 404:
        return None

    # HTTP 403/429: interrompe a coleta.
    if status in (403, 429):
        raise FatalHTTPError(
            f"HTTP {status} para Match ID {match_id}."
        )

    # Outros erros 4xx não são repetidos.
    if 400 <= status < 500:
        raise NonRetryableHTTPError(
            f"HTTP {status} para Match ID {match_id}."
        )

    # Erros 5xx podem ser temporários.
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
        ("ok", data): sucesso.
        ("not_found", None): HTTP 404.
        ("error", None): falha não recuperável para a partida.

    HTTP 403/429 são propagados para interromper a coleta.
    """

    for attempt in range(1, MAX_RETRIES + 1):

        try:
            data = fetch_statistics(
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
    Salva o JSON utilizando arquivo temporário e substituição atômica.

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
    Processa uma partida.

    Regras:
    1. JSON existente e válido: ignora a partida.
    2. JSON inexistente: realiza nova coleta.
    3. JSON inválido: realiza nova coleta.
    4. HTTP 404: registra estatísticas não encontradas.
    5. HTTP 200 com estrutura válida: salva o JSON bruto.

    Retorna uma categoria utilizada pelos contadores.
    """

    output_file = SAVE_PATH / f"{match_id}.json"

    file_exists, existing_data = load_existing_json(
        output_file
    )

    # Arquivo existente e válido.
    if file_exists and existing_data is not None:

        logger.info(
            "Arquivo válido já existe — pulando: %s",
            output_file.name,
        )

        return "skipped"

    # Arquivo inexistente ou inválido.
    logger.info(
        "Arquivo inexistente ou inválido — realizando nova coleta."
    )

    # Consulta ao SofaScore.
    status, data = fetch_with_retry(
        page,
        match_id,
    )

    if status == "not_found":

        logger.warning(
            "Estatísticas não encontradas (HTTP 404)."
        )

        return "not_found"

    if status == "error" or data is None:

        logger.error(
            "Falha técnica na coleta."
        )

        return "failed"

    # Salva a resposta válida.
    save_json_atomic(
        data,
        output_file,
    )

    logger.info(
        "Novas estatísticas coletadas e salvas: %s",
        output_file.name,
    )

    return "new"


# =============================================================================
# FUNÇÃO PRINCIPAL
# =============================================================================

def main() -> None:
    """Executa o processo completo de coleta de estatísticas."""

    args = parse_arguments()

    logger.info("=" * 60)
    logger.info("COLETA DE ESTATÍSTICAS")
    logger.info("=" * 60)

    logger.info(
        "Ano selecionado: %s",
        args.year,
    )

    logger.info(
        "Diretório de saída: %s",
        SAVE_PATH,
    )

    # Carrega as partidas.
    matches = load_matches(
        args.year
    )

    # --match-id tem prioridade sobre --limit.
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

    elif args.limit is not None:

        available_matches = len(matches)

        matches = matches.head(
            args.limit
        ).copy()

        logger.info(
            "Modo de teste: limit=%s | "
            "Partidas disponíveis=%s | "
            "Partidas selecionadas=%s",
            args.limit,
            available_matches,
            len(matches),
        )

    else:

        logger.info(
            "Modo normal | Partidas selecionadas: %s",
            len(matches),
        )

    total_matches = len(matches)

    # Não abre o navegador se não houver partidas.
    if total_matches == 0:

        logger.warning(
            "Nenhuma partida encontrada para processamento."
        )

        return

    # Garante que o diretório de saída exista.
    SAVE_PATH.mkdir(
        parents=True,
        exist_ok=True,
    )

    # Contadores da execução.
    counters = {
        "new": 0,
        "skipped": 0,
        "not_found": 0,
        "failed": 0,
    }

    # Inicializa Playwright.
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

                # Loop principal.
                for index, row in enumerate(
                    matches.itertuples(index=False),
                    start=1,
                ):

                    match_id = int(row.match_id)

                    logger.info(
                        "[%s/%s] Match ID: %s",
                        index,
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

                    # Intervalo entre partidas.
                    if index < total_matches:

                        time.sleep(
                            SLEEP_BETWEEN_REQUESTS
                        )

            finally:
                context.close()

        finally:
            browser.close()

    # Relatório final.
    logger.info("")
    logger.info("=" * 60)
    logger.info("COLETA DE ESTATÍSTICAS FINALIZADA")
    logger.info("=" * 60)

    logger.info(
        "Ano: %s",
        args.year,
    )

    logger.info(
        "Partidas processadas: %s",
        total_matches,
    )

    logger.info(
        "Novas coletas: %s",
        counters["new"],
    )

    logger.info(
        "Arquivos existentes válidos: %s",
        counters["skipped"],
    )

    logger.info(
        "Não encontradas (HTTP 404): %s",
        counters["not_found"],
    )

    logger.info(
        "Falhas técnicas: %s",
        counters["failed"],
    )

    logger.info(
        "Diretório: %s",
        SAVE_PATH,
    )

    logger.info("=" * 60)


# =============================================================================
# PONTO DE ENTRADA
# =============================================================================

if __name__ == "__main__":
    main()
