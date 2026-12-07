import argparse
import json
import logging
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from playwright.sync_api import (
    sync_playwright,
    TimeoutError as PlaywrightTimeoutError,
)


# ============================================================
# LOGGING
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)


# ============================================================
# CONFIGURAÇÕES
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[2]

BASE_URL = "https://www.sofascore.com/api/v1"

SEASONS_PATH = (
    PROJECT_ROOT
    / "data"
    / "raw"
    / "seasons"
    / "seasons.json"
)

SAVE_PATH = PROJECT_ROOT / "data" / "raw" / "matches"
RAW_PATH = SAVE_PATH / "raw"
RAW_HISTORY_PATH = RAW_PATH / "history"
MATCHES_HISTORY_PATH = SAVE_PATH / "history"

HEADLESS = True
TIMEOUT = 60000

SLEEP_BETWEEN_PAGES = 1
SLEEP_BETWEEN_SEASONS = 1

MAX_RETRIES = 3
MAX_PAGES_PER_SEASON = 1000
EXPECTED_EVENTS_PER_PAGE = 30

# O incremental para somente após esta quantidade de páginas
# consecutivas cujos eventos já existem no consolidado.
INCREMENTAL_OVERLAP_PAGES = 2

# O incremental sempre consulta pelo menos as páginas 0 e 1,
# quando a API informa que existe uma página seguinte.
MINIMUM_INCREMENTAL_PAGES = 2


class NonRetryableHTTPError(RuntimeError):
    """Erro HTTP que não deve gerar novas tentativas."""


# ============================================================
# ARGUMENTOS
# ============================================================

def parse_arguments() -> argparse.Namespace:
    """Interpreta os argumentos de execução do coletor."""

    parser = argparse.ArgumentParser(
        description=(
            "Coleta partidas das temporadas disponíveis, "
            "com atualização incremental ou coleta completa."
        )
    )

    parser.add_argument(
        "--tournament-id",
        type=int,
        help="Limita a coleta à competição informada.",
    )

    parser.add_argument(
        "--season-id",
        type=int,
        help="Limita a coleta à temporada informada.",
    )

    parser.add_argument(
        "--full",
        action="store_true",
        help=(
            "Percorre todas as páginas das temporadas selecionadas, "
            "ignorando a regra de parada incremental."
        ),
    )

    args = parser.parse_args()

    if args.tournament_id is not None and args.tournament_id <= 0:
        parser.error("--tournament-id deve ser um inteiro positivo.")

    if args.season_id is not None and args.season_id <= 0:
        parser.error("--season-id deve ser um inteiro positivo.")

    return args


# ============================================================
# LEITURA E GRAVAÇÃO JSON
# ============================================================

def read_json(file_path: Path) -> Any:
    """Carrega um arquivo JSON."""

    with file_path.open("r", encoding="utf-8") as file:
        return json.load(file)


def save_json(data: Any, file_path: Path) -> None:
    """
    Salva um arquivo JSON de maneira atômica.

    A gravação é feita em arquivo temporário.
    Depois de concluída, substitui o arquivo definitivo.
    """

    file_path.parent.mkdir(parents=True, exist_ok=True)

    temp_file = file_path.with_suffix(
        file_path.suffix + ".tmp"
    )

    try:
        with temp_file.open("w", encoding="utf-8") as file:
            json.dump(
                data,
                file,
                ensure_ascii=False,
                indent=4,
            )

        temp_file.replace(file_path)

        logger.info("ARQUIVO SALVO: %s", file_path)

    except Exception:
        temp_file.unlink(missing_ok=True)
        raise


def save_raw_response(
    data: dict[str, Any],
    tournament_id: int,
    season_id: int,
    page_number: int,
    run_id: str,
) -> None:
    """
    Preserva a resposta da API em histórico imutável e atualiza
    o arquivo de snapshot mais recente da página.

    O histórico é gravado primeiro. Assim, a versão anterior
    nunca é perdida quando o snapshot é atualizado.
    """

    filename = (
        f"{tournament_id}_{season_id}"
        f"_page_{page_number}.json"
    )

    history_file = (
        RAW_HISTORY_PATH
        / run_id
        / filename
    )

    latest_file = RAW_PATH / filename

    save_json(data, history_file)
    save_json(data, latest_file)


# ============================================================
# CARREGAMENTO DAS TEMPORADAS
# ============================================================

def load_seasons(
    tournament_id: int | None = None,
    season_id: int | None = None,
) -> list[dict[str, Any]]:
    """
    Carrega as temporadas consolidadas pelo collect_seasons.py.

    Os filtros são aplicados depois da validação dos registros.
    Quando somente season_id é informado e ele aparece associado
    a mais de um torneio, a execução é interrompida para evitar
    uma seleção ambígua.
    """

    if not SEASONS_PATH.exists():
        raise FileNotFoundError(
            f"Arquivo de temporadas não encontrado: {SEASONS_PATH}\n"
            "Execute primeiro collect_seasons.py."
        )

    seasons = read_json(SEASONS_PATH)

    if not isinstance(seasons, list):
        raise ValueError(
            "O arquivo seasons.json não contém uma lista JSON."
        )

    if not seasons:
        raise ValueError(
            "O arquivo seasons.json está vazio."
        )

    required_fields = [
        "tournament_id",
        "tournament_name",
        "season_id",
        "season_name",
    ]

    valid_seasons = []
    seen_seasons = set()

    for season in seasons:

        if not isinstance(season, dict):
            logger.warning(
                "Registro de temporada inválido. Ignorando."
            )
            continue

        missing_fields = [
            field
            for field in required_fields
            if season.get(field) is None
        ]

        if missing_fields:
            logger.warning(
                "Temporada ignorada. Campos ausentes: %s",
                missing_fields,
            )
            continue

        try:
            current_tournament_id = int(season["tournament_id"])
            current_season_id = int(season["season_id"])

        except (TypeError, ValueError):
            logger.warning(
                "Temporada com identificadores inválidos. Ignorando."
            )
            continue

        season_key = (
            current_tournament_id,
            current_season_id,
        )

        if season_key in seen_seasons:
            logger.warning(
                "Temporada duplicada ignorada: %s",
                season_key,
            )
            continue

        # Mantém os identificadores validados em formato inteiro.
        season = dict(season)
        season["tournament_id"] = current_tournament_id
        season["season_id"] = current_season_id

        seen_seasons.add(season_key)
        valid_seasons.append(season)

    if not valid_seasons:
        raise ValueError(
            "Nenhuma temporada válida foi encontrada."
        )

    if tournament_id is not None:
        valid_seasons = [
            season
            for season in valid_seasons
            if season["tournament_id"] == tournament_id
        ]

        if not valid_seasons:
            raise ValueError(
                "Nenhuma temporada encontrada para "
                f"tournament_id={tournament_id}."
            )

        logger.info(
            "FILTRO DE COMPETIÇÃO APLICADO: tournament_id=%s",
            tournament_id,
        )

    if season_id is not None:
        valid_seasons = [
            season
            for season in valid_seasons
            if season["season_id"] == season_id
        ]

        if not valid_seasons:
            raise ValueError(
                "Nenhuma temporada encontrada para "
                f"season_id={season_id}"
                + (
                    f" e tournament_id={tournament_id}."
                    if tournament_id is not None
                    else "."
                )
            )

        logger.info(
            "FILTRO DE TEMPORADA APLICADO: season_id=%s",
            season_id,
        )

    if tournament_id is None and season_id is not None:
        tournament_ids = {
            season["tournament_id"]
            for season in valid_seasons
        }

        if len(tournament_ids) > 1:
            raise ValueError(
                f"season_id={season_id} está associado a mais de "
                "um torneio. Informe também --tournament-id."
            )

    logger.info(
        "TEMPORADAS CARREGADAS: %s",
        len(valid_seasons),
    )

    logger.info(
        "TORNEIOS REPRESENTADOS: %s",
        len({
            season["tournament_id"]
            for season in valid_seasons
        }),
    )

    return valid_seasons


# ============================================================
# CARREGAMENTO DAS PARTIDAS EXISTENTES
# ============================================================

def load_existing_matches() -> dict[int, dict[str, Any]]:
    """
    Carrega as partidas já armazenadas em matches.json.

    Qualquer registro inválido interrompe a execução. Isso evita
    regravar o consolidado depois de descartar silenciosamente
    uma linha que não pôde ser interpretada.
    """

    matches_file = SAVE_PATH / "matches.json"

    if not matches_file.exists():
        logger.info(
            "Nenhuma partida existente. Iniciando do zero."
        )
        return {}

    existing_data = read_json(matches_file)

    if not isinstance(existing_data, list):
        raise ValueError(
            "matches.json não contém uma lista JSON. "
            "Coleta interrompida para proteger os dados existentes."
        )

    existing_matches = {}

    for index, match in enumerate(existing_data):

        if not isinstance(match, dict):
            raise ValueError(
                f"Registro inválido na posição {index} de matches.json. "
                "Nenhum dado será consolidado."
            )

        match_id = match.get("match_id")

        if match_id is None:
            raise ValueError(
                f"Registro na posição {index} sem match_id. "
                "Nenhum dado será consolidado."
            )

        try:
            match_id = int(match_id)

        except (TypeError, ValueError) as error:
            raise ValueError(
                f"match_id inválido na posição {index}: {match_id!r}. "
                "Nenhum dado será consolidado."
            ) from error

        if match_id in existing_matches:
            raise ValueError(
                f"match_id duplicado em matches.json: {match_id}. "
                "Nenhum dado será consolidado."
            )

        existing_matches[match_id] = match

    logger.info(
        "PARTIDAS EXISTENTES CARREGADAS: %s",
        len(existing_matches),
    )

    return existing_matches


# ============================================================
# FUNÇÕES AUXILIARES
# ============================================================

def parse_date(
    timestamp: int | float | None,
) -> str | None:
    """
    Converte Unix timestamp para YYYY-MM-DD.

    Utiliza UTC para manter consistência temporal.
    """

    if timestamp is None:
        return None

    try:
        return datetime.fromtimestamp(
            timestamp,
            tz=timezone.utc,
        ).strftime("%Y-%m-%d")

    except (
        ValueError,
        TypeError,
        OverflowError,
        OSError,
    ) as error:

        logger.warning(
            "Timestamp inválido: %s — %s",
            timestamp,
            error,
        )

        return None


def normalize_event(
    event: dict[str, Any],
    tournament_id: int,
    tournament_name: str,
    season_id: int,
    season_name: str,
) -> dict[str, Any]:
    """
    Normaliza um evento da API para o formato atual do projeto.

    O esquema de saída é mantido para preservar a compatibilidade
    com as etapas seguintes do pipeline.
    """

    home_team = event.get("homeTeam") or {}
    away_team = event.get("awayTeam") or {}

    home_score = event.get("homeScore") or {}
    away_score = event.get("awayScore") or {}

    status_data = event.get("status") or {}

    if not isinstance(home_team, dict):
        home_team = {}

    if not isinstance(away_team, dict):
        away_team = {}

    if not isinstance(home_score, dict):
        home_score = {}

    if not isinstance(away_score, dict):
        away_score = {}

    if not isinstance(status_data, dict):
        status_data = {}

    return {
        # IDENTIFICAÇÃO DA PARTIDA
        "match_id": event.get("id"),
        "match_date": parse_date(
            event.get("startTimestamp")
        ),
        "status": status_data.get("type"),
        "slug": event.get("slug"),

        # TORNEIO E TEMPORADA
        "tournament_id": tournament_id,
        "tournament_name": tournament_name,
        "season_id": season_id,
        "season_name": season_name,

        # MANDANTE
        "home_team_id": home_team.get("id"),
        "home_team_name": home_team.get("name"),

        # VISITANTE
        "away_team_id": away_team.get("id"),
        "away_team_name": away_team.get("name"),

        # PLACAR DO TEMPO NORMAL
        "home_score": home_score.get(
            "normaltime",
            home_score.get("display"),
        ),
        "away_score": away_score.get(
            "normaltime",
            away_score.get("display"),
        ),

        # PLACAR DO PRIMEIRO TEMPO
        "home_score_period1": home_score.get("period1"),
        "away_score_period1": away_score.get("period1"),

        # PLACAR DO SEGUNDO TEMPO
        "home_score_period2": home_score.get("period2"),
        "away_score_period2": away_score.get("period2"),

        # DISPUTA DE PÊNALTIS
        "home_score_penalties": home_score.get("penalties"),
        "away_score_penalties": away_score.get("penalties"),

        # PLACAR ATUAL
        "home_score_current": home_score.get("current"),
        "away_score_current": away_score.get("current"),
    }


def is_match_known_in_season(
    match_id: int,
    existing_matches: dict[int, dict[str, Any]],
    tournament_id: int,
    season_id: int,
) -> bool:
    """
    Verifica se o evento já existe no consolidado e pertence
    exatamente à mesma combinação de torneio e temporada.
    """

    existing_match = existing_matches.get(match_id)

    if existing_match is None:
        return False

    try:
        return (
            int(existing_match.get("tournament_id")) == tournament_id
            and int(existing_match.get("season_id")) == season_id
        )

    except (TypeError, ValueError):
        return False


# ============================================================
# CONSULTA À API COM RETENTATIVAS
# ============================================================

def fetch_with_retry(
    page: Any,
    url: str,
    max_retries: int = MAX_RETRIES,
) -> dict[str, Any]:
    """
    Consulta o endpoint usando Playwright + Chromium.

    Erros temporários podem ser repetidos.
    HTTP 403 e 429 interrompem a coleta imediatamente.
    """

    if max_retries < 1:
        raise ValueError(
            "max_retries deve ser maior ou igual a 1."
        )

    for attempt in range(max_retries):

        try:
            response = page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=TIMEOUT,
            )

            if response is None:
                raise RuntimeError(
                    "O navegador não recebeu resposta do endpoint."
                )

            status_code = response.status

            logger.info(
                "STATUS HTTP: %s",
                status_code,
            )

            if status_code == 200:

                response_text = (
                    page.locator("body").inner_text()
                )

                try:
                    data = json.loads(response_text)

                except json.JSONDecodeError as error:
                    raise ValueError(
                        "A resposta HTTP 200 não contém JSON válido."
                    ) from error

                if not isinstance(data, dict):
                    raise ValueError(
                        "A resposta JSON não é um objeto."
                    )

                return data

            if status_code in (403, 429):
                raise PermissionError(
                    f"HTTP {status_code}: acesso recusado ou "
                    "limite de requisições. Coleta interrompida."
                )

            if 400 <= status_code < 500:
                raise NonRetryableHTTPError(
                    f"Erro HTTP {status_code}. "
                    "A requisição não será repetida."
                )

            raise RuntimeError(
                f"Erro HTTP {status_code}."
            )

        except (
            PermissionError,
            NonRetryableHTTPError,
        ):
            raise

        except PlaywrightTimeoutError:

            logger.exception(
                "TIMEOUT — tentativa %s/%s",
                attempt + 1,
                max_retries,
            )

        except Exception:

            logger.exception(
                "FALHA — tentativa %s/%s",
                attempt + 1,
                max_retries,
            )

        if attempt < max_retries - 1:

            wait_time = 2 ** attempt

            logger.info(
                "Aguardando %s segundos para nova tentativa.",
                wait_time,
            )

            time.sleep(wait_time)

    raise RuntimeError(
        f"Não foi possível consultar o endpoint: {url}"
    )


# ============================================================
# COLETA DE UMA TEMPORADA
# ============================================================

def collect_season(
    page: Any,
    season: dict[str, Any],
    existing_matches: dict[int, dict[str, Any]],
    full: bool,
    run_id: str,
) -> dict[int, dict[str, Any]]:
    """
    Coleta partidas de uma temporada.

    Modo incremental:
    - consulta a partir da página 0;
    - exige pelo menos duas páginas quando há paginação;
    - para após duas páginas consecutivas inteiramente conhecidas.

    Modo full:
    - percorre todas as páginas até hasNextPage=False.

    Os registros ficam temporários e só são retornados quando
    a temporada termina normalmente.
    """

    tournament_id = int(season["tournament_id"])
    season_id = int(season["season_id"])

    tournament_name = season["tournament_name"]
    season_name = season["season_name"]

    logger.info(
        "PROCESSANDO: %s | %s",
        tournament_name,
        season_name,
    )

    if full:
        logger.info(
            "MODO FULL: todas as páginas serão consultadas."
        )
    else:
        logger.info(
            "MODO INCREMENTAL: parada após %s páginas "
            "consecutivas já conhecidas.",
            INCREMENTAL_OVERLAP_PAGES,
        )

    season_matches = {}
    page_number = 0
    consecutive_overlap_pages = 0

    while True:

        if page_number >= MAX_PAGES_PER_SEASON:
            raise RuntimeError(
                f"Limite de páginas atingido na temporada {season_id}."
            )

        url = (
            f"{BASE_URL}/unique-tournament/"
            f"{tournament_id}"
            f"/season/{season_id}"
            f"/events/last/{page_number}"
        )

        logger.info(
            "CONSULTANDO PÁGINA %s — %s | %s",
            page_number,
            tournament_name,
            season_name,
        )

        data = fetch_with_retry(
            page=page,
            url=url,
        )

        # Preserva a resposta recebida antes de validar seu conteúdo.
        save_raw_response(
            data=data,
            tournament_id=tournament_id,
            season_id=season_id,
            page_number=page_number,
            run_id=run_id,
        )

        events = data.get("events")

        if not isinstance(events, list):
            raise ValueError(
                f"Campo 'events' ausente ou inválido na página "
                f"{page_number} da temporada {season_id}."
            )

        has_next_page = data.get("hasNextPage")

        if not isinstance(has_next_page, bool):
            raise ValueError(
                f"Campo 'hasNextPage' ausente ou inválido "
                f"na página {page_number} da temporada {season_id}."
            )

        if has_next_page and not events:
            raise ValueError(
                f"Página {page_number} vazia com hasNextPage=True "
                f"na temporada {season_id}. Paginação inconsistente."
            )

        logger.info(
            "EVENTOS RECEBIDOS NA PÁGINA: %s",
            len(events),
        )

        page_match_ids = set()

        # Não ignoramos eventos malformados: isso poderia produzir
        # uma falsa página de sobreposição e encerrar cedo demais.
        for event_index, event in enumerate(events):

            if not isinstance(event, dict):
                raise ValueError(
                    f"Evento inválido na posição {event_index} "
                    f"da página {page_number}, temporada {season_id}."
                )

            match_id = event.get("id")

            if match_id is None:
                raise ValueError(
                    f"Evento sem id na página {page_number}, "
                    f"temporada {season_id}."
                )

            try:
                match_id = int(match_id)

            except (TypeError, ValueError) as error:
                raise ValueError(
                    f"ID de evento inválido: {match_id!r}."
                ) from error

            if match_id in page_match_ids:
                raise ValueError(
                    f"ID de evento duplicado na página {page_number}: "
                    f"{match_id}. Paginação interrompida."
                )

            page_match_ids.add(match_id)

            match = normalize_event(
                event=event,
                tournament_id=tournament_id,
                tournament_name=tournament_name,
                season_id=season_id,
                season_name=season_name,
            )

            season_matches[match_id] = match

        logger.info(
            "PARTIDAS ACUMULADAS NA TEMPORADA: %s",
            len(season_matches),
        )

        # A sobreposição é comparada somente com o consolidado
        # existente antes desta execução, não com páginas recém-lidas.
        page_is_fully_known = (
            len(events) >= EXPECTED_EVENTS_PER_PAGE
            and bool(page_match_ids)
            and all(
                is_match_known_in_season(
                    match_id=match_id,
                    existing_matches=existing_matches,
                    tournament_id=tournament_id,
                    season_id=season_id,
                )
                for match_id in page_match_ids
            )
        )

        if page_is_fully_known:
            consecutive_overlap_pages += 1

            logger.info(
                "PÁGINA INTEIRAMENTE CONHECIDA: %s/%s",
                consecutive_overlap_pages,
                INCREMENTAL_OVERLAP_PAGES,
            )

        else:
            consecutive_overlap_pages = 0

            logger.info(
                "PÁGINA COM EVENTOS NOVOS OU NÃO CONFIRMADOS. "
                "Contador de sobreposição reiniciado."
            )

        if not has_next_page:

            logger.info(
                "PAGINAÇÃO CONCLUÍDA PELA API: %s | %s",
                tournament_name,
                season_name,
            )

            break

        minimum_pages_reached = (
            page_number + 1 >= MINIMUM_INCREMENTAL_PAGES
        )

        if (
            not full
            and minimum_pages_reached
            and consecutive_overlap_pages >= INCREMENTAL_OVERLAP_PAGES
        ):

            logger.info(
                "PARADA INCREMENTAL: %s páginas consecutivas "
                "já estavam integralmente no consolidado.",
                consecutive_overlap_pages,
            )

            break

        page_number += 1
        time.sleep(SLEEP_BETWEEN_PAGES)

    logger.info(
        "TOTAL COLETADO NA TEMPORADA: %s partidas",
        len(season_matches),
    )

    return season_matches


# ============================================================
# COLETA DE TODAS AS TEMPORADAS
# ============================================================

def collect_all_seasons(
    seasons: list[dict[str, Any]],
    existing_matches: dict[int, dict[str, Any]],
    full: bool,
    run_id: str,
) -> tuple[
    dict[int, dict[str, Any]],
    set[tuple[int, int]],
    set[tuple[int, int]],
]:
    """
    Percorre as temporadas selecionadas usando uma instância
    do Chromium.

    Falhas individuais preservam os dados anteriores daquela
    temporada. HTTP 403 e 429 interrompem a execução inteira.
    """

    collected_matches = {}

    successful_seasons = set()
    failed_seasons = set()

    total_seasons = len(seasons)

    with sync_playwright() as playwright:

        browser = playwright.chromium.launch(
            headless=HEADLESS
        )

        try:
            context = browser.new_context()

            try:
                page = context.new_page()
                page.set_default_timeout(TIMEOUT)

                for index, season in enumerate(
                    seasons,
                    start=1,
                ):

                    tournament_id = int(
                        season["tournament_id"]
                    )

                    current_season_id = int(
                        season["season_id"]
                    )

                    season_key = (
                        tournament_id,
                        current_season_id,
                    )

                    logger.info("=" * 60)
                    logger.info(
                        "TEMPORADA %s/%s",
                        index,
                        total_seasons,
                    )

                    try:
                        season_matches = collect_season(
                            page=page,
                            season=season,
                            existing_matches=existing_matches,
                            full=full,
                            run_id=run_id,
                        )

                    except PermissionError:
                        raise

                    except Exception as error:

                        logger.error(
                            "FALHA NA TEMPORADA %s (ID: %s): %s",
                            season.get("season_name"),
                            current_season_id,
                            error,
                        )

                        failed_seasons.add(season_key)

                    else:

                        # Protege contra IDs repetidos associados
                        # a temporadas diferentes na mesma execução.
                        for match_id, match in season_matches.items():

                            if match_id in collected_matches:
                                previous = collected_matches[match_id]

                                previous_key = (
                                    int(previous["tournament_id"]),
                                    int(previous["season_id"]),
                                )

                                current_key = (
                                    tournament_id,
                                    current_season_id,
                                )

                                if previous_key != current_key:
                                    raise ValueError(
                                        f"match_id {match_id} apareceu "
                                        "em duas temporadas diferentes. "
                                        "Consolidação interrompida "
                                        "para proteger os dados."
                                    )

                        collected_matches.update(season_matches)
                        successful_seasons.add(season_key)

                    if index < total_seasons:
                        time.sleep(SLEEP_BETWEEN_SEASONS)

            finally:
                context.close()

        finally:
            browser.close()

    return (
        collected_matches,
        successful_seasons,
        failed_seasons,
    )


# ============================================================
# CONSOLIDAÇÃO DAS PARTIDAS
# ============================================================

def merge_matches(
    existing_matches: dict[int, dict[str, Any]],
    collected_matches: dict[int, dict[str, Any]],
) -> dict[int, dict[str, Any]]:
    """
    Consolida por match_id sem excluir registros existentes.

    Partidas recém-coletadas atualizam o registro de mesmo ID.
    Partidas não retornadas nesta execução permanecem preservadas,
    inclusive em modo --full.
    """

    merged_matches = dict(existing_matches)

    # Um match_id existente não pode ser silenciosamente associado
    # a outro torneio/temporada. IDs são tratados como identidade
    # global do evento; divergências interrompem a consolidação.
    for match_id, new_match in collected_matches.items():
        old_match = existing_matches.get(match_id)

        if old_match is None:
            continue

        try:
            old_key = (
                int(old_match.get("tournament_id")),
                int(old_match.get("season_id")),
            )
            new_key = (
                int(new_match.get("tournament_id")),
                int(new_match.get("season_id")),
            )
        except (TypeError, ValueError) as error:
            raise ValueError(
                f"Não foi possível validar a competição/temporada "
                f"do match_id {match_id}. Consolidação interrompida."
            ) from error

        if old_key != new_key:
            raise ValueError(
                f"Conflito de identidade: match_id {match_id} já existe "
                f"em {old_key}, mas foi recebido em {new_key}. "
                "Consolidação interrompida para proteger os dados."
            )

    # Atualiza registros existentes sem substituir valores conhecidos
    # por None quando a API omitir algum campo na resposta mais recente.
    for match_id, new_match in collected_matches.items():

        old_match = existing_matches.get(match_id)

        if old_match is None:
            merged_matches[match_id] = new_match
            continue

        merged_match = dict(old_match)
        merged_match.update({
            field: value
            for field, value in new_match.items()
            if value is not None
        })

        merged_matches[match_id] = merged_match

    preserved_count = (
        len(merged_matches)
        - len(collected_matches)
    )

    logger.info(
        "PARTIDAS EXISTENTES: %s",
        len(existing_matches),
    )

    logger.info(
        "PARTIDAS COLETADAS NESTA EXECUÇÃO: %s",
        len(collected_matches),
    )

    logger.info(
        "PARTIDAS PRESERVADAS: %s",
        preserved_count,
    )

    logger.info(
        "TOTAL CONSOLIDADO: %s",
        len(merged_matches),
    )

    return merged_matches


def backup_existing_matches(run_id: str) -> None:
    """
    Cria uma cópia do matches.json atual antes de substituí-lo.
    Se o backup falhar, a consolidação não deve prosseguir.
    """

    matches_file = SAVE_PATH / "matches.json"

    if not matches_file.exists():
        return

    backup_file = (
        MATCHES_HISTORY_PATH
        / f"matches_{run_id}.json"
    )

    backup_file.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    shutil.copy2(
        matches_file,
        backup_file,
    )

    logger.info(
        "BACKUP DO CONSOLIDADO SALVO: %s",
        backup_file,
    )


# ============================================================
# EXECUÇÃO PRINCIPAL
# ============================================================

def main() -> None:
    """
    Executa a coleta de partidas.

    1. Carrega e filtra as temporadas.
    2. Carrega o consolidado existente com validação rigorosa.
    3. Coleta incrementalmente ou em modo completo.
    4. Atualiza por match_id sem excluir registros anteriores.
    5. Faz backup do consolidado anterior.
    6. Salva matches.json mantendo o esquema atual.
    """

    logger.info("=" * 60)
    logger.info(
        "INICIANDO ETAPA 03 — COLETA DE PARTIDAS"
    )
    logger.info("=" * 60)

    args = parse_arguments()

    run_id = datetime.now(
        timezone.utc
    ).strftime("%Y%m%dT%H%M%S_%fZ")

    seasons = load_seasons(
        tournament_id=args.tournament_id,
        season_id=args.season_id,
    )

    existing_matches = load_existing_matches()

    (
        collected_matches,
        successful_seasons,
        failed_seasons,
    ) = collect_all_seasons(
        seasons=seasons,
        existing_matches=existing_matches,
        full=args.full,
        run_id=run_id,
    )

    # Protege o consolidado quando nenhuma temporada
    # selecionada foi coletada com sucesso.
    if not successful_seasons:

        logger.critical(
            "NENHUMA TEMPORADA FOI COLETADA COM SUCESSO. "
            "Consolidação e gravação canceladas para "
            "preservar o arquivo existente."
        )

        raise RuntimeError(
            "Nenhuma temporada foi coletada com sucesso."
        )

    all_matches = merge_matches(
        existing_matches=existing_matches,
        collected_matches=collected_matches,
    )

    clean_matches = list(
        all_matches.values()
    )

    matches_file = SAVE_PATH / "matches.json"

    # O backup é obrigatório antes da substituição do consolidado.
    backup_existing_matches(run_id)

    save_json(
        clean_matches,
        matches_file,
    )

    logger.info("=" * 60)
    logger.info("ETAPA 03 FINALIZADA")
    logger.info(
        "MODO DE COLETA: %s",
        "FULL" if args.full else "INCREMENTAL",
    )
    logger.info(
        "TEMPORADAS SELECIONADAS: %s",
        len(seasons),
    )
    logger.info(
        "TEMPORADAS COM SUCESSO: %s",
        len(successful_seasons),
    )
    logger.info(
        "TEMPORADAS COM FALHA: %s",
        len(failed_seasons),
    )
    logger.info(
        "PARTIDAS COLETADAS: %s",
        len(collected_matches),
    )
    logger.info(
        "PARTIDAS ANTERIORES: %s",
        len(existing_matches),
    )
    logger.info(
        "TOTAL CONSOLIDADO: %s",
        len(clean_matches),
    )

    if failed_seasons:
        logger.warning(
            "TEMPORADAS COM FALHA: %s",
            sorted(failed_seasons),
        )

    logger.info(
        "ARQUIVO FINAL: %s",
        matches_file,
    )
    logger.info("=" * 60)


# ============================================================
# EXECUÇÃO DO SCRIPT
# ============================================================

if __name__ == "__main__":

    try:
        main()

    except KeyboardInterrupt:
        logger.warning(
            "EXECUÇÃO INTERROMPIDA PELO USUÁRIO."
        )
        raise SystemExit(130)

    except Exception as error:
        logger.critical(
            "COLETA INTERROMPIDA: %s",
            error,
        )
        raise SystemExit(1)
