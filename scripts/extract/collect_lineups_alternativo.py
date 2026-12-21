# =============================================================================
# collect_lineups.py
# =============================================================================
# Coleta as escalações das partidas do SofaScore utilizando Playwright.
#
# Padrões:
#   - Ano: 2026
#   - Clubes: todos (use --team-id para filtrar um clube)
#   - --all-years: considera todos os anos disponíveis no Parquet
#
# O processo utiliza um estado incremental para evitar abrir milhares de
# arquivos JSON em todas as execuções.
#
# A primeira execução cria o estado e NÃO consulta a API.
# A classificação de partidas ainda não registradas também é local e
# NÃO consulta a API. A execução seguinte processa as pendências.
# =============================================================================

import argparse
import json
import logging
import os
import shutil
import time
from datetime import datetime, timezone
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

DEFAULT_FILTER_YEAR = datetime.now().year

STATE_PATH = SAVE_PATH / "lineups_state.json"

BACKUP_PATH = PROJECT_ROOT / "backups" / "lineups_state"

STATE_SCHEMA_VERSION = 1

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
    """Lê e valida os filtros da execução."""

    parser = argparse.ArgumentParser(
        description="Coleta escalações do SofaScore com controle incremental."
    )

    parser.add_argument(
        "year",
        nargs="?",
        type=int,
        default=DEFAULT_FILTER_YEAR,
        help=f"Ano das partidas. Padrão: {DEFAULT_FILTER_YEAR}.",
    )

    parser.add_argument(
        "--all-years",
        action="store_true",
        help="Considera todos os anos disponíveis no matches.parquet.",
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limita a quantidade de partidas pendentes processadas.",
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
        help="Filtra por um clube específico. Sem esse argumento, considera todos.",
    )

    parser.add_argument(
        "--tournament-id",
        type=int,
        default=None,
        help="Filtra por um torneio específico.",
    )

    parser.add_argument(
        "--season-id",
        type=int,
        default=None,
        help="Filtra por uma temporada específica (Season ID).",
    )

    args = parser.parse_args()

    if not 1 <= args.year <= 9999:
        parser.error("O ano deve estar entre 1 e 9999.")

    if args.all_years and args.year != DEFAULT_FILTER_YEAR:
        parser.error("Use --all-years sem informar um ano posicional.")

    if args.limit is not None and args.limit <= 0:
        parser.error("--limit deve ser maior que zero.")

    if args.match_id is not None and args.match_id <= 0:
        parser.error("--match-id deve ser maior que zero.")

    if args.team_id is not None and args.team_id <= 0:
        parser.error("--team-id deve ser maior que zero.")

    if args.tournament_id is not None and args.tournament_id <= 0:
        parser.error("--tournament-id deve ser maior que zero.")

    if args.season_id is not None and args.season_id <= 0:
        parser.error("--season-id deve ser maior que zero.")

    return args


# =============================================================================
# CARREGAMENTO DAS PARTIDAS
# =============================================================================

def load_matches(year: int | None = DEFAULT_FILTER_YEAR) -> pd.DataFrame:
    """
    Carrega e valida o Parquet.

    year=None significa todos os anos.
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
        "home_team_id",
        "away_team_id",
    }

    missing_columns = required_columns - set(df.columns)

    if missing_columns:
        raise ValueError(
            "Colunas obrigatórias ausentes no arquivo de partidas: "
            f"{sorted(missing_columns)}"
        )

    df["match_date"] = pd.to_datetime(
        df["match_date"],
        utc=True,
        errors="coerce",
    )

    invalid_dates = int(df["match_date"].isna().sum())

    if invalid_dates:
        logger.warning(
            "Partidas descartadas por data inválida: %s",
            invalid_dates,
        )

    df = df[df["match_date"].notna()].copy()

    numeric_ids = pd.to_numeric(
        df["match_id"],
        errors="coerce",
    )

    valid_ids = (
        numeric_ids.notna()
        & (numeric_ids > 0)
        & (numeric_ids % 1 == 0)
    )

    invalid_ids = int((~valid_ids).sum())

    if invalid_ids:
        logger.warning(
            "Partidas descartadas por Match ID inválido: %s",
            invalid_ids,
        )

    df = df.loc[valid_ids].copy()

    df["match_id"] = numeric_ids.loc[valid_ids].astype("int64")

    for col in ("home_team_id", "away_team_id"):
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.drop_duplicates(
        subset=["match_id"],
        keep="first",
    )

    if year is not None:
        df = df[df["match_date"].dt.year == year].copy()

    df = df.sort_values(
        by=["match_date", "match_id"],
        ascending=[True, True],
    ).reset_index(drop=True)

    label = "todos os anos" if year is None else str(year)

    logger.info(
        "Matches selecionados para %s: %s",
        label,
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

    if "home" not in data and "away" not in data:
        return False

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
# CONTROLE INCREMENTAL (STATE)
# =============================================================================

def utc_now() -> str:
    """Retorna o horário atual em UTC, no formato ISO 8601."""

    return datetime.now(timezone.utc).isoformat()


def save_state_atomic(state: dict[str, Any]) -> None:
    """Grava o estado atomicamente."""

    STATE_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temp_path = STATE_PATH.with_suffix(".json.tmp")

    try:
        with temp_path.open(
            "w",
            encoding="utf-8",
        ) as file:

            json.dump(
                state,
                file,
                ensure_ascii=False,
                indent=2,
            )

            file.flush()
            os.fsync(file.fileno())

        os.replace(
            temp_path,
            STATE_PATH,
        )

    finally:
        if temp_path.exists():
            temp_path.unlink()


def load_state() -> dict[str, Any] | None:
    """
    Carrega o state.

    Se existir, mas estiver corrompido ou incompatível, interrompe.
    Nunca recria automaticamente um índice existente.
    """

    if not STATE_PATH.exists():
        return None

    try:
        with STATE_PATH.open(
            "r",
            encoding="utf-8",
        ) as file:

            state = json.load(file)

    except (
        OSError,
        json.JSONDecodeError,
        UnicodeDecodeError,
    ) as exc:

        raise RuntimeError(
            "State existente não pôde ser lido. "
            f"Preserve o arquivo e investigue: {exc}"
        ) from exc

    if not isinstance(state, dict):
        raise RuntimeError(
            "State incompatível: raiz não é um objeto JSON."
        )

    if state.get("schema_version") != STATE_SCHEMA_VERSION:
        raise RuntimeError(
            "Versão do state incompatível. "
            "Não será recriado automaticamente."
        )

    if not isinstance(state.get("known_match_ids"), list):
        raise RuntimeError(
            "State inválido: known_match_ids ausente ou inválido."
        )

    if not isinstance(state.get("matches"), dict):
        raise RuntimeError(
            "State inválido: matches ausente ou inválido."
        )

    return state


def backup_state_once() -> Path | None:
    """Cria um único backup do state antes de alterá-lo na execução."""

    if not STATE_PATH.exists():
        return None

    BACKUP_PATH.mkdir(
        parents=True,
        exist_ok=True,
    )

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")

    destination = BACKUP_PATH / f"lineups_state_{stamp}.json"

    shutil.copy2(
        STATE_PATH,
        destination,
    )

    logger.info(
        "Backup do state criado: %s",
        destination,
    )

    return destination


def new_state() -> dict[str, Any]:
    """Cria a estrutura inicial do índice incremental."""

    now = utc_now()

    return {
        "schema_version": STATE_SCHEMA_VERSION,
        "created_at": now,
        "updated_at": now,
        "known_match_ids": [],
        "matches": {},
    }


def filter_matches(
    all_matches: pd.DataFrame,
    year: int | None,
    team_id: int | None,
    tournament_id: int | None,
    season_id: int | None,
) -> pd.DataFrame:
    """Aplica filtros opcionais de ano, clube, torneio e temporada."""

    selected = all_matches

    if year is not None:
        selected = selected[
            selected["match_date"].dt.year == year
        ]

    if tournament_id is not None:
        if "tournament_id" not in selected.columns:
            raise ValueError(
                "Filtro --tournament-id solicitado, mas a coluna "
                "'tournament_id' não existe no Parquet."
            )

        tournament_values = pd.to_numeric(
            selected["tournament_id"],
            errors="coerce",
        )

        selected = selected[tournament_values == tournament_id]

    if season_id is not None:
        if "season_id" not in selected.columns:
            raise ValueError(
                "Filtro --season-id solicitado, mas a coluna "
                "'season_id' não existe no Parquet."
            )

        season_values = pd.to_numeric(
            selected["season_id"],
            errors="coerce",
        )

        selected = selected[season_values == season_id]

    if team_id is not None:
        selected = selected[
            (selected["home_team_id"] == team_id)
            | (selected["away_team_id"] == team_id)
        ]

    return selected.copy().reset_index(drop=True)


def lineup_is_completed(
    data: dict[str, Any] | None,
) -> bool:
    """
    Uma escalação só é considerada concluída quando:
    - confirmed é exatamente True;
    - existe pelo menos um jogador.
    """

    return (
        isinstance(data, dict)
        and data.get("confirmed") is True
        and count_players(data) > 0
    )


def make_state_entry(
    match_id: int,
    match_date: Any,
    data: dict[str, Any] | None,
    result: str,
    attempts: int = 0,
) -> dict[str, Any]:

    valid_data = isinstance(data, dict)

    players_count = (
        count_players(data)
        if valid_data
        else 0
    )

    confirmed = (
        bool(data.get("confirmed") is True)
        if valid_data
        else False
    )

    # completed = confirmed and players_count > 0

    # return {
    #     "match_date": pd.Timestamp(match_date).isoformat(),
    #     "status": "completed" if completed else "pending",
    completed = confirmed and players_count > 0

    if result == "not_found":
        status = "unavailable"
    elif completed:
        status = "completed"
    else:
        status = "pending"

    return {
        "match_date": pd.Timestamp(match_date).isoformat(),
        "status": status,
        "attempts": attempts,
        "last_attempt": None,
        "last_result": result,
        "players_count": players_count,
        "confirmed": confirmed,
    }


def build_bootstrap_state(
    all_matches: pd.DataFrame,
    year: int | None,
    team_id: int | None,
    tournament_id: int | None,
    season_id: int | None,
) -> dict[str, Any]:
    """
    Classifica uma única vez os JSONs do escopo inicial.

    Não faz chamadas à API.
    """

    state = new_state()

    state["known_match_ids"] = sorted(
        int(value)
        for value in all_matches["match_id"].tolist()
    )

    selected = filter_matches(
        all_matches,
        year,
        team_id,
        tournament_id,
        season_id,
    )

    logger.info(
        "Bootstrap local: verificando %s arquivos de escalação.",
        len(selected),
    )

    for row in selected.itertuples(index=False):

        match_id = int(row.match_id)

        valid, data = load_existing_json(
            SAVE_PATH / f"{match_id}.json"
        )

        entry = make_state_entry(
            match_id,
            row.match_date,
            data if valid else None,
            "bootstrap",
        )

        state["matches"][str(match_id)] = entry

    state["updated_at"] = utc_now()

    completed = sum(
        value["status"] == "completed"
        for value in state["matches"].values()
    )

    pending = len(state["matches"]) - completed

    logger.info(
        "Bootstrap: concluídas=%s | pendentes=%s",
        completed,
        pending,
    )

    return state


def reconcile_state(
    state: dict[str, Any],
    all_matches: pd.DataFrame,
) -> bool:
    """
    Atualiza os IDs conhecidos a partir do Parquet.

    Não abre JSONs.
    """

    old_ids = set(
        int(value)
        for value in state["known_match_ids"]
    )

    current_ids = set(
        int(value)
        for value in all_matches["match_id"].tolist()
    )

    added = current_ids - old_ids

    if not added:
        return False

    state["known_match_ids"] = sorted(
        old_ids | current_ids
    )

    state["updated_at"] = utc_now()

    logger.info(
        "Novos Match IDs encontrados no Parquet: %s",
        len(added),
    )

    return True


def classify_untracked_matches(
    state: dict[str, Any],
    all_matches: pd.DataFrame,
    year: int | None,
    team_id: int | None,
    tournament_id: int | None,
    season_id: int | None,
) -> int:
    """
    Classifica localmente partidas ainda não presentes no state.

    Permite ampliar o escopo:
    - de um clube para todos os clubes;
    - de um ano para todos os anos;
    - de um ano para outro.

    Não faz chamadas à API.
    """

    selected = filter_matches(
        all_matches,
        year,
        team_id,
        tournament_id,
        season_id,
    )

    tracked = set(
        state["matches"].keys()
    )

    missing = selected[
        ~selected["match_id"]
        .astype("int64")
        .astype(str)
        .isin(tracked)
    ]

    if missing.empty:
        return 0

    logger.info(
        "Classificando localmente %s partida(s) novas no escopo.",
        len(missing),
    )

    for row in missing.itertuples(index=False):

        match_id = int(row.match_id)

        valid, data = load_existing_json(
            SAVE_PATH / f"{match_id}.json"
        )

        state["matches"][str(match_id)] = make_state_entry(
            match_id,
            row.match_date,
            data if valid else None,
            "scope_classification",
        )

    state["updated_at"] = utc_now()

    return len(missing)


def select_pending_matches(
    all_matches: pd.DataFrame,
    state: dict[str, Any],
    year: int | None,
    team_id: int | None,
    tournament_id: int | None,
    season_id: int | None,
    match_id: int | None,
    limit: int | None,
) -> pd.DataFrame:
    """
    Seleciona partidas pendentes usando o state.

    Não abre JSONs para identificar pendências.
    """

    selected = filter_matches(
        all_matches,
        year,
        team_id,
        tournament_id,
        season_id,
    )

    if match_id is not None:

        selected = selected[
            selected["match_id"] == match_id
        ].copy()

        if selected.empty:
            raise ValueError(
                f"Match ID {match_id} não encontrado nos filtros informados."
            )

        return selected.reset_index(drop=True)

    pending_ids = {
        int(match_key)
        for match_key, entry in state["matches"].items()
        if entry.get("status") == "pending"
    }

    selected = selected[
        selected["match_id"].isin(pending_ids)
    ].copy()

    if limit is not None:
        selected = selected.head(limit)

    return selected.reset_index(drop=True)


def update_state_after_match(
    state: dict[str, Any],
    match_id: int,
    result: str,
    match_date: Any,
) -> None:
    """Atualiza o estado após o processamento de uma partida."""

    key = str(match_id)

    previous = state["matches"].get(key, {})

    valid, data = load_existing_json(
        SAVE_PATH / f"{match_id}.json"
    )

    attempts = int(previous.get("attempts", 0)) + 1

    entry = make_state_entry(
        match_id,
        match_date,
        data if valid else None,
        result,
        attempts=attempts,
    )

    entry["last_attempt"] = utc_now()
    entry["last_result"] = result

    state["matches"][key] = entry
    state["updated_at"] = utc_now()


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

        try:
            response_body = response.text()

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

    # if status == 404:
    #     return None
    if status == 404:

        try:
            response_body = response.text()

            if len(response_body) > 1500:
                response_body = response_body[:1500]

        except Exception as exc:
            response_body = f"Erro ao ler resposta: {exc}"

        logger.warning("DIAGNÓSTICO HTTP 404")
        logger.warning("Match ID: %s", match_id)
        logger.warning("URL: %s", response.url)
        logger.warning("Corpo da resposta: %s", response_body)

        return None

    # -------------------------------------------------------------------------
    # HTTP 403/429: interrompe a coleta.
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
    """Executa a coleta incremental de escalações."""

    args = parse_arguments()

    selected_year = (
        None
        if args.all_years
        else args.year
    )

    year_label = (
        "todos os anos"
        if selected_year is None
        else str(selected_year)
    )

    team_label = (
        "todos os clubes"
        if args.team_id is None
        else f"Team ID {args.team_id}"
    )

    tournament_label = (
        "todos os torneios"
        if args.tournament_id is None
        else f"Tournament ID {args.tournament_id}"
    )

    season_label = (
        "todas as temporadas"
        if args.season_id is None
        else f"Season ID {args.season_id}"
    )

    logger.info("=" * 68)
    logger.info("COLETA INCREMENTAL DE ESCALAÇÕES")
    logger.info(
        "Ano: %s | Torneio: %s | Temporada: %s | Clubes: %s",
        year_label,
        tournament_label,
        season_label,
        team_label,
    )
    logger.info("=" * 68)

    SAVE_PATH.mkdir(
        parents=True,
        exist_ok=True,
    )

    # Carrega o Parquet uma única vez.
    all_matches = load_matches(selected_year)

    # Carrega o estado incremental.
    state = load_state()

    def migrate_not_found_entries(
        state: dict[str, Any],
    ) -> int:
        """
        Atualiza registros antigos que retornaram HTTP 404.

        Evita que partidas já identificadas como não encontradas
        continuem sendo selecionadas automaticamente.
        """

        migrated = 0

        for entry in state["matches"].values():

            if (
                entry.get("status") == "pending"
                and entry.get("last_result") == "not_found"
            ):
                entry["status"] = "unavailable"
                migrated += 1

        if migrated:
            state["updated_at"] = utc_now()

            logger.info(
                "Registros antigos migrados para unavailable: %s",
                migrated,
            )

        return migrated

    # -------------------------------------------------------------------------
    # PRIMEIRA EXECUÇÃO: BOOTSTRAP LOCAL
    # -------------------------------------------------------------------------
    # Classifica os JSONs do escopo solicitado.
    # Não faz requisições à API.
    # -------------------------------------------------------------------------

    if state is None:

        logger.warning(
            "State inexistente. Iniciando bootstrap local."
        )

        state = build_bootstrap_state(
            all_matches,
            selected_year,
            args.team_id,
            args.tournament_id,
            args.season_id,
        )

        save_state_atomic(state)

        logger.info(
            "BOOTSTRAP CONCLUÍDO. Nenhuma requisição à API foi realizada."
        )

        logger.info(
            "Execute novamente o mesmo comando para processar as pendências."
        )

        return

    # -------------------------------------------------------------------------
    # RECONCILIAÇÃO
    # -------------------------------------------------------------------------
    # Atualiza os IDs conhecidos sem abrir arquivos JSON.
    # -------------------------------------------------------------------------

    # changed = reconcile_state(
    #     state,
    #     all_matches,
    # )
    migrated = migrate_not_found_entries(state)

    changed = reconcile_state(
        state,
        all_matches,
    )

    # -------------------------------------------------------------------------
    # CLASSIFICAÇÃO DE PARTIDAS FORA DO ESCOPO ANTERIOR
    # -------------------------------------------------------------------------
    # Exemplo:
    # - Antes: somente Vasco.
    # - Agora: todos os clubes.
    #
    # Somente os arquivos ainda não registrados no state são abertos.
    # Não há chamadas à API nesta etapa.
    # -------------------------------------------------------------------------

    newly_classified = classify_untracked_matches(
        state,
        all_matches,
        selected_year,
        args.team_id,
        args.tournament_id,
        args.season_id,
    )

    # if changed or newly_classified:

    #     backup_state_once()

    #     save_state_atomic(state)
    if changed or newly_classified or migrated:

        backup_state_once()

        save_state_atomic(state)

    # Se houve ampliação do escopo, primeiro termina a classificação local.
    # A coleta via API fica para a próxima execução.

    if newly_classified:

        logger.info(
            "%s partida(s) classificadas localmente. "
            "Nenhuma chamada à API foi realizada nesta execução. "
            "Rode novamente para processar as pendências.",
            newly_classified,
        )

        return

    # -------------------------------------------------------------------------
    # SELEÇÃO DAS PENDÊNCIAS
    # -------------------------------------------------------------------------

    matches = select_pending_matches(
        all_matches=all_matches,
        state=state,
        year=selected_year,
        team_id=args.team_id,
        tournament_id=args.tournament_id,
        season_id=args.season_id,
        match_id=args.match_id,
        limit=args.limit,
    )

    if matches.empty:

        logger.info(
            "Nenhuma partida pendente para os filtros informados."
        )

        return

    # -------------------------------------------------------------------------
    # BACKUP DO STATE
    # -------------------------------------------------------------------------
    # Um único backup antes das alterações de status desta execução.
    # Se já houve backup durante a reconciliação/classificação, não duplica.
    # -------------------------------------------------------------------------

    # if not changed and not newly_classified:
    #     backup_state_once()
    if not changed and not newly_classified and not migrated:
        backup_state_once()

    # -------------------------------------------------------------------------
    # CONTADORES
    # -------------------------------------------------------------------------

    counters = {
        "new": 0,
        "updated": 0,
        "skipped": 0,
        "pending": 0,
        "not_found": 0,
        "failed": 0,
    }

    # -------------------------------------------------------------------------
    # PLAYWRIGHT
    # -------------------------------------------------------------------------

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

                        update_state_after_match(
                            state,
                            match_id,
                            result,
                            row.match_date,
                        )

                        # Salva o estado após cada partida.
                        save_state_atomic(state)

                    except FatalHTTPError:

                        logger.critical(
                            "HTTP 403/429. Coleta interrompida; "
                            "a partida permanece pendente."
                        )

                        previous = state["matches"].get(
                            str(match_id),
                            {},
                        )

                        state["matches"][str(match_id)] = {
                            **previous,
                            "status": "pending",
                            "attempts": int(
                                previous.get("attempts", 0)
                            ) + 1,
                            "last_attempt": utc_now(),
                            "last_result": "fatal_http_error",
                        }

                        state["updated_at"] = utc_now()

                        save_state_atomic(state)

                        raise

                    except Exception:

                        logger.exception(
                            "Erro inesperado no Match ID %s.",
                            match_id,
                        )

                        counters["failed"] += 1

                        previous = state["matches"].get(
                            str(match_id),
                            {},
                        )

                        state["matches"][str(match_id)] = {
                            **previous,
                            "status": "pending",
                            "attempts": int(
                                previous.get("attempts", 0)
                            ) + 1,
                            "last_attempt": utc_now(),
                            "last_result": "unexpected_error",
                        }

                        state["updated_at"] = utc_now()

                        save_state_atomic(state)

                    # Aguarda entre partidas, exceto após a última.
                    if position < total_matches:
                        time.sleep(SLEEP_BETWEEN_REQUESTS)

            finally:
                context.close()

        finally:
            browser.close()

    # -------------------------------------------------------------------------
    # RELATÓRIO FINAL
    # -------------------------------------------------------------------------

    logger.info("")
    logger.info("=" * 68)
    logger.info("COLETA DE ESCALAÇÕES FINALIZADA")
    logger.info("=" * 68)

    logger.info(
        "Ano: %s | Torneio: %s | Temporada: %s | Clubes: %s",
        year_label,
        tournament_label,
        season_label,
        team_label,
    )

    logger.info(
        "Partidas processadas: %s",
        len(matches),
    )

    logger.info(
        "Novas: %s",
        counters["new"],
    )

    logger.info(
        "Atualizadas: %s",
        counters["updated"],
    )

    logger.info(
        "Ignoradas: %s",
        counters["skipped"],
    )

    logger.info(
        "Pendentes: %s",
        counters["pending"],
    )

    logger.info(
        "Não encontradas (404): %s",
        counters["not_found"],
    )

    logger.info(
        "Falhas técnicas: %s",
        counters["failed"],
    )

    logger.info(
        "State: %s",
        STATE_PATH,
    )

    logger.info("=" * 68)


# =============================================================================
# PONTO DE ENTRADA
# =============================================================================

if __name__ == "__main__":
    main()