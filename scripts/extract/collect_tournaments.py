
"""
ETAPA 01 — COLETA DE TORNEIOS

Responsabilidades:
1. Consultar as categorias configuradas no SofaScore.
2. Armazenar as respostas originais da API em arquivos JSON.
3. Criar um catálogo normalizado com todos os torneios encontrados.
4. Selecionar somente os torneios definidos em config/tournaments.json.
5. Gerar tournaments.json, utilizado pela próxima etapa da pipeline.

CACHE:
- Na primeira execução, consulta todas as categorias configuradas.
- Nas execuções seguintes, reutiliza os arquivos locais válidos.
- Para atualizar o catálogo, executar com --refresh-catalog.

A inclusão de países e categorias deve ser feita no arquivo de configuração,
sem necessidade de modificar este script.
"""

import argparse
import json
import logging
import sys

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

# Identifica automaticamente a raiz do projeto a partir deste arquivo.
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Endereço-base da API do SofaScore.
BASE_URL = "https://www.sofascore.com/api/v1"

# Arquivo externo com as categorias e os torneios selecionados.
CONFIG_PATH = PROJECT_ROOT / "config" / "tournaments.json"

# Diretórios e arquivos de saída.
RAW_PATH = PROJECT_ROOT / "data" / "raw" / "tournaments"
CATALOG_PATH = RAW_PATH / "catalog"

# Catálogo completo, com todos os torneios encontrados nas categorias.
CATALOG_NORMALIZED_PATH = CATALOG_PATH / "tournaments_catalog.json"

# Lista operacional de torneios selecionados para a próxima etapa.
SELECTED_PATH = RAW_PATH / "tournaments.json"

# Configurações da navegação.
HEADLESS = True
TIMEOUT = 60_000


# ============================================================
# LOGGING
# ============================================================

def configure_logging() -> None:
    """
    Configura o padrão das mensagens exibidas durante a execução.

    INFO: informa o andamento normal do processo.
    WARNING: informa situações que merecem atenção.
    ERROR: informa falhas que impedem ou comprometem a execução.
    """

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%H:%M:%S",
    )


# ============================================================
# MANIPULAÇÃO DE ARQUIVOS JSON
# ============================================================

def read_json(file_path: Path) -> Any:
    """
    Lê um arquivo JSON e devolve seu conteúdo.

    A função é utilizada tanto para ler a configuração do projeto
    quanto para recuperar dados armazenados em cache.
    """

    with file_path.open("r", encoding="utf-8") as file:
        return json.load(file)


def save_json(file_path: Path, data: Any) -> None:
    """
    Salva dados em formato JSON.

    A gravação é feita primeiro em um arquivo temporário.
    Depois, o arquivo temporário substitui o arquivo definitivo.

    Isso reduz o risco de deixar um JSON incompleto caso a execução
    seja interrompida durante a gravação.
    """

    file_path.parent.mkdir(parents=True, exist_ok=True)

    temporary_path = file_path.with_suffix(
        file_path.suffix + ".tmp"
    )

    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            indent=4,
        )

    temporary_path.replace(file_path)


# ============================================================
# LEITURA E VALIDAÇÃO DA CONFIGURAÇÃO
# ============================================================

def load_config() -> dict:
    """
    Carrega e valida o arquivo config/tournaments.json.

    A configuração possui duas partes principais:

    source_categories:
        Categorias que serão consultadas na API do SofaScore.

    selected_tournament_ids:
        IDs dos torneios que participarão da pipeline.

    Dessa forma, podemos ampliar a cobertura do projeto apenas
    alterando o JSON, sem modificar o código Python.
    """

    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Arquivo de configuração não encontrado: {CONFIG_PATH}"
        )

    config = read_json(CONFIG_PATH)

    categories = config.get("source_categories")
    selected_ids = config.get("selected_tournament_ids")

    # Verifica se as duas configurações obrigatórias existem.
    if not isinstance(categories, list) or not categories:
        raise ValueError(
            "source_categories precisa ser uma lista não vazia."
        )

    if not isinstance(selected_ids, list) or not selected_ids:
        raise ValueError(
            "selected_tournament_ids precisa ser uma lista não vazia."
        )

    # Valida individualmente as categorias configuradas.
    for category in categories:
        if not isinstance(category, dict):
            raise ValueError(
                "Cada categoria precisa ser um objeto JSON."
            )

        category_id = category.get("category_id")
        category_name = category.get("category_name")

        if (
            not isinstance(category_id, int)
            or isinstance(category_id, bool)
            or category_id <= 0
        ):
            raise ValueError(
                f"ID de categoria inválido: {category_id}"
            )

        if not isinstance(category_name, str) or not category_name.strip():
            raise ValueError(
                f"Nome inválido para a categoria {category_id}."
            )

    # Impede que a mesma categoria seja cadastrada duas vezes.
    category_ids = [
        category["category_id"]
        for category in categories
    ]

    if len(category_ids) != len(set(category_ids)):
        raise ValueError(
            "Existem IDs de categorias duplicados na configuração."
        )

    # Valida os IDs dos torneios selecionados.
    for tournament_id in selected_ids:
        if (
            not isinstance(tournament_id, int)
            or isinstance(tournament_id, bool)
            or tournament_id <= 0
        ):
            raise ValueError(
                f"ID de torneio inválido: {tournament_id}"
            )

    # Impede IDs duplicados na seleção operacional.
    if len(selected_ids) != len(set(selected_ids)):
        raise ValueError(
            "Existem IDs de torneios duplicados na configuração."
        )

    return config


# ============================================================
# VALIDAÇÃO DA RESPOSTA DA API
# ============================================================

def validate_category_response(
    data: Any,
    category_id: int,
) -> None:
    """
    Verifica se a resposta da API possui a estrutura esperada.

    O endpoint de categorias retorna uma estrutura contendo:
        groups
            uniqueTournaments

    Uma resposta HTTP 200, isoladamente, não garante que os dados
    estejam completos ou no formato esperado.
    """

    if not isinstance(data, dict):
        raise ValueError(
            f"Resposta inválida para a categoria {category_id}: "
            "o conteúdo não é um objeto JSON."
        )

    groups = data.get("groups")

    if not isinstance(groups, list) or not groups:
        raise ValueError(
            f"A categoria {category_id} não retornou grupos de torneios."
        )

    # Verifica se pelo menos um grupo contém torneios.
    tournaments_found = any(
        isinstance(group, dict)
        and isinstance(group.get("uniqueTournaments"), list)
        and len(group["uniqueTournaments"]) > 0
        for group in groups
    )

    if not tournaments_found:
        raise ValueError(
            f"Nenhum torneio encontrado na categoria {category_id}."
        )


# ============================================================
# CONSULTA À API DO SOFASCORE
# ============================================================


def fetch_category(
    page: Page,
    category_id: int,
) -> dict:
    """
    Consulta a API do SofaScore por meio de navegação direta
    do Chromium até o endpoint.

    IMPORTANTE:
    Utilizamos page.goto() porque os testes anteriores demonstraram
    que esse método recebe HTTP 200, enquanto page.request.get()
    recebeu HTTP 403.

    Endpoint:
        /category/{category_id}/unique-tournaments

    A resposta JSON original é preservada para posterior
    normalização e armazenamento em cache.
    """

    url = (
        f"{BASE_URL}/category/"
        f"{category_id}/unique-tournaments"
    )

    logging.info(
        "Consultando categoria %s na API do SofaScore...",
        category_id,
    )

    try:
        # Acessa o endpoint diretamente pelo navegador Chromium.
        response = page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=TIMEOUT,
        )

    except PlaywrightTimeoutError as error:
        raise RuntimeError(
            f"Tempo limite excedido ao consultar a categoria "
            f"{category_id}."
        ) from error

    except Exception as error:
        raise RuntimeError(
            f"Falha na navegação até a categoria {category_id}: "
            f"{error}"
        ) from error

    # Verifica se o navegador recebeu uma resposta HTTP.
    if response is None:
        raise RuntimeError(
            f"Nenhuma resposta HTTP recebida para a categoria "
            f"{category_id}."
        )

    # Somente respostas HTTP 200 são aceitas.
    if response.status != 200:
        raise RuntimeError(
            f"Erro HTTP {response.status} ao consultar "
            f"a categoria {category_id}."
        )

    try:
        # Recupera o conteúdo JSON exibido pelo navegador.
        response_text = page.locator("body").inner_text()

        data = json.loads(response_text)

    except (ValueError, Exception) as error:
        raise ValueError(
            f"Não foi possível interpretar a resposta JSON "
            f"da categoria {category_id}."
        ) from error

    # Confirma que a resposta possui a estrutura esperada.
    validate_category_response(
        data,
        category_id,
    )

    logging.info(
        "Categoria %s consultada com sucesso.",
        category_id,
    )

    return data


# ============================================================
# CACHE DAS CATEGORIAS
# ============================================================

def load_or_fetch_category(
    page: Page,
    category: dict,
    refresh_catalog: bool = False,
) -> dict:
    """
    Recupera os dados de uma categoria do cache ou consulta a API.

    Comportamento:

    1. Se existir um cache válido e não houver pedido de atualização,
       utiliza o arquivo local sem fazer uma nova requisição.

    2. Se o cache não existir ou estiver inválido, consulta a API.

    3. Se --refresh-catalog for utilizado, ignora o cache e consulta
       novamente a API.

    Cada categoria possui seu próprio arquivo de cache.
    """

    category_id = category["category_id"]
    category_name = category["category_name"]

    cache_path = (
        CATALOG_PATH
        / f"category_{category_id}_raw.json"
    )

    # Tenta recuperar os dados locais quando a atualização não foi
    # solicitada explicitamente.
    if cache_path.exists() and not refresh_catalog:

        try:
            cached_data = read_json(cache_path)

            # Um cache só é aceito se mantiver a estrutura esperada.
            validate_category_response(
                cached_data,
                category_id,
            )

            logging.info(
                "Cache utilizado: %s (ID %s).",
                category_name,
                category_id,
            )

            return cached_data

        except (ValueError, OSError, TypeError) as error:
            logging.warning(
                "Cache inválido para %s. Será feita nova consulta. "
                "Detalhe: %s",
                category_name,
                error,
            )

    elif refresh_catalog:
        logging.info(
            "Atualização solicitada para %s (ID %s).",
            category_name,
            category_id,
        )

    # Consulta a API quando não existe cache válido ou quando
    # o usuário solicitou uma atualização.
    data = fetch_category(
        page,
        category_id,
    )

    # Preserva a resposta original para uso futuro.
    save_json(
        cache_path,
        data,
    )

    logging.info(
        "Cache salvo: %s.",
        cache_path,
    )

    return data


# ============================================================
# NORMALIZAÇÃO DO CATÁLOGO
# ============================================================

def normalize_catalog(
    category_data: list[tuple[dict, dict]],
) -> list[dict]:
    """
    Transforma as respostas originais da API em uma lista padronizada.

    A API organiza os torneios dentro de grupos.
    Esta função percorre os grupos e extrai os dados relevantes
    de cada torneio.

    Cada registro normalizado contém:
        tournament_id
        tournament_name
        tournament_slug
        category_id
        category
        category_slug

    A normalização mantém o catálogo independente da estrutura
    original de agrupamento utilizada pelo SofaScore.
    """

    catalog = []

    for category_config, response_data in category_data:

        configured_category_id = category_config["category_id"]
        configured_category_name = category_config["category_name"]

        groups = response_data.get("groups", [])

        for group in groups:

            tournaments = group.get("uniqueTournaments", [])

            for tournament in tournaments:

                # Ignora registros incompletos ou inesperados.
                if not isinstance(tournament, dict):
                    continue

                tournament_id = tournament.get("id")
                tournament_name = tournament.get("name")

                if not isinstance(tournament_id, int):
                    continue

                if not isinstance(tournament_name, str):
                    continue

                # A API pode fornecer informações da categoria
                # dentro de cada torneio.
                category_info = tournament.get("category") or {}

                normalized_tournament = {
                    "tournament_id": tournament_id,
                    "tournament_name": tournament_name,
                    "tournament_slug": tournament.get("slug"),
                    "category_id": (
                        category_info.get("id")
                        or configured_category_id
                    ),
                    "category": (
                        category_info.get("name")
                        or configured_category_name
                    ),
                    "category_slug": category_info.get("slug"),
                }

                catalog.append(normalized_tournament)

    return catalog


def remove_duplicates(
    catalog: list[dict],
) -> list[dict]:
    """
    Remove torneios duplicados do catálogo.

    Um mesmo torneio pode aparecer mais de uma vez nas respostas
    de categorias diferentes.

    O ID do torneio é utilizado como identificador único.
    A primeira ocorrência é preservada.
    """

    unique_tournaments = {}
    
    for tournament in catalog:
        tournament_id = tournament["tournament_id"]

        if tournament_id not in unique_tournaments:
            unique_tournaments[tournament_id] = tournament

    return list(unique_tournaments.values())


# ============================================================
# SELEÇÃO DOS TORNEIOS DA PIPELINE
# ============================================================

def select_tournaments(
    catalog: list[dict],
    selected_ids: list[int],
) -> list[dict]:
    """
    Seleciona no catálogo completo somente os torneios configurados.

    O catálogo pode conter centenas de competições.
    A pipeline operacional trabalhará apenas com os IDs definidos
    em selected_tournament_ids no arquivo de configuração.

    Se algum ID solicitado não existir no catálogo, a função
    interrompe o processo e informa quais IDs estão ausentes.
    """

    catalog_by_id = {
        tournament["tournament_id"]: tournament
        for tournament in catalog
    }

    selected = []
    missing_ids = []

    # Mantém a ordem dos IDs definida no arquivo de configuração.
    for tournament_id in selected_ids:

        tournament = catalog_by_id.get(tournament_id)

        if tournament is None:
            missing_ids.append(tournament_id)
            continue

        selected.append(tournament)

    if missing_ids:
        raise ValueError(
            "Os seguintes IDs selecionados não foram encontrados "
            f"no catálogo: {missing_ids}. "
            "Verifique as categorias configuradas ou atualize "
            "o catálogo com --refresh-catalog."
        )

    return selected


# ============================================================
# ARGUMENTOS DE EXECUÇÃO
# ============================================================

def parse_arguments() -> argparse.Namespace:
    """
    Define os argumentos opcionais aceitos pelo script.

    --refresh-catalog:
        Ignora os caches existentes e consulta novamente todas
        as categorias configuradas.
    """

    parser = argparse.ArgumentParser(
        description=(
            "Coleta e seleciona torneios do SofaScore."
        )
    )

    parser.add_argument(
        "--refresh-catalog",
        action="store_true",
        help=(
            "Atualiza os dados de todas as categorias, "
            "ignorando os arquivos de cache."
        ),
    )

    return parser.parse_args()


# ============================================================
# EXECUÇÃO PRINCIPAL
# ============================================================

def main() -> None:
    """
    Coordena toda a execução da etapa 01.

    Sequência:
        1. Lê a configuração.
        2. Consulta ou recupera o cache de cada categoria.
        3. Normaliza os dados.
        4. Remove duplicidades.
        5. Salva o catálogo completo.
        6. Seleciona os torneios configurados.
        7. Salva o arquivo operacional tournaments.json.
    """

    configure_logging()

    args = parse_arguments()

    logging.info("=" * 60)
    logging.info("INICIANDO ETAPA 01 — COLETA DE TORNEIOS")
    logging.info("=" * 60)

    # --------------------------------------------------------
    # 1. Carrega as configurações externas.
    # --------------------------------------------------------

    config = load_config()

    categories = config["source_categories"]
    selected_ids = config["selected_tournament_ids"]

    logging.info(
        "Categorias configuradas: %s",
        len(categories),
    )

    logging.info(
        "Torneios selecionados: %s",
        len(selected_ids),
    )

    # --------------------------------------------------------
    # 2. Consulta as categorias ou recupera seus dados do cache.
    # --------------------------------------------------------

    category_data = []

    with sync_playwright() as playwright:

        browser = playwright.chromium.launch(
            headless=HEADLESS,
        )

        context = browser.new_context()

        page = context.new_page()

        try:
            # Abre o domínio antes das consultas à API.
            page.goto(
                "https://www.sofascore.com",
                wait_until="domcontentloaded",
                timeout=TIMEOUT,
            )

            for category in categories:

                category_id = category["category_id"]

                logging.info(
                    "Processando categoria: %s (ID %s).",
                    category["category_name"],
                    category_id,
                )

                response_data = load_or_fetch_category(
                    page=page,
                    category=category,
                    refresh_catalog=args.refresh_catalog,
                )

                category_data.append(
                    (category, response_data)
                )

        finally:
            # Fecha os recursos do navegador mesmo se ocorrer uma falha.
            context.close()
            browser.close()

    # --------------------------------------------------------
    # 3. Normaliza os dados de todas as categorias.
    # --------------------------------------------------------

    catalog = normalize_catalog(category_data)

    # Remove eventuais torneios repetidos.
    catalog = remove_duplicates(catalog)

    if not catalog:
        raise ValueError(
            "O catálogo ficou vazio após a normalização."
        )

    logging.info(
        "Torneios encontrados no catálogo: %s",
        len(catalog),
    )

    # --------------------------------------------------------
    # 4. Salva o catálogo completo.
    # --------------------------------------------------------

    save_json(
        CATALOG_NORMALIZED_PATH,
        catalog,
    )

    logging.info(
        "Catálogo completo salvo em: %s",
        CATALOG_NORMALIZED_PATH,
    )

    # --------------------------------------------------------
    # 5. Seleciona somente os torneios da pipeline.
    # --------------------------------------------------------

    selected_tournaments = select_tournaments(
        catalog=catalog,
        selected_ids=selected_ids,
    )

    # --------------------------------------------------------
    # 6. Salva a lista operacional para a próxima etapa.
    # --------------------------------------------------------

    save_json(
        SELECTED_PATH,
        selected_tournaments,
    )

    logging.info(
        "Torneios selecionados: %s",
        len(selected_tournaments),
    )

    for tournament in selected_tournaments:
        logging.info(
            "  - %s (ID %s) | Categoria: %s",
            tournament["tournament_name"],
            tournament["tournament_id"],
            tournament["category"],
        )

    logging.info("=" * 60)
    logging.info("ETAPA 01 CONCLUÍDA COM SUCESSO")
    logging.info("=" * 60)


# ============================================================
# PONTO DE ENTRADA
# ============================================================

if __name__ == "__main__":

    try:
        main()

    except KeyboardInterrupt:
        logging.warning(
            "Execução interrompida pelo usuário."
        )
        sys.exit(130)

    except Exception as error:
        logging.exception(
            "Falha na etapa 01: %s",
            error,
        )
        sys.exit(1)
