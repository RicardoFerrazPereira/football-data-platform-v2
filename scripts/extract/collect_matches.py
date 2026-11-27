import argparse
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from playwright.sync_api import (
    sync_playwright,
    TimeoutError as PlaywrightTimeoutError,
)


# =====================================
# LOGGING
# =====================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)


# =====================================
# CONFIG
# =====================================

PROJECT_ROOT = Path(__file__).resolve().parents[2]

BASE_URL = "https://www.sofascore.com/api/v1"
DEFAULT_TEAM_ID = 1974

SEASONS_PATH = PROJECT_ROOT / "data" / "raw" / "seasons" / "seasons.json"

SAVE_PATH = PROJECT_ROOT / "data" / "raw" / "matches"
RAW_PATH = SAVE_PATH / "raw"

HEADLESS = True
TIMEOUT = 60000

SLEEP_BETWEEN_PAGES = 1
SLEEP_BETWEEN_SEASONS = 1

MAX_RETRIES = 3
MAX_PAGES_PER_SEASON = 1000


class NonRetryableHTTPError(RuntimeError):
    """Erro HTTP que não deve gerar novas tentativas."""


# =====================================
# ARGUMENTS
# =====================================

def parse_arguments() -> argparse.Namespace:
    """Interpreta os argumentos utilizados na execução do coletor."""

    parser = argparse.ArgumentParser(
        description="Coleta partidas das temporadas disponíveis na plataforma."
    )

    parser.add_argument(
        "team_id",
        nargs="?",
        type=int,
        default=DEFAULT_TEAM_ID,
        help=(
            f"Identificador de referência da equipe no Sofascore "
            f"(padrão: {DEFAULT_TEAM_ID})."
        ),
    )

    args = parser.parse_args()

    if args.team_id <= 0:
        parser.error("O TEAM_ID deve ser um número inteiro positivo.")

    return args


# =====================================
# LOAD SEASONS
# =====================================

def load_seasons() -> list[dict[str, Any]]:
    """
    Carrega as temporadas consolidadas pelo collect_seasons.py.

    O arquivo pode conter temporadas de diferentes equipes.
    Todas as temporadas válidas são consideradas nesta coleta.
    """

    if not SEASONS_PATH.exists():
        raise FileNotFoundError(
            f"Arquivo de seasons não encontrado: {SEASONS_PATH}\n"
            "Execute primeiro o coletor de temporadas."
        )

    with SEASONS_PATH.open("r", encoding="utf-8") as file:
        seasons = json.load(file)

    if not isinstance(seasons, list):
        raise ValueError(
            "O arquivo seasons.json não contém uma lista JSON."
        )

    if not seasons:
        raise ValueError(
            "O arquivo seasons.json está vazio. "
            "A coleta de partidas foi interrompida."
        )

    valid_seasons = []

    required_fields = [
        "tournament_id",
        "tournament_name",
        "season_id",
        "season_name",
    ]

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
                "Temporada ignorada por campos ausentes: %s",
                missing_fields,
            )
            continue

        valid_seasons.append(season)

    if not valid_seasons:
        raise ValueError(
            "Nenhuma temporada válida foi encontrada."
        )

    logger.info("TEMPORADAS CARREGADAS: %s", len(valid_seasons))

    return valid_seasons


# =====================================
# LOAD EXISTING MATCHES
# INCREMENTAL CONTROL
# =====================================

def load_existing_matches() -> dict[Any, dict[str, Any]]:
    """
    Carrega as partidas já armazenadas em matches.json.

    Utiliza match_id como identificador para evitar duplicações
    e permitir a atualização de partidas encontradas novamente.
    """

    matches_file = SAVE_PATH / "matches.json"

    if not matches_file.exists():
        logger.info(
            "Nenhuma partida existente. Iniciando coleta do zero."
        )
        return {}

    with matches_file.open("r", encoding="utf-8") as file:
        existing_data = json.load(file)

    if not isinstance(existing_data, list):
        raise ValueError(
            "O arquivo matches.json não contém uma lista JSON. "
            "Coleta interrompida para proteger os dados anteriores."
        )

    existing_matches = {}

    for match in existing_data:
        if not isinstance(match, dict):
            logger.warning(
                "Registro inválido encontrado em matches.json."
            )
            continue

        match_id = match.get("match_id")

        if match_id is None:
            logger.warning(
                "Partida sem match_id encontrada no arquivo existente."
            )
            continue

        existing_matches[match_id] = match

    logger.info(
        "PARTIDAS EXISTENTES CARREGADAS: %s",
        len(existing_matches),
    )

    return existing_matches


# =====================================
# HELPERS
# =====================================

def parse_date(timestamp: int | float | None) -> str | None:
    """
    Converte Unix timestamp para data no padrão YYYY-MM-DD.

    A conversão utiliza UTC para manter consistência temporal
    com os dados recebidos da API.
    """

    if timestamp is None:
        return None

    try:
        return datetime.fromtimestamp(
            timestamp,
            tz=timezone.utc,
        ).strftime("%Y-%m-%d")

    except (ValueError, TypeError, OverflowError, OSError) as error:
        logger.warning(
            "Timestamp inválido: %s — %s",
            timestamp,
            error,
        )
        return None


def save_json(data: Any, file_path: Path) -> None:
    """
    Salva um objeto JSON de maneira atômica.

    A gravação ocorre primeiro em um arquivo temporário.
    Após a conclusão, o arquivo definitivo é substituído.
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


# =====================================
# REQUEST WITH RETRY
# =====================================

def fetch_with_retry(
    page: Any,
    url: str,
    max_retries: int = MAX_RETRIES,
) -> dict[str, Any]:
    """
    Consulta um endpoint utilizando Playwright.

    Repete falhas potencialmente temporárias com espera progressiva.
    Interrompe imediatamente em erros HTTP não recuperáveis,
    incluindo recusas de acesso e limites de requisições.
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
                    "O navegador não recebeu uma resposta do endpoint."
                )

            status_code = response.status

            logger.info("STATUS HTTP: %s", status_code)

            if status_code == 200:
                data = response.json()

                if not isinstance(data, dict):
                    raise ValueError(
                        "A resposta não possui estrutura JSON de objeto."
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
                    "Requisição não será repetida."
                )

            raise RuntimeError(
                f"Erro HTTP {status_code}."
            )

        except (PermissionError, NonRetryableHTTPError):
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
                "Aguardando %ss antes de tentar novamente.",
                wait_time,
            )

            time.sleep(wait_time)

    logger.error(
        "Falha após %s tentativas: %s",
        max_retries,
        url,
    )

    raise RuntimeError(
        f"Não foi possível consultar o endpoint: {url}"
    )


# =====================================
# NORMALIZE EVENT
# =====================================

def normalize_event(
    event: dict[str, Any],
    tournament_id: int,
    tournament_name: str,
    season_id: int,
    season_name: str,
) -> dict[str, Any]:
    """
    Normaliza um evento da API para o formato padrão do projeto.

    Inclui informações da partida, torneio, temporada, equipes
    e placares disponíveis.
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
        # MATCH
        "match_id": event.get("id"),
        "match_date": parse_date(event.get("startTimestamp")),
        "status": status_data.get("type"),
        "slug": event.get("slug"),

        # TOURNAMENT
        "tournament_id": tournament_id,
        "tournament_name": tournament_name,
        "season_id": season_id,
        "season_name": season_name,

        # HOME TEAM
        "home_team_id": home_team.get("id"),
        "home_team_name": home_team.get("name"),

        # AWAY TEAM
        "away_team_id": away_team.get("id"),
        "away_team_name": away_team.get("name"),

        # SCORE - NORMAL TIME
        "home_score": home_score.get(
            "normaltime",
            home_score.get("display"),
        ),
        "away_score": away_score.get(
            "normaltime",
            away_score.get("display"),
        ),

        # SCORE - FIRST HALF
        "home_score_period1": home_score.get("period1"),
        "away_score_period1": away_score.get("period1"),

        # SCORE - SECOND HALF
        "home_score_period2": home_score.get("period2"),
        "away_score_period2": away_score.get("period2"),

        # SCORE - PENALTIES
        "home_score_penalties": home_score.get("penalties"),
        "away_score_penalties": away_score.get("penalties"),

        # SCORE - SOFASCORE CURRENT
        "home_score_current": home_score.get("current"),
        "away_score_current": away_score.get("current"),
    }


# =====================================
# COLLECT ONE SEASON
# =====================================

def collect_season(
    page: Any,
    season: dict[str, Any],
) -> dict[Any, dict[str, Any]]:
    """
    Coleta todas as páginas de partidas de uma temporada.

    Armazena os registros temporariamente e só os retorna após
    concluir toda a paginação com sucesso.

    Se ocorrer uma falha durante o processo, os registros parciais
    não serão incorporados ao consolidado.
    """

    tournament_id = season["tournament_id"]
    season_id = season["season_id"]

    tournament_name = season["tournament_name"]
    season_name = season["season_name"]

    logger.info(
        "PROCESSANDO: %s | %s",
        tournament_name,
        season_name,
    )

    season_matches = {}
    page_number = 0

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

        data = fetch_with_retry(page, url)

        events = data.get("events")

        if not isinstance(events, list):
            raise ValueError(
                f"Campo 'events' ausente ou inválido na página "
                f"{page_number} da temporada {season_id}."
            )

        logger.info(
            "PÁGINA %s | EVENTOS RECEBIDOS: %s",
            page_number,
            len(events),
        )

        # Preserva a resposta original de cada página.
        raw_file = (
            RAW_PATH
            / f"{tournament_id}_{season_id}_page_{page_number}.json"
        )

        save_json(data, raw_file)

        # Normaliza os eventos recebidos.
        for event in events:
            if not isinstance(event, dict):
                logger.warning(
                    "Evento inválido encontrado. Registro ignorado."
                )
                continue

            match_id = event.get("id")

            if match_id is None:
                logger.warning(
                    "Evento sem ID encontrado. Registro ignorado."
                )
                continue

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

        # Valida a informação de paginação.
        has_next_page = data.get("hasNextPage")

        if not isinstance(has_next_page, bool):
            raise ValueError(
                f"Campo 'hasNextPage' ausente ou inválido na página "
                f"{page_number} da temporada {season_id}."
            )

        if not has_next_page:
            logger.info(
                "PAGINAÇÃO CONCLUÍDA: %s | %s",
                tournament_name,
                season_name,
            )
            break

        page_number += 1

        time.sleep(SLEEP_BETWEEN_PAGES)

    logger.info(
        "TOTAL DA TEMPORADA: %s partidas",
        len(season_matches),
    )

    return season_matches


# =====================================
# COLLECT ALL SEASONS
# =====================================

def collect_all_seasons(
    seasons: list[dict[str, Any]],
) -> tuple[
    dict[Any, dict[str, Any]],
    set[tuple[Any, Any]],
    set[tuple[Any, Any]],
]:
    """
    Coleta partidas de todas as temporadas informadas.

    Reutiliza uma única instância do Chromium e processa cada
    temporada individualmente.

    Uma falha em determinada temporada não impede a tentativa
    de coleta das demais. Erros PermissionError interrompem
    a execução imediatamente.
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

                for index, season in enumerate(seasons, start=1):
                    tournament_id = season["tournament_id"]
                    season_id = season["season_id"]

                    # A chave composta identifica a temporada dentro
                    # de seu torneio.
                    season_key = (tournament_id, season_id)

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
                        )

                        # Incorpora somente temporadas concluídas.
                        collected_matches.update(season_matches)

                        successful_seasons.add(season_key)

                    except PermissionError:
                        raise

                    except Exception as error:
                        logger.error(
                            "FALHA NA TEMPORADA %s (ID: %s) — %s",
                            season.get("season_name"),
                            season_id,
                            error,
                        )

                        failed_seasons.add(season_key)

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


# =====================================
# MERGE EXISTING + NEW
# =====================================

def merge_matches(
    existing_matches: dict[Any, dict[str, Any]],
    collected_matches: dict[Any, dict[str, Any]],
    successful_seasons: set[tuple[Any, Any]],
) -> dict[Any, dict[str, Any]]:
    """
    Consolida partidas novas com as partidas existentes.

    Temporadas concluídas são atualizadas com os dados novos.
    Temporadas com falha mantêm os registros anteriores.

    Partidas sem identificação de temporada também são preservadas.
    """

    merged_matches = {}

    for match_id, match in existing_matches.items():
        tournament_id = match.get("tournament_id")
        season_id = match.get("season_id")

        if tournament_id is None or season_id is None:
            merged_matches[match_id] = match
            continue

        season_key = (tournament_id, season_id)

        if season_key not in successful_seasons:
            merged_matches[match_id] = match

    # Atualiza os registros das temporadas coletadas com sucesso.
    merged_matches.update(collected_matches)

    preserved_count = len(merged_matches) - len(collected_matches)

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


# =====================================
# MAIN
# =====================================

def main() -> None:
    """
    Executa a coleta e consolidação das partidas.

    1. Carrega as temporadas consolidadas.
    2. Carrega as partidas existentes.
    3. Coleta as páginas de cada temporada.
    4. Atualiza partidas de temporadas concluídas.
    5. Preserva partidas de temporadas com falha.
    6. Salva o arquivo consolidado matches.json.
    """

    args = parse_arguments()
    team_id = args.team_id

    logger.info("=" * 60)
    logger.info(
        "INICIANDO COLETA DE PARTIDAS — TEAM_ID DE REFERÊNCIA: %s",
        team_id,
    )
    logger.info("=" * 60)

    seasons = load_seasons()

    existing_matches = load_existing_matches()

    (
        collected_matches,
        successful_seasons,
        failed_seasons,
    ) = collect_all_seasons(seasons)

    all_matches = merge_matches(
        existing_matches=existing_matches,
        collected_matches=collected_matches,
        successful_seasons=successful_seasons,
    )

    clean_matches = list(all_matches.values())

    matches_file = SAVE_PATH / "matches.json"

    save_json(
        clean_matches,
        matches_file,
    )

    logger.info("=" * 60)
    logger.info("COLETA DE PARTIDAS FINALIZADA")
    logger.info("TEAM_ID DE REFERÊNCIA: %s", team_id)
    logger.info("TEMPORADAS PROCESSADAS: %s", len(seasons))
    logger.info("TEMPORADAS COM SUCESSO: %s", len(successful_seasons))
    logger.info("TEMPORADAS COM FALHA: %s", len(failed_seasons))
    logger.info("PARTIDAS COLETADAS: %s", len(collected_matches))
    logger.info("PARTIDAS ANTERIORES: %s", len(existing_matches))
    logger.info("TOTAL CONSOLIDADO: %s", len(clean_matches))

    if failed_seasons:
        logger.warning(
            "TEMPORADAS COM FALHA: %s",
            sorted(failed_seasons),
        )

    logger.info("ARQUIVO FINAL: %s", matches_file)
    logger.info("=" * 60)


# =====================================
# EXECUTION
# =====================================

if __name__ == "__main__":
    try:
        main()

    except Exception as error:
        logger.critical(
            "COLETA INTERROMPIDA: %s",
            error,
        )
        raise SystemExit(1)
