
"""
ETAPA 02 — COLETA DE TEMPORADAS

Responsabilidades:
1. Ler os torneios selecionados na etapa 01.
2. Consultar as temporadas de cada torneio no SofaScore.
3. Armazenar as respostas originais em JSON.
4. Reutilizar os arquivos locais quando o cache for válido.
5. Normalizar as temporadas para utilização nas próximas etapas.
6. Consolidar os dados em seasons.json.

ACESSO À API:
As consultas são realizadas com Playwright + Chromium,
utilizando page.goto() para navegar diretamente até o endpoint.

CACHE:
- Cada torneio possui seu próprio arquivo JSON bruto.
- Arquivos válidos são reutilizados automaticamente.
- A opção --refresh-cache força novas consultas.
"""

import argparse
import json
import logging
import sys
import time

from pathlib import Path
from typing import Any

from playwright.sync_api import (
    Page,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)


# ============================================================
# CONFIGURAÇÕES GERAIS
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[2]

BASE_URL = "https://www.sofascore.com/api/v1"

# Arquivo produzido pela etapa 01.
TOURNAMENTS_FILE = (
    PROJECT_ROOT
    / "data"
    / "raw"
    / "tournaments"
    / "tournaments.json"
)

# Diretórios de armazenamento das temporadas.
SAVE_PATH = PROJECT_ROOT / "data" / "raw" / "seasons"
RAW_PATH = SAVE_PATH / "raw"

# Arquivo consolidado utilizado pelas próximas etapas.
SEASONS_FILE = SAVE_PATH / "seasons.json"

HEADLESS = True
TIMEOUT = 60_000

# Intervalo entre consultas efetivas à API.
SLEEP_BETWEEN_REQUESTS = 1


# ============================================================
# LOGGING
# ============================================================

def configure_logging() -> None:
    """
    Configura o padrão das mensagens exibidas no terminal.

    INFO: andamento normal da coleta.
    WARNING: situações que merecem atenção.
    ERROR: falhas durante o processamento.
    """

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%H:%M:%S",
    )


logger = logging.getLogger(__name__)


# ============================================================
# ARGUMENTOS DE EXECUÇÃO
# ============================================================

def parse_arguments() -> argparse.Namespace:
    """
    Define os argumentos opcionais do coletor.

    --refresh-cache:
        Ignora os arquivos brutos existentes e consulta novamente
        todos os torneios configurados.
    """

    parser = argparse.ArgumentParser(
        description="Coleta temporadas dos torneios do SofaScore."
    )

    parser.add_argument(
        "--refresh-cache",
        action="store_true",
        help="Força a atualização dos dados de todos os torneios.",
    )

    return parser.parse_args()


# ============================================================
# LEITURA E GRAVAÇÃO DE JSON
# ============================================================

def read_json(file_path: Path) -> Any:
    """
    Lê um arquivo JSON e devolve seu conteúdo.

    Utilizada para recuperar os torneios selecionados,
    os caches individuais e os dados consolidados anteriores.
    """

    with file_path.open("r", encoding="utf-8") as file:
        return json.load(file)


def save_json(data: Any, file_path: Path) -> None:
    """
    Salva um arquivo JSON de maneira atômica.

    Primeiro grava em um arquivo temporário.
    Depois substitui o arquivo definitivo.

    Isso reduz o risco de deixar arquivos incompletos
    caso a execução seja interrompida durante a gravação.
    """

    file_path.parent.mkdir(parents=True, exist_ok=True)

    temporary_file = file_path.with_suffix(
        file_path.suffix + ".tmp"
    )

    try:
        with temporary_file.open("w", encoding="utf-8") as file:
            json.dump(
                data,
                file,
                ensure_ascii=False,
                indent=4,
            )

        temporary_file.replace(file_path)

    except Exception:
        temporary_file.unlink(missing_ok=True)
        raise

    logger.info("ARQUIVO SALVO: %s", file_path)


# ============================================================
# CARREGAMENTO DOS TORNEIOS
# ============================================================

def load_tournaments() -> list[dict[str, Any]]:
    """
    Carrega os torneios selecionados na etapa 01.

    Não existe mais dependência de team_id.

    A entrada é:
        data/raw/tournaments/tournaments.json

    Cada torneio precisa possuir:
        tournament_id
        tournament_name

    Assim, o coletor trabalha com qualquer competição
    selecionada na configuração geral do projeto.
    """

    if not TOURNAMENTS_FILE.exists():
        raise FileNotFoundError(
            f"Arquivo de torneios não encontrado: {TOURNAMENTS_FILE}. "
            "Execute primeiro collect_tournaments.py."
        )

    tournaments = read_json(TOURNAMENTS_FILE)

    if not isinstance(tournaments, list) or not tournaments:
        raise ValueError(
            "O arquivo tournaments.json está vazio ou possui "
            "uma estrutura inválida."
        )

    valid_tournaments = []
    seen_ids = set()

    for tournament in tournaments:

        if not isinstance(tournament, dict):
            logger.warning(
                "Registro de torneio inválido. Ignorando."
            )
            continue

        tournament_id = tournament.get("tournament_id")
        tournament_name = tournament.get("tournament_name")

        if (
            not isinstance(tournament_id, int)
            or isinstance(tournament_id, bool)
            or tournament_id <= 0
            or not isinstance(tournament_name, str)
            or not tournament_name.strip()
        ):
            logger.warning(
                "Torneio sem ID ou nome válido. Ignorando: %s",
                tournament,
            )
            continue

        if tournament_id in seen_ids:
            logger.warning(
                "Torneio duplicado no arquivo de entrada: %s. Ignorando.",
                tournament_id,
            )
            continue

        seen_ids.add(tournament_id)
        valid_tournaments.append(tournament)

    if not valid_tournaments:
        raise ValueError(
            "Nenhum torneio válido foi encontrado."
        )

    logger.info(
        "TORNEIOS CARREGADOS: %s",
        len(valid_tournaments),
    )

    return valid_tournaments


# ============================================================
# CARREGAMENTO DAS TEMPORADAS EXISTENTES
# ============================================================

def load_existing_seasons() -> list[dict[str, Any]]:
    """
    Recupera as temporadas consolidadas de execuções anteriores.

    Os dados anteriores são importantes para que uma falha
    em determinado torneio não apague informações já coletadas.

    Se o arquivo existente possuir estrutura inválida,
    a execução será interrompida para proteger os dados.
    """

    if not SEASONS_FILE.exists():
        logger.info(
            "Arquivo consolidado não encontrado. "
            "Será criado um novo."
        )
        return []

    existing_seasons = read_json(SEASONS_FILE)

    if not isinstance(existing_seasons, list):
        raise ValueError(
            "seasons.json não contém uma lista JSON. "
            "Execução interrompida para proteger os dados."
        )

    # Verifica os registros existentes antes de utilizá-los.
    for season in existing_seasons:

        if not isinstance(season, dict):
            raise ValueError(
                "Foi encontrado um registro inválido em seasons.json."
            )

        if (
            season.get("season_id") is None
            or season.get("tournament_id") is None
        ):
            raise ValueError(
                "Foi encontrada uma temporada sem season_id "
                "ou tournament_id em seasons.json."
            )

    logger.info(
        "TEMPORADAS EXISTENTES: %s",
        len(existing_seasons),
    )

    return existing_seasons


# ============================================================
# VALIDAÇÃO DA RESPOSTA DA API
# ============================================================

def validate_seasons_response(
    data: Any,
    tournament_id: int,
) -> None:
    """
    Valida a estrutura da resposta do endpoint de temporadas.

    Uma resposta válida precisa ser um objeto JSON contendo
    o campo seasons como lista.

    Uma lista vazia também é válida: significa que a API não
    retornou temporadas para aquele torneio.
    """

    if not isinstance(data, dict):
        raise ValueError(
            f"Resposta inválida para o torneio {tournament_id}."
        )

    if "seasons" not in data:
        raise ValueError(
            f"Campo seasons ausente para o torneio {tournament_id}."
        )

    if not isinstance(data["seasons"], list):
        raise ValueError(
            f"Campo seasons inválido para o torneio {tournament_id}."
        )

    for season in data["seasons"]:

        if not isinstance(season, dict):
            raise ValueError(
                f"Registro de temporada inválido no torneio "
                f"{tournament_id}."
            )

        if season.get("id") is None:
            raise ValueError(
                f"Temporada sem ID no torneio {tournament_id}."
            )


# ============================================================
# CONSULTA À API DO SOFASCORE
# ============================================================

def fetch_seasons(
    page: Page,
    tournament_id: int,
    tournament_name: str,
) -> dict[str, Any]:
    """
    Consulta as temporadas de um torneio utilizando Chromium.

    A navegação é feita diretamente pelo navegador com page.goto().

    Não utilizar page.request.get() neste coletor, pois os testes
    anteriores demonstraram HTTP 403 nesse método.

    O endpoint utilizado é:
        /unique-tournament/{tournament_id}/seasons
    """

    url = (
        f"{BASE_URL}/unique-tournament/"
        f"{tournament_id}/seasons"
    )

    logger.info(
        "CONSULTANDO: %s (ID: %s)",
        tournament_name,
        tournament_id,
    )

    try:
        response = page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=TIMEOUT,
        )

    except PlaywrightTimeoutError as error:
        raise RuntimeError(
            f"Timeout ao consultar {tournament_name}."
        ) from error

    except Exception as error:
        raise RuntimeError(
            f"Falha de navegação para {tournament_name}: {error}"
        ) from error

    if response is None:
        raise RuntimeError(
            f"Nenhuma resposta HTTP recebida para {tournament_name}."
        )

    status_code = response.status

    logger.info(
        "STATUS HTTP: %s",
        status_code,
    )

    # 403 e 429 exigem interrupção imediata.
    # Não devemos continuar consultando a API após uma recusa
    # ou sinalização de limite de requisições.
    if status_code in (403, 429):
        raise PermissionError(
            f"HTTP {status_code} para {tournament_name}. "
            "Coleta interrompida."
        )

    if status_code != 200:
        raise RuntimeError(
            f"Erro HTTP {status_code} para {tournament_name}."
        )

    try:
        # Recupera o JSON exibido pelo navegador.
        response_text = page.locator("body").inner_text()

        data = json.loads(response_text)

    except Exception as error:
        raise ValueError(
            f"Não foi possível interpretar o JSON de "
            f"{tournament_name}."
        ) from error

    validate_seasons_response(
        data,
        tournament_id,
    )

    return data


# ============================================================
# CACHE INDIVIDUAL DOS TORNEIOS
# ============================================================

def get_cache_path(tournament_id: int) -> Path:
    """
    Monta o caminho do arquivo bruto de cada torneio.

    Exemplo:
        data/raw/seasons/raw/tournament_325_seasons_raw.json
    """

    return (
        RAW_PATH
        / f"tournament_{tournament_id}_seasons_raw.json"
    )


def load_cached_seasons(
    tournament_id: int,
) -> dict[str, Any] | None:
    """
    Tenta recuperar a resposta original de um torneio do cache.

    O cache somente é aceito se o JSON puder ser lido e sua
    estrutura passar pela validação.

    Retorna None quando o arquivo não existe ou está inválido.
    """

    cache_file = get_cache_path(tournament_id)

    if not cache_file.exists():
        return None

    try:
        cached_data = read_json(cache_file)

        validate_seasons_response(
            cached_data,
            tournament_id,
        )

        logger.info(
            "CACHE UTILIZADO PARA O TORNEIO ID %s.",
            tournament_id,
        )

        return cached_data

    except (OSError, ValueError, TypeError) as error:
        logger.warning(
            "CACHE INVÁLIDO PARA O TORNEIO %s: %s. "
            "Será feita nova consulta.",
            tournament_id,
            error,
        )

        return None


# ============================================================
# NORMALIZAÇÃO DAS TEMPORADAS
# ============================================================

def normalize_seasons(
    data: dict[str, Any],
    tournament_id: int,
    tournament_name: str,
) -> list[dict[str, Any]]:
    """
    Normaliza as temporadas retornadas pela API.

    Acrescenta os identificadores do torneio a cada temporada,
    permitindo relacionamentos posteriores no DuckDB.

    Campos produzidos:
        season_id
        season_name
        year
        tournament_id
        tournament_name
    """

    normalized_seasons = []

    for season in data["seasons"]:

        normalized_seasons.append(
            {
                "season_id": season["id"],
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


# ============================================================
# REMOÇÃO DE DUPLICIDADES
# ============================================================

def remove_duplicates(
    seasons: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Remove temporadas duplicadas utilizando a combinação:

        tournament_id + season_id

    A combinação evita misturar registros de torneios diferentes.

    Quando existe uma duplicidade, prevalece o último registro.
    """

    unique_seasons = {}

    for season in seasons:

        key = (
            season["tournament_id"],
            season["season_id"],
        )

        unique_seasons[key] = season

    result = list(unique_seasons.values())

    logger.info(
        "TEMPORADAS APÓS DEDUPLICAÇÃO: %s",
        len(result),
    )

    return result


# ============================================================
# CONSOLIDAÇÃO DOS DADOS
# ============================================================

def merge_seasons(
    existing_seasons: list[dict[str, Any]],
    collected_seasons: list[dict[str, Any]],
    successful_tournament_ids: list[int],
) -> list[dict[str, Any]]:
    """
    Consolida os dados novos com os dados anteriores.

    Para os torneios coletados com sucesso:
        Os registros antigos são substituídos pelos novos.

    Para os torneios cuja coleta falhou:
        Os registros anteriores são preservados.

    Uma resposta válida com lista vazia também representa sucesso.
    Nesse caso, os registros antigos daquele torneio são removidos.
    """

    successful_ids = set(successful_tournament_ids)

    # Preserva os registros dos torneios que não foram coletados
    # com sucesso nesta execução.
    preserved_seasons = [
        season
        for season in existing_seasons
        if season["tournament_id"] not in successful_ids
    ]

    # Combina os dados preservados com os novos registros.
    merged_seasons = (
        preserved_seasons
        + collected_seasons
    )

    return remove_duplicates(merged_seasons)


# ============================================================
# PROCESSAMENTO DE TODOS OS TORNEIOS
# ============================================================

def collect_all_seasons(
    tournaments: list[dict[str, Any]],
    refresh_cache: bool = False,
) -> tuple[
    list[dict[str, Any]],
    list[int],
    list[int],
]:
    """
    Coordena a coleta de temporadas de todos os torneios.

    Para cada torneio:

    1. Verifica se existe cache válido.
    2. Se existir, reutiliza os dados locais.
    3. Caso contrário, consulta a API pelo Chromium.
    4. Salva a resposta original em JSON.
    5. Normaliza as temporadas.
    6. Registra o resultado do processamento.

    HTTP 403 e 429 interrompem imediatamente a coleta.
    Outras falhas individuais são registradas e o próximo
    torneio poderá ser processado.
    """

    all_seasons = []

    successful_tournament_ids = []
    failed_tournament_ids = []

    total_tournaments = len(tournaments)

    # Inicializa o navegador uma única vez para toda a coleta.
    with sync_playwright() as playwright:

        browser = playwright.chromium.launch(
            headless=HEADLESS,
        )

        try:
            context = browser.new_context()

            try:
                page = context.new_page()

                for index, tournament in enumerate(
                    tournaments,
                    start=1,
                ):

                    tournament_id = tournament["tournament_id"]
                    tournament_name = tournament["tournament_name"]

                    logger.info("=" * 60)
                    logger.info(
                        "TORNEIO %s/%s: %s (ID: %s)",
                        index,
                        total_tournaments,
                        tournament_name,
                        tournament_id,
                    )

                    try:
                        # Tenta utilizar o cache antes de consultar a API.
                        data = None

                        if not refresh_cache:
                            data = load_cached_seasons(
                                tournament_id
                            )

                        # Se não existir cache válido, consulta o SofaScore.
                        if data is None:

                            data = fetch_seasons(
                                page,
                                tournament_id,
                                tournament_name,
                            )

                            save_json(
                                data,
                                get_cache_path(tournament_id),
                            )

                            # Aguarda somente após uma consulta real.
                            if index < total_tournaments:
                                time.sleep(
                                    SLEEP_BETWEEN_REQUESTS
                                )

                        # Normaliza os dados obtidos do cache ou da API.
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
                        # Não insistir quando o servidor recusar
                        # explicitamente o acesso ou sinalizar limite.
                        raise

                    except Exception as error:
                        logger.exception(
                            "FALHA NO TORNEIO %s (ID: %s): %s",
                            tournament_name,
                            tournament_id,
                            error,
                        )

                        failed_tournament_ids.append(
                            tournament_id
                        )

            finally:
                context.close()

        finally:
            browser.close()

    return (
        all_seasons,
        successful_tournament_ids,
        failed_tournament_ids,
    )


# ============================================================
# EXECUÇÃO PRINCIPAL
# ============================================================

def main() -> None:
    """
    Executa todo o processo da etapa 02.

    Sequência:
        1. Lê os argumentos.
        2. Carrega os torneios selecionados.
        3. Recupera as temporadas anteriores.
        4. Coleta ou recupera as temporadas de cada torneio.
        5. Consolida os registros.
        6. Salva seasons.json.
        7. Exibe o resumo da execução.
    """

    configure_logging()

    args = parse_arguments()

    logger.info("=" * 60)
    logger.info("INICIANDO ETAPA 02 — COLETA DE TEMPORADAS")
    logger.info("=" * 60)

    if args.refresh_cache:
        logger.warning(
            "ATUALIZAÇÃO FORÇADA: os caches existentes serão ignorados."
        )

    # 1. Carrega os torneios produzidos pela etapa anterior.
    tournaments = load_tournaments()

    # 2. Carrega os dados consolidados de execuções anteriores.
    existing_seasons = load_existing_seasons()

    # 3. Recupera os caches ou consulta a API.
    (
        collected_seasons,
        successful_tournament_ids,
        failed_tournament_ids,
    ) = collect_all_seasons(
        tournaments=tournaments,
        refresh_cache=args.refresh_cache,
    )

    # 4. Consolida os registros sem perder dados anteriores.
    consolidated_seasons = merge_seasons(
        existing_seasons=existing_seasons,
        collected_seasons=collected_seasons,
        successful_tournament_ids=successful_tournament_ids,
    )

    # 5. Grava o arquivo consolidado.
    save_json(
        consolidated_seasons,
        SEASONS_FILE,
    )

    # 6. Apresenta o resumo final.
    logger.info("=" * 60)
    logger.info("ETAPA 02 FINALIZADA")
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
        "TEMPORADAS COLETADAS: %s",
        len(collected_seasons),
    )
    logger.info(
        "TEMPORADAS CONSOLIDADAS: %s",
        len(consolidated_seasons),
    )

    if failed_tournament_ids:
        logger.warning(
            "TORNEIOS COM FALHA: %s",
            failed_tournament_ids,
        )

    logger.info("ARQUIVO FINAL: %s", SEASONS_FILE)
    logger.info("=" * 60)


# ============================================================
# PONTO DE ENTRADA
# ============================================================

if __name__ == "__main__":

    try:
        main()

    except KeyboardInterrupt:
        logger.warning(
            "Execução interrompida pelo usuário."
        )
        sys.exit(130)

    except Exception:
        logger.exception(
            "A ETAPA 02 FOI INTERROMPIDA."
        )
        sys.exit(1)
