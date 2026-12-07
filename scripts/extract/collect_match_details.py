
import argparse
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import pandas as pd
from playwright.sync_api import (
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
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

MATCHES_PATH = PROJECT_ROOT / "data" / "processed" / "matches.parquet"
SAVE_PATH = PROJECT_ROOT / "data" / "raw" / "match_details"

# Ano utilizado quando nenhum argumento de ano é informado.
DEFAULT_FILTER_YEAR = 2026

HEADLESS = True
SLEEP_BETWEEN_REQUESTS = 1
MAX_RETRIES = 3
NAVIGATION_TIMEOUT = 60000


# =====================================
# EXCEPTIONS
# =====================================

class FatalHTTPError(Exception):
    """Erro HTTP que deve interromper toda a coleta."""


class NonRetryableHTTPError(Exception):
    """Erro HTTP que não deve gerar novas tentativas."""


class CollectionError(Exception):
    """Falha definitiva na coleta de uma partida."""


# =====================================
# ARGUMENTS
# =====================================

def parse_arguments() -> argparse.Namespace:
    """Lê os parâmetros da coleta."""

    parser = argparse.ArgumentParser(
        description="Coleta detalhes das partidas do Sofascore."
    )

    parser.add_argument(
        "year",
        nargs="?",
        type=int,
        default=DEFAULT_FILTER_YEAR,
        help=(
            f"Ano das partidas. Padrão: {DEFAULT_FILTER_YEAR}. "
            "Exemplo: 2025."
        ),
    )

    parser.add_argument(
        "--all-years",
        action="store_true",
        help="Coleta partidas de todos os anos disponíveis no Parquet.",
    )

    parser.add_argument(
        "--match-id",
        type=int,
        help="Coleta somente uma partida pelo seu ID, sem exigir o Parquet.",
    )

    parser.add_argument(
        "--limit",
        type=int,
        help="Limita a quantidade de partidas processadas.",
    )

    parser.add_argument(
        "--team-id",
        type=int,
        help="Filtra as partidas pelo ID de um dos clubes participantes.",
    )

    args = parser.parse_args()

    if not 1 <= args.year <= 9999:
        parser.error("O ano deve estar entre 1 e 9999.")

    if args.match_id is not None and args.match_id <= 0:
        parser.error("--match-id deve ser um número positivo.")

    if args.limit is not None and args.limit <= 0:
        parser.error("--limit deve ser maior que zero.")

    if args.team_id is not None and args.team_id <= 0:
        parser.error("--team-id deve ser um número positivo.")

    if args.match_id is not None and (
        args.limit is not None
        or args.all_years
        or args.team_id is not None
    ):
        parser.error(
            "--match-id não pode ser combinado com "
            "--limit, --all-years ou --team-id."
        )

    if args.all_years and args.year != DEFAULT_FILTER_YEAR:
        parser.error(
            "Não informe um ano junto com --all-years."
        )

    return args


# =====================================
# LOAD MATCHES
# =====================================

def load_matches(
    year: int | None = None,
    team_id: int | None = None,
) -> pd.DataFrame:
    """
    Carrega as partidas do Parquet.

    Se year for informado, filtra somente aquele ano.
    Se year for None, retorna todos os anos disponíveis.
    """

    if not MATCHES_PATH.exists():
        raise FileNotFoundError(
            f"Arquivo não encontrado: {MATCHES_PATH}\n"
            "Execute primeiro a transformação das partidas."
        )

    df = pd.read_parquet(MATCHES_PATH)

    logger.info("Matches carregados: %s", len(df))

    required_columns = {"match_id", "match_date"}
    missing_columns = required_columns - set(df.columns)

    if missing_columns:
        raise ValueError(
            "Colunas obrigatórias ausentes no Parquet: "
            f"{sorted(missing_columns)}"
        )

    df["match_date"] = pd.to_datetime(
        df["match_date"],
        errors="coerce",
        utc=True,
    )

    invalid_dates = df["match_date"].isna().sum()

    if invalid_dates:
        logger.warning(
            "Partidas com data inválida: %s",
            invalid_dates,
        )

    if year is not None:
        df = df[df["match_date"].dt.year == year].copy()

        logger.info(
            "Filtro de ano aplicado: %s",
            year,
        )

    if team_id is not None:
        required_team_columns = {"home_team_id", "away_team_id"}
        missing_team_columns = required_team_columns - set(df.columns)

        if missing_team_columns:
            raise ValueError(
                "Colunas necessárias para filtrar por equipe ausentes no Parquet: "
                f"{sorted(missing_team_columns)}"
            )

        home_ids = pd.to_numeric(df["home_team_id"], errors="coerce")
        away_ids = pd.to_numeric(df["away_team_id"], errors="coerce")

        df = df[
            (home_ids == team_id) | (away_ids == team_id)
        ].copy()

    logger.info("Filtro de equipe aplicado: %s", team_id)

    # Aceita somente IDs numéricos, positivos e inteiros.
    numeric_ids = pd.to_numeric(
        df["match_id"],
        errors="coerce",
    )

    valid_ids = (
        numeric_ids.notna()
        & numeric_ids.gt(0)
        & numeric_ids.mod(1).eq(0)
        & numeric_ids.le(2**63 - 1)
    )

    invalid_ids = (~valid_ids).sum()

    if invalid_ids:
        logger.warning(
            "Partidas com identificador inválido: %s",
            invalid_ids,
        )

    df = df.loc[valid_ids].copy()
    df["match_id"] = numeric_ids.loc[valid_ids].astype("int64")

    df = df.drop_duplicates(subset=["match_id"])

    logger.info(
        "Matches selecionados para coleta: %s",
        len(df),
    )

    return df


# =====================================
# VALIDATE EXISTING JSON
# =====================================

def is_valid_json_file(
    file_path: Path,
    expected_match_id: int,
) -> bool:
    """Verifica se o JSON contém o evento esperado."""

    if not file_path.exists():
        return False

    try:
        with file_path.open("r", encoding="utf-8") as file:
            data = json.load(file)

        if not isinstance(data, dict):
            return False

        event = data.get("event")

        if not isinstance(event, dict):
            return False

        # Confirma se o conteúdo corresponde ao ID do arquivo.
        event_id = event.get("id")

        if event_id is None:
            return False

        return int(event_id) == expected_match_id

    except (
        json.JSONDecodeError,
        OSError,
        UnicodeDecodeError,
        TypeError,
        ValueError,
    ):
        return False


# =====================================
# SAVE RAW JSON
# =====================================

def save_json_atomic(
    data: dict[str, Any],
    output_file: Path,
) -> None:
    """Grava o JSON temporariamente e substitui o arquivo definitivo."""

    output_file.parent.mkdir(parents=True, exist_ok=True)

    temp_file = output_file.with_name(output_file.name + ".tmp")

    try:
        with temp_file.open("w", encoding="utf-8") as file:
            json.dump(
                data,
                file,
                ensure_ascii=False,
                indent=4,
            )

        os.replace(temp_file, output_file)

    finally:
        temp_file.unlink(missing_ok=True)


# =====================================
# FETCH WITH RETRY
# =====================================

def fetch_with_retry(page, url: str) -> dict[str, Any] | None:
    """
    Consulta o endpoint de detalhes.

    Retorna None para HTTP 404.
    Interrompe a coleta em HTTP 403 ou 429.
    Repete tentativas em falhas temporárias.
    """

    for attempt in range(1, MAX_RETRIES + 1):

        try:
            response = page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=NAVIGATION_TIMEOUT,
            )

            if response is None:
                raise CollectionError(
                    "Navegação não retornou uma resposta HTTP."
                )

            status_code = response.status

            if status_code == 200:
                data = response.json()

                if not isinstance(data, dict):
                    raise CollectionError(
                        "Resposta JSON não é um objeto."
                    )

                if not isinstance(data.get("event"), dict):
                    raise CollectionError(
                        "Resposta não contém o objeto 'event' esperado."
                    )

                return data

            if status_code == 404:
                logger.warning("HTTP 404 — partida não encontrada.")
                return None

            if status_code in (403, 429):
                raise FatalHTTPError(
                    f"HTTP {status_code} — acesso negado "
                    "ou limite de requisições atingido."
                )

            if 400 <= status_code < 500:
                raise NonRetryableHTTPError(
                    f"HTTP {status_code} — erro de requisição."
                )

            if status_code >= 500:
                raise CollectionError(
                    f"HTTP {status_code} — erro no servidor."
                )

            raise CollectionError(
                f"Status HTTP inesperado: {status_code}"
            )

        except FatalHTTPError:
            raise

        except NonRetryableHTTPError:
            raise

        except (
            PlaywrightTimeoutError,
            PlaywrightError,
            CollectionError,
            ValueError,
        ) as error:

            logger.warning(
                "Tentativa %s/%s falhou: %s",
                attempt,
                MAX_RETRIES,
                error,
            )

        except Exception as error:

            logger.warning(
                "Erro inesperado na tentativa %s/%s: %s",
                attempt,
                MAX_RETRIES,
                error,
            )

        if attempt < MAX_RETRIES:
            wait_time = 2 ** (attempt - 1)

            logger.info(
                "Aguardando %ss para tentar novamente...",
                wait_time,
            )

            time.sleep(wait_time)

    raise CollectionError(
        f"Falha após {MAX_RETRIES} tentativas: {url}"
    )


# =====================================
# COLLECT MATCH DETAILS
# =====================================

def collect_match_details(
    page,
    df_matches: pd.DataFrame,
) -> dict[str, int]:
    """Coleta os detalhes e preserva arquivos existentes válidos."""

    total = len(df_matches)

    stats = {
        "total": total,
        "existing_valid": 0,
        "collected": 0,
        "not_found": 0,
        "failed": 0,
        "invalid_existing": 0,
    }

    for i, row in enumerate(
        df_matches.itertuples(index=False),
        start=1,
    ):

        match_id = int(row.match_id)
        output_file = SAVE_PATH / f"{match_id}.json"

        logger.info(
            "[%s/%s] Match ID: %s",
            i,
            total,
            match_id,
        )

        if output_file.exists():

            if is_valid_json_file(output_file, match_id):
                stats["existing_valid"] += 1
                logger.info("Arquivo existente e válido — pulando.")
                continue

            stats["invalid_existing"] += 1

            logger.warning(
                "Arquivo existente inválido ou incompatível — "
                "será feita nova coleta."
            )

        url = f"{BASE_URL}/event/{match_id}"

        try:
            data = fetch_with_retry(page, url)

            if data is None:
                stats["not_found"] += 1

                logger.warning(
                    "Partida %s não encontrada.",
                    match_id,
                )

            else:
                # Confirma a identidade da partida antes de salvar.
                event_id = data["event"].get("id")

                if event_id is None or int(event_id) != match_id:
                    raise CollectionError(
                        "O ID do evento retornado não corresponde "
                        f"ao match_id solicitado: {match_id}"
                    )

                save_json_atomic(data, output_file)
                stats["collected"] += 1

                logger.info(
                    "Detalhes salvos: %s",
                    output_file.name,
                )

        except FatalHTTPError:
            logger.exception(
                "Erro crítico de acesso. Coleta interrompida."
            )
            raise

        except (
            NonRetryableHTTPError,
            CollectionError,
        ) as error:

            stats["failed"] += 1

            logger.error(
                "Falha na partida %s: %s",
                match_id,
                error,
            )

        except Exception:

            stats["failed"] += 1

            logger.exception(
                "Erro inesperado na partida %s.",
                match_id,
            )

        if i < total:
            time.sleep(SLEEP_BETWEEN_REQUESTS)

    return stats


# =====================================
# FINAL VALIDATION
# =====================================

def count_valid_files(df_matches: pd.DataFrame) -> int:
    """Conta os arquivos válidos correspondentes às partidas selecionadas."""

    valid_count = 0

    for match_id in df_matches["match_id"]:
        output_file = SAVE_PATH / f"{int(match_id)}.json"

        if is_valid_json_file(output_file, int(match_id)):
            valid_count += 1

    return valid_count


# =====================================
# MAIN
# =====================================

def main() -> None:
    """Executa a coleta e apresenta o relatório final."""

    args = parse_arguments()

    logger.info("=" * 60)
    logger.info("COLETA DE DETALHES DAS PARTIDAS")
    logger.info("=" * 60)

    if args.match_id is not None:
        # Permite testar a API sem depender do Parquet.
        df_matches = pd.DataFrame({
            "match_id": [args.match_id],
        })

        logger.info("Modo de teste: partida única.")
        logger.info("Match ID: %s", args.match_id)

    else:
        if args.all_years:
            logger.info("Modo de coleta: todos os anos disponíveis.")
            df_matches = load_matches(
            year=None,
            team_id=args.team_id,
        )

        else:
            logger.info("Ano selecionado: %s", args.year)
            df_matches = load_matches(
            year=args.year,
            team_id=args.team_id,
        )

        if args.limit is not None:
            df_matches = df_matches.head(args.limit).copy()
            logger.info("Limite aplicado: %s partidas.", args.limit)

    logger.info("Diretório de saída: %s", SAVE_PATH)

    if df_matches.empty:
        logger.warning("Nenhuma partida disponível para coleta.")
        return

    with sync_playwright() as playwright:

        browser = playwright.chromium.launch(
            headless=HEADLESS
        )

        try:
            context = browser.new_context(locale="pt-BR")

            try:
                page = context.new_page()

                page.set_default_navigation_timeout(
                    NAVIGATION_TIMEOUT
                )

                stats = collect_match_details(
                    page,
                    df_matches,
                )

            finally:
                context.close()

        finally:
            browser.close()

    valid_files = count_valid_files(df_matches)

    logger.info("")
    logger.info("=" * 60)
    logger.info("COLETA DE DETALHES FINALIZADA")
    logger.info("=" * 60)

    logger.info("Partidas selecionadas: %s", stats["total"])
    logger.info("Arquivos existentes válidos: %s", stats["existing_valid"])
    logger.info("Novas partidas coletadas: %s", stats["collected"])
    logger.info("Partidas não encontradas (404): %s", stats["not_found"])
    logger.info("Partidas com falha: %s", stats["failed"])
    logger.info(
        "Arquivos existentes inválidos identificados: %s",
        stats["invalid_existing"],
    )
    logger.info("Arquivos válidos ao final: %s", valid_files)
    logger.info("Diretório: %s", SAVE_PATH)


if __name__ == "__main__":
    main()
