
import argparse
import json
import logging
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError


# ============================================================
# LOGGING
# ============================================================

# Configura o padrão das mensagens exibidas durante a execução.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)


# ============================================================
# CONFIGURAÇÕES DO PROJETO
# ============================================================

# Localiza a raiz do projeto independentemente do diretório
# a partir do qual este script for executado.
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Endpoint utilizado para consultar os torneios do Sofascore.
BASE_URL = "https://www.sofascore.com/api/v1"

# Identificador padrão do Vasco da Gama no Sofascore.
DEFAULT_TEAM_ID = 1974

# Diretório destinado aos dados brutos e normalizados.
RAW_PATH = PROJECT_ROOT / "data" / "raw" / "tournaments"

# Executa o Chromium sem abrir uma janela gráfica.
# Altere para False temporariamente quando precisar diagnosticar
# visualmente algum problema na navegação.
HEADLESS = True

# Tempo máximo de espera para operações do navegador (milissegundos).
TIMEOUT = 60000


# ============================================================
# ARGUMENTOS DE EXECUÇÃO
# ============================================================

def parse_arguments() -> argparse.Namespace:
    """
    Processa os argumentos informados na execução do script.

    Permite informar um TEAM_ID personalizado.
    Quando nenhum argumento é fornecido, utiliza o Vasco como padrão.
    """

    parser = argparse.ArgumentParser(
        description="Coleta os torneios disponíveis para uma equipe no Sofascore."
    )

    parser.add_argument(
        "team_id",
        nargs="?",
        type=int,
        default=DEFAULT_TEAM_ID,
        help=f"Identificador da equipe no Sofascore (padrão: {DEFAULT_TEAM_ID}).",
    )

    args = parser.parse_args()

    # Impede a utilização de identificadores inválidos.
    if args.team_id <= 0:
        parser.error("O TEAM_ID deve ser um número inteiro positivo.")

    return args


# ============================================================
# REQUEST
# ============================================================

def fetch_tournaments(team_id: int) -> dict[str, Any]:
    """
    Consulta os torneios associados a uma equipe no Sofascore.

    Utiliza Playwright com Chromium para realizar a navegação
    até o endpoint e obter a resposta JSON.

    Valida o status HTTP e a estrutura básica da resposta.

    Retorna:
        dict: resposta original da API.
    """

    url = f"{BASE_URL}/team/{team_id}/unique-tournaments"

    logger.info("Consultando endpoint: %s", url)

    try:
        with sync_playwright() as playwright:

            # Inicializa o navegador Chromium.
            browser = playwright.chromium.launch(
                headless=HEADLESS
            )

            try:
                # Cria um contexto isolado para a navegação.
                context = browser.new_context()

                try:
                    # Abre uma nova página dentro do contexto.
                    page = context.new_page()

                    page.set_default_timeout(TIMEOUT)

                    # Navega até o endpoint da API.
                    response = page.goto(
                        url,
                        wait_until="domcontentloaded",
                        timeout=TIMEOUT,
                    )

                    # Verifica se houve uma resposta HTTP.
                    if response is None:
                        raise RuntimeError(
                            "O navegador não recebeu uma resposta do endpoint."
                        )

                    status_code = response.status

                    logger.info("STATUS CODE: %s", status_code)

                    # Interrompe a operação quando a resposta HTTP não é válida.
                    if status_code != 200:
                        raise RuntimeError(
                            f"Erro na requisição — STATUS {status_code}"
                        )

                    # Converte o corpo da resposta para um objeto Python.
                    data = response.json()

                    # Valida a estrutura principal do JSON recebido.
                    if not isinstance(data, dict):
                        raise ValueError(
                            "A resposta recebida não possui estrutura JSON de objeto."
                        )

                    if "uniqueTournaments" not in data:
                        raise ValueError(
                            "Campo 'uniqueTournaments' não encontrado na resposta."
                        )

                    if not isinstance(data["uniqueTournaments"], list):
                        raise ValueError(
                            "O campo 'uniqueTournaments' não contém uma lista."
                        )

                    return data

                finally:
                    # Fecha o contexto e libera os recursos da página.
                    context.close()

            finally:
                # Garante o fechamento do navegador mesmo em caso de erro.
                browser.close()

    except PlaywrightTimeoutError:
        logger.exception("TIMEOUT durante a coleta dos torneios.")
        raise


# ============================================================
# SAVE JSON
# ============================================================

def save_json(data: Any, file_path: Path) -> None:
    """
    Salva os dados em formato JSON no diretório especificado.

    A gravação utiliza um arquivo temporário no mesmo diretório.
    Após a conclusão, o arquivo temporário substitui o definitivo.

    Essa estratégia reduz o risco de deixar arquivos parcialmente
    gravados quando ocorre uma falha durante a escrita.
    """

    # Garante que o diretório de destino exista.
    file_path.parent.mkdir(parents=True, exist_ok=True)

    temp_file = file_path.with_suffix(file_path.suffix + ".tmp")

    try:
        with temp_file.open("w", encoding="utf-8") as file:
            json.dump(
                data,
                file,
                ensure_ascii=False,
                indent=4,
            )

        # Substitui o arquivo definitivo somente após a gravação.
        temp_file.replace(file_path)

        logger.info("Arquivo salvo: %s", file_path)

    except Exception:
        # Remove o arquivo temporário se a gravação não for concluída.
        temp_file.unlink(missing_ok=True)
        raise


# ============================================================
# NORMALIZATION
# ============================================================

def normalize_tournaments(
    data: dict[str, Any]
) -> list[dict[str, Any]]:
    """
    Normaliza os torneios recebidos da API.

    Mantém os campos utilizados anteriormente pelo projeto:

    - tournament_id
    - tournament_name
    - tournament_slug
    - category
    - category_slug

    A resposta original não é modificada.
    """

    unique_tournaments = data.get("uniqueTournaments", [])

    if not isinstance(unique_tournaments, list):
        raise ValueError(
            "Não foi possível normalizar: uniqueTournaments não é uma lista."
        )

    tournaments = []

    for tournament in unique_tournaments:

        # Ignora registros que não sejam objetos JSON.
        if not isinstance(tournament, dict):
            logger.warning(
                "Registro de torneio ignorado: formato inválido."
            )
            continue

        # Obtém os dados da categoria.
        category_data = tournament.get("category") or {}

        # Evita erros quando a categoria possui estrutura inesperada.
        if not isinstance(category_data, dict):
            logger.warning(
                "Categoria inválida no torneio: %s",
                tournament.get("name"),
            )
            category_data = {}

        # Constrói o registro com os campos padronizados do projeto.
        normalized_tournament = {
            "tournament_id": tournament.get("id"),
            "tournament_name": tournament.get("name"),
            "tournament_slug": tournament.get("slug"),
            "category": category_data.get("name"),
            "category_slug": category_data.get("slug"),
        }

        tournaments.append(normalized_tournament)

    logger.info(
        "TORNEIOS NORMALIZADOS: %s",
        len(tournaments),
    )

    return tournaments


# ============================================================
# REMOVE DUPLICATES
# ============================================================

def remove_duplicates(
    tournaments: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """
    Remove torneios duplicados utilizando tournament_id como chave.

    A ordem original dos registros é preservada.

    Quando um identificador aparece mais de uma vez, o último
    registro substitui o anterior.

    Registros sem identificador são descartados, pois não podem
    ser identificados com segurança para deduplicação.
    """

    clean_tournaments = {}
    invalid_records = 0

    for tournament in tournaments:

        tournament_id = tournament.get("tournament_id")

        # Descarta registros sem identificador.
        if tournament_id is None:
            invalid_records += 1
            continue

        clean_tournaments[tournament_id] = tournament

    if invalid_records:
        logger.warning(
            "REGISTROS SEM tournament_id DESCARTADOS: %s",
            invalid_records,
        )

    result = list(clean_tournaments.values())

    logger.info(
        "TORNEIOS APÓS DEDUPLICAÇÃO: %s",
        len(result),
    )

    return result


# ============================================================
# MAIN
# ============================================================

def main() -> None:
    """
    Coordena o processo completo de coleta de torneios.

    Etapas:

    1. Processa os argumentos de execução.
    2. Consulta o endpoint do Sofascore.
    3. Salva a resposta original da API.
    4. Normaliza os registros de torneios.
    5. Remove registros duplicados.
    6. Salva os dados normalizados.
    7. Registra o resumo da execução.
    """

    args = parse_arguments()
    team_id = args.team_id

    logger.info("=" * 60)
    logger.info(
        "INICIANDO COLETA DE TORNEIOS — TEAM_ID: %s",
        team_id,
    )
    logger.info("=" * 60)

    # Define os caminhos dos arquivos de saída.
    raw_file = RAW_PATH / f"team_{team_id}_tournaments_raw.json"
    clean_file = RAW_PATH / f"team_{team_id}_tournaments.json"

    # 1. Consulta a API e recebe os dados originais.
    data = fetch_tournaments(team_id)

    # 2. Preserva a resposta original antes de qualquer transformação.
    save_json(data, raw_file)

    # 3. Converte os registros para a estrutura padronizada do projeto.
    tournaments = normalize_tournaments(data)

    # 4. Remove registros duplicados.
    clean_tournaments = remove_duplicates(tournaments)

    # 5. Salva os dados normalizados.
    save_json(clean_tournaments, clean_file)

    # 6. Registra o resumo da execução.
    logger.info("=" * 60)
    logger.info("COLETA DE TORNEIOS FINALIZADA")
    logger.info("TEAM_ID: %s", team_id)
    logger.info("TOTAL TOURNAMENTS: %s", len(clean_tournaments))
    logger.info("RAW: %s", raw_file)
    logger.info("CLEAN: %s", clean_file)
    logger.info("=" * 60)


# ============================================================
# EXECUTION
# ============================================================

if __name__ == "__main__":
    try:
        main()

    except Exception as error:
        # Registra a falha e encerra o processo com código diferente de zero.
        logger.critical("COLETA INTERROMPIDA: %s", error)
        raise SystemExit(1)
