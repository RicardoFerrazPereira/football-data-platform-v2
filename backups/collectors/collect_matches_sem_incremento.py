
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

HEADLESS = True
TIMEOUT = 60000

SLEEP_BETWEEN_PAGES = 1
SLEEP_BETWEEN_SEASONS = 1

MAX_RETRIES = 3
MAX_PAGES_PER_SEASON = 1000


class NonRetryableHTTPError(RuntimeError):
    """Erro HTTP que não deve gerar novas tentativas."""


# ============================================================
# ARGUMENTOS
# ============================================================

def parse_arguments() -> argparse.Namespace:
    """Interpreta os argumentos de execução do coletor."""

    parser = argparse.ArgumentParser(
        description="Coleta partidas das temporadas disponíveis."
    )

    parser.add_argument(
        "--season-id",
        type=int,
        help="Coleta partidas somente da temporada informada.",
    )

    return parser.parse_args()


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


# ============================================================
# CARREGAMENTO DAS TEMPORADAS
# ============================================================

def load_seasons(
    season_id: int | None = None,
) -> list[dict[str, Any]]:
    """
    Carrega as temporadas consolidadas pelo collect_seasons.py.

    Todas as temporadas válidas são consideradas,
    independentemente de torneio ou equipe.

    Quando season_id é informado, somente a temporada
    correspondente é retornada.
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
            tournament_id = int(season["tournament_id"])
            current_season_id = int(season["season_id"])

        except (TypeError, ValueError):
            logger.warning(
                "Temporada com identificadores inválidos. Ignorando."
            )
            continue

        season_key = (
            tournament_id,
            current_season_id,
        )

        if season_key in seen_seasons:
            logger.warning(
                "Temporada duplicada ignorada: %s",
                season_key,
            )
            continue

        seen_seasons.add(season_key)
        valid_seasons.append(season)

    if not valid_seasons:
        raise ValueError(
            "Nenhuma temporada válida foi encontrada."
        )

    # Aplica o filtro somente depois de validar e carregar
    # todas as temporadas disponíveis.
    if season_id is not None:

        valid_seasons = [
            season
            for season in valid_seasons
            if int(season["season_id"]) == season_id
        ]

        if not valid_seasons:
            raise ValueError(
                f"Nenhuma temporada encontrada com season_id={season_id}."
            )

        logger.info(
            "FILTRO DE TEMPORADA APLICADO: season_id=%s",
            season_id,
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

    O match_id é utilizado como identificador único
    para evitar duplicações.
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

    for match in existing_data:

        if not isinstance(match, dict):
            logger.warning(
                "Registro inválido encontrado em matches.json."
            )
            continue

        match_id = match.get("match_id")

        if match_id is None:
            logger.warning(
                "Partida sem match_id encontrada."
            )
            continue

        try:
            match_id = int(match_id)

        except (TypeError, ValueError):
            logger.warning(
                "Partida com match_id inválido: %s",
                match_id,
            )
            continue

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
    Normaliza um evento da API para o formato do projeto.

    Preserva informações de partida, torneio, temporada,
    equipes, situação e placares disponíveis.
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

    Utiliza a navegação do navegador e lê o conteúdo
    JSON apresentado no corpo da página.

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
) -> dict[int, dict[str, Any]]:
    """
    Coleta todas as páginas de partidas de uma temporada.

    Os registros são armazenados temporariamente.
    Só são retornados após a conclusão da paginação.

    Isso evita incorporar ao consolidado uma temporada
    cuja coleta tenha sido interrompida.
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

        data = fetch_with_retry(
            page=page,
            url=url,
        )

        events = data.get("events")

        if not isinstance(events, list):
            raise ValueError(
                f"Campo 'events' ausente ou inválido na página "
                f"{page_number} da temporada {season_id}."
            )

        logger.info(
            "EVENTOS RECEBIDOS NA PÁGINA: %s",
            len(events),
        )

        # Preserva a resposta original da API.
        raw_file = (
            RAW_PATH
            / f"{tournament_id}_{season_id}"
            f"_page_{page_number}.json"
        )

        save_json(
            data,
            raw_file,
        )

        # Normaliza os eventos recebidos.
        for event in events:

            if not isinstance(event, dict):
                logger.warning(
                    "Evento inválido encontrado. Ignorando."
                )
                continue

            match_id = event.get("id")

            if match_id is None:
                logger.warning(
                    "Evento sem identificador encontrado. Ignorando."
                )
                continue

            try:
                match_id = int(match_id)

            except (TypeError, ValueError):
                logger.warning(
                    "Identificador de partida inválido: %s",
                    match_id,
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

        # Verifica se existe outra página.
        has_next_page = data.get("hasNextPage")

        if not isinstance(has_next_page, bool):
            raise ValueError(
                f"Campo 'hasNextPage' ausente ou inválido "
                f"na página {page_number} da temporada {season_id}."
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


# ============================================================
# COLETA DE TODAS AS TEMPORADAS
# ============================================================

def collect_all_seasons(
    seasons: list[dict[str, Any]],
) -> tuple[
    dict[int, dict[str, Any]],
    set[tuple[int, int]],
    set[tuple[int, int]],
]:
    """
    Percorre todas as temporadas selecionadas.

    Utiliza uma única instância do Chromium.

    Uma falha individual não impede a tentativa de coleta
    das demais temporadas.

    HTTP 403 e 429 interrompem a execução imediatamente.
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
                        )

                        # Incorpora somente temporadas concluídas.
                        collected_matches.update(
                            season_matches
                        )

                        successful_seasons.add(
                            season_key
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

                        failed_seasons.add(
                            season_key
                        )

                    if index < total_seasons:
                        time.sleep(
                            SLEEP_BETWEEN_SEASONS
                        )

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
    successful_seasons: set[tuple[int, int]],
) -> dict[int, dict[str, Any]]:
    """
    Consolida partidas existentes e recém-coletadas.

    Temporadas concluídas são substituídas pelos novos registros.

    Temporadas com falha mantêm os dados anteriores.

    Partidas sem identificação de temporada também são preservadas.
    """

    merged_matches = {}

    for match_id, match in existing_matches.items():

        tournament_id = match.get("tournament_id")
        season_id = match.get("season_id")

        if tournament_id is None or season_id is None:

            merged_matches[match_id] = match

            continue

        try:
            season_key = (
                int(tournament_id),
                int(season_id),
            )

        except (TypeError, ValueError):

            merged_matches[match_id] = match

            continue

        if season_key not in successful_seasons:
            merged_matches[match_id] = match

    # Adiciona ou atualiza as partidas coletadas.
    merged_matches.update(
        collected_matches
    )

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


# ============================================================
# EXECUÇÃO PRINCIPAL
# ============================================================

def main() -> None:
    """
    Executa o processo completo de coleta de partidas.

    1. Carrega as temporadas.
    2. Carrega as partidas existentes.
    3. Coleta as páginas de cada temporada.
    4. Atualiza temporadas concluídas.
    5. Preserva temporadas com falha.
    6. Salva o consolidado matches.json.
    """

    logger.info("=" * 60)

    logger.info(
        "INICIANDO ETAPA 03 — COLETA DE PARTIDAS"
    )

    logger.info("=" * 60)

    # Carrega as temporadas produzidas na etapa 02.
    args = parse_arguments()
    seasons = load_seasons(args.season_id)

    # Carrega dados anteriores, se existirem.
    existing_matches = load_existing_matches()

    # Consulta as temporadas selecionadas.
    (
        collected_matches,
        successful_seasons,
        failed_seasons,
    ) = collect_all_seasons(
        seasons
    )

    # Consolida os dados novos com os existentes.
    all_matches = merge_matches(
        existing_matches=existing_matches,
        collected_matches=collected_matches,
        successful_seasons=successful_seasons,
    )

    clean_matches = list(
        all_matches.values()
    )

    matches_file = SAVE_PATH / "matches.json"

    save_json(
        clean_matches,
        matches_file,
    )

    logger.info("=" * 60)

    logger.info(
        "ETAPA 03 FINALIZADA"
    )

    logger.info(
        "TEMPORADAS PROCESSADAS: %s",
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
