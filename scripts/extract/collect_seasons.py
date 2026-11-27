import argparse
import json
import logging
import time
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

TOURNAMENTS_PATH = PROJECT_ROOT / "data" / "raw" / "tournaments"

SAVE_PATH = PROJECT_ROOT / "data" / "raw" / "seasons"
RAW_PATH = SAVE_PATH / "raw"

HEADLESS = True
TIMEOUT = 60000
SLEEP_BETWEEN_REQUESTS = 1


# =====================================
# ARGUMENTS
# =====================================

def parse_arguments() -> argparse.Namespace:
    """Interpreta os argumentos utilizados na execução do coletor."""

    parser = argparse.ArgumentParser(
        description="Coleta temporadas dos torneios de uma equipe no Sofascore."
    )

    parser.add_argument(
        "team_id",
        nargs="?",
        type=int,
        default=DEFAULT_TEAM_ID,
        help=f"Identificador da equipe no Sofascore (padrão: {DEFAULT_TEAM_ID}).",
    )

    args = parser.parse_args()

    if args.team_id <= 0:
        parser.error("O TEAM_ID deve ser um número inteiro positivo.")

    return args


# =====================================
# LOAD TOURNAMENTS
# =====================================

def load_tournaments(team_id: int) -> list[dict[str, Any]]:
    """
    Carrega os torneios normalizados produzidos pelo coletor anterior.

    Valida a existência do arquivo, sua estrutura e os campos
    necessários antes de iniciar as requisições.
    """

    tournaments_file = (
        TOURNAMENTS_PATH / f"team_{team_id}_tournaments.json"
    )

    if not tournaments_file.exists():
        raise FileNotFoundError(
            f"Arquivo de torneios não encontrado: {tournaments_file}\n"
            f"Execute primeiro o coletor de torneios para o TEAM_ID {team_id}."
        )

    with tournaments_file.open("r", encoding="utf-8") as file:
        tournaments = json.load(file)

    if not isinstance(tournaments, list):
        raise ValueError(
            "O arquivo de torneios não contém uma lista JSON."
        )

    if not tournaments:
        raise ValueError(
            "O arquivo de torneios está vazio. "
            "A coleta de temporadas foi interrompida."
        )

    valid_tournaments = []

    for tournament in tournaments:
        if not isinstance(tournament, dict):
            logger.warning("Registro de torneio inválido. Ignorando.")
            continue

        tournament_id = tournament.get("tournament_id")
        tournament_name = tournament.get("tournament_name")

        if tournament_id is None or not tournament_name:
            logger.warning(
                "Torneio sem ID ou nome. Registro ignorado: %s",
                tournament,
            )
            continue

        valid_tournaments.append(tournament)

    if not valid_tournaments:
        raise ValueError(
            "Nenhum torneio válido foi encontrado no arquivo."
        )

    logger.info("TORNEIOS CARREGADOS: %s", len(valid_tournaments))

    return valid_tournaments


# =====================================
# LOAD EXISTING SEASONS
# =====================================

def load_existing_seasons() -> list[dict[str, Any]]:
    """
    Carrega as temporadas consolidadas de execuções anteriores.

    Os dados anteriores são preservados para os torneios cuja coleta
    falhar. Um arquivo existente com estrutura inválida interrompe
    o processo para evitar perda de dados.
    """

    save_file = SAVE_PATH / "seasons.json"

    if not save_file.exists():
        logger.info(
            "Arquivo consolidado anterior não encontrado. "
            "Será criado um novo."
        )
        return []

    with save_file.open("r", encoding="utf-8") as file:
        existing_seasons = json.load(file)

    if not isinstance(existing_seasons, list):
        raise ValueError(
            "O arquivo seasons.json existente não contém uma lista JSON. "
            "A coleta foi interrompida para proteger os dados anteriores."
        )

    logger.info(
        "TEMPORADAS EXISTENTES CARREGADAS: %s",
        len(existing_seasons),
    )

    return existing_seasons


# =====================================
# REQUEST
# =====================================

def fetch_seasons(
    page: Any,
    tournament_id: int,
    tournament_name: str,
) -> dict[str, Any]:
    """
    Consulta as temporadas de um torneio utilizando Playwright.

    Recebe uma página já aberta do Chromium, permitindo reutilizar
    o navegador durante toda a coleta.

    Interrompe a execução do processo quando identifica HTTP 403
    ou 429, evitando continuar as requisições após uma recusa
    de acesso ou sinalização de limite de requisições.
    """

    url = (
        f"{BASE_URL}/unique-tournament/"
        f"{tournament_id}/seasons"
    )

    logger.info(
        "CONSULTANDO SEASONS: %s (ID: %s)",
        tournament_name,
        tournament_id,
    )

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

        logger.info("STATUS CODE: %s", status_code)

        if status_code in (403, 429):
            raise PermissionError(
                f"HTTP {status_code}: acesso recusado ou limite "
                f"de requisições para o torneio {tournament_name}. "
                "Coleta interrompida."
            )

        if status_code != 200:
            raise RuntimeError(
                f"Erro HTTP {status_code} ao consultar "
                f"o torneio {tournament_name}."
            )

        data = response.json()

        if not isinstance(data, dict):
            raise ValueError(
                "A resposta recebida não possui estrutura JSON de objeto."
            )

        if "seasons" not in data:
            raise ValueError(
                "Campo 'seasons' não encontrado na resposta."
            )

        if not isinstance(data["seasons"], list):
            raise ValueError(
                "O campo 'seasons' não contém uma lista."
            )

        return data

    except PlaywrightTimeoutError:
        logger.exception(
            "TIMEOUT durante a consulta do torneio %s.",
            tournament_name,
        )
        raise

    except Exception:
        logger.exception(
            "Falha ao consultar o torneio %s.",
            tournament_name,
        )
        raise


# =====================================
# SAVE JSON
# =====================================

def save_json(data: Any, file_path: Path) -> None:
    """
    Salva dados JSON de maneira atômica.

    Primeiro grava em um arquivo temporário e, após a gravação
    bem-sucedida, substitui o arquivo definitivo.

    O diretório de destino é criado automaticamente.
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
# NORMALIZATION
# =====================================

def normalize_seasons(
    data: dict[str, Any],
    tournament_id: int,
    tournament_name: str,
) -> list[dict[str, Any]]:
    """
    Normaliza as temporadas retornadas pela API.

    Acrescenta o identificador e o nome do torneio a cada registro,
    permitindo relacionamentos posteriores no DuckDB.
    """

    seasons_data = data.get("seasons", [])

    if not isinstance(seasons_data, list):
        raise ValueError(
            "Não foi possível normalizar: seasons não é uma lista."
        )

    normalized_seasons = []

    for season in seasons_data:
        if not isinstance(season, dict):
            logger.warning(
                "Temporada inválida no torneio %s. Registro ignorado.",
                tournament_id,
            )
            continue

        season_id = season.get("id")

        if season_id is None:
            logger.warning(
                "Temporada sem ID no torneio %s. Registro ignorado.",
                tournament_id,
            )
            continue

        normalized_seasons.append(
            {
                "season_id": season_id,
                "season_name": season.get("name"),
                "year": season.get("year"),
                "tournament_id": tournament_id,
                "tournament_name": tournament_name,
            }
        )

    logger.info(
        "TEMPORADAS NORMALIZADAS: %s",
        len(normalized_seasons),
    )

    return normalized_seasons


# =====================================
# REMOVE DUPLICATES
# =====================================

def remove_duplicates(
    seasons: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Remove temporadas duplicadas utilizando season_id como chave.

    Preserva a ordem original dos registros. Quando um ID aparece
    mais de uma vez, prevalece o último registro encontrado.
    """

    clean_seasons = {}

    for season in seasons:
        season_id = season.get("season_id")

        if season_id is None:
            continue

        clean_seasons[season_id] = season

    result = list(clean_seasons.values())

    logger.info(
        "TEMPORADAS APÓS DEDUPLICAÇÃO: %s",
        len(result),
    )

    return result


# =====================================
# MERGE EXISTING AND NEW SEASONS
# =====================================

def merge_seasons(
    existing_seasons: list[dict[str, Any]],
    collected_seasons: list[dict[str, Any]],
    successful_tournament_ids: list[int],
) -> list[dict[str, Any]]:
    """
    Consolida temporadas novas com os dados anteriores.

    Torneios coletados com sucesso são atualizados com os dados novos.
    Torneios cuja coleta falhou mantêm os registros anteriores.

    Uma resposta válida com lista vazia também representa sucesso:
    nesse caso, os registros anteriores daquele torneio são removidos.
    """

    successful_ids = set(successful_tournament_ids)

    preserved_seasons = []

    for season in existing_seasons:
        if not isinstance(season, dict):
            logger.warning(
                "Registro antigo inválido encontrado. Preservando registro."
            )
            preserved_seasons.append(season)
            continue

        tournament_id = season.get("tournament_id")

        if (
            tournament_id is None
            or tournament_id not in successful_ids
        ):
            preserved_seasons.append(season)

    merged_seasons = preserved_seasons + collected_seasons

    clean_seasons = remove_duplicates(merged_seasons)

    logger.info(
        "TEMPORADAS ANTERIORES PRESERVADAS: %s",
        len(preserved_seasons),
    )
    logger.info(
        "TEMPORADAS NOVAS COLETADAS: %s",
        len(collected_seasons),
    )
    logger.info(
        "TOTAL DE TEMPORADAS CONSOLIDADAS: %s",
        len(clean_seasons),
    )

    return clean_seasons


# =====================================
# COLLECT SEASONS
# =====================================

def collect_all_seasons(
    tournaments: list[dict[str, Any]],
) -> tuple[
    list[dict[str, Any]],
    list[int],
    list[int],
]:
    """
    Coleta temporadas de todos os torneios informados.

    Inicializa o Chromium uma única vez e reutiliza a mesma página.

    Falhas individuais são contabilizadas para permitir que os
    demais torneios sejam processados. Exceções PermissionError,
    como HTTP 403 e 429, interrompem a coleta imediatamente.
    """

    all_seasons = []

    successful_tournament_ids = []
    failed_tournament_ids = []

    total_tournaments = len(tournaments)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=HEADLESS
        )

        try:
            context = browser.new_context()

            try:
                page = context.new_page()
                page.set_default_timeout(TIMEOUT)

                for index, tournament in enumerate(
                    tournaments,
                    start=1,
                ):
                    tournament_id = tournament["tournament_id"]
                    tournament_name = tournament["tournament_name"]

                    logger.info("-" * 60)
                    logger.info(
                        "TORNEIO %s/%s",
                        index,
                        total_tournaments,
                    )

                    try:
                        data = fetch_seasons(
                            page,
                            tournament_id,
                            tournament_name,
                        )

                        raw_file = (
                            RAW_PATH
                            / f"tournament_{tournament_id}_seasons_raw.json"
                        )

                        save_json(data, raw_file)

                        seasons = normalize_seasons(
                            data,
                            tournament_id,
                            tournament_name,
                        )

                        all_seasons.extend(seasons)

                        successful_tournament_ids.append(
                            tournament_id
                        )

                    except PermissionError:
                        raise

                    except Exception as error:
                        logger.error(
                            "COLETA FALHOU: %s (ID: %s) — %s",
                            tournament_name,
                            tournament_id,
                            error,
                        )

                        failed_tournament_ids.append(
                            tournament_id
                        )

                    if index < total_tournaments:
                        time.sleep(SLEEP_BETWEEN_REQUESTS)

            finally:
                context.close()

        finally:
            browser.close()

    return (
        all_seasons,
        successful_tournament_ids,
        failed_tournament_ids,
    )


# =====================================
# MAIN
# =====================================

def main() -> None:
    """
    Executa o processo completo de coleta e consolidação:

    1. Carrega os torneios.
    2. Carrega as temporadas anteriores.
    3. Consulta as temporadas utilizando Playwright.
    4. Salva os JSONs brutos por torneio.
    5. Normaliza os registros.
    6. Preserva dados de torneios cuja coleta falhou.
    7. Consolida e remove duplicatas.
    8. Salva seasons.json.
    """

    args = parse_arguments()
    team_id = args.team_id

    logger.info("=" * 60)
    logger.info(
        "INICIANDO COLETA DE SEASONS — TEAM_ID: %s",
        team_id,
    )
    logger.info("=" * 60)

    tournaments = load_tournaments(team_id)

    existing_seasons = load_existing_seasons()

    (
        collected_seasons,
        successful_tournament_ids,
        failed_tournament_ids,
    ) = collect_all_seasons(tournaments)

    clean_seasons = merge_seasons(
        existing_seasons,
        collected_seasons,
        successful_tournament_ids,
    )

    save_file = SAVE_PATH / "seasons.json"

    save_json(clean_seasons, save_file)

    logger.info("=" * 60)
    logger.info("COLETA DE SEASONS FINALIZADA")
    logger.info("TEAM_ID: %s", team_id)
    logger.info("TORNEIOS PROCESSADOS: %s", len(tournaments))
    logger.info(
        "TORNEIOS COM SUCESSO: %s",
        len(successful_tournament_ids),
    )
    logger.info(
        "TORNEIOS COM FALHA: %s",
        len(failed_tournament_ids),
    )
    logger.info(
        "TOTAL DE SEASONS COLETADAS: %s",
        len(collected_seasons),
    )
    logger.info(
        "TOTAL DE SEASONS CONSOLIDADAS: %s",
        len(clean_seasons),
    )

    if failed_tournament_ids:
        logger.warning(
            "IDs DOS TORNEIOS COM FALHA: %s",
            failed_tournament_ids,
        )

    logger.info("ARQUIVO FINAL: %s", save_file)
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
