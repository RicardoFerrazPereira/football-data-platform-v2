import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd
from playwright.sync_api import sync_playwright


# ============================================================
# CONFIGURAÇÕES
# ============================================================

BASE_URL = "https://www.sofascore.com/api/v1/event"

PROJECT_ROOT = Path(__file__).resolve().parents[2]

MATCHES_FILE = PROJECT_ROOT / "data" / "processed" / "matches.parquet"
OUTPUT_DIR = PROJECT_ROOT / "data" / "raw" / "statistics"

HEADLESS = True
SLEEP_BETWEEN_REQUESTS = 2
MAX_RETRIES = 3
NAVIGATION_TIMEOUT = 30000


# ============================================================
# EXCEÇÕES
# ============================================================

class FatalCollectionError(Exception):
    """Erro que exige interrupção imediata da coleta."""


# ============================================================
# ARGUMENTOS
# ============================================================

def positive_int(value):
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Informe um número inteiro.")

    if number <= 0:
        raise argparse.ArgumentTypeError("O valor precisa ser maior que zero.")

    return number


def parse_arguments():
    parser = argparse.ArgumentParser(
        description=(
            "Coleta estatísticas coletivas das partidas de um determinado ano, "
            "com filtro opcional por campeonato."
        )
    )

    parser.add_argument(
        "year",
        type=positive_int,
        help="Ano da temporada que será coletada. Exemplo: 2026.",
    )

    selection = parser.add_mutually_exclusive_group(required=True)

    selection.add_argument(
        "--team-id",
        type=positive_int,
        action="append",
        dest="team_ids",
        help=(
            "ID de um clube. Pode ser informado mais de uma vez. "
            "Exemplo: --team-id 1974 --team-id 1977."
        ),
    )

    selection.add_argument(
        "--all-teams",
        action="store_true",
        help="Coleta as estatísticas de todas as partidas da seleção.",
    )

    parser.add_argument(
        "--tournament-id",
        type=positive_int,
        help=(
            "ID do campeonato. Exemplo: --tournament-id 325 "
            "para o Campeonato Brasileiro Série A."
        ),
    )

    parser.add_argument(
        "--limit",
        type=positive_int,
        help="Limita a quantidade de partidas pendentes selecionadas.",
    )

    parser.add_argument(
        "--match-id",
        type=positive_int,
        help="Coleta somente uma partida específica.",
    )

    args = parser.parse_args()

    if args.team_ids:
        # Remove IDs repetidos, preservando a ordem.
        args.team_ids = list(dict.fromkeys(args.team_ids))

    return args


# ============================================================
# CARREGAMENTO E SELEÇÃO DAS PARTIDAS
# ============================================================

def load_matches(year, team_ids=None, all_teams=False, tournament_id=None):
    if not MATCHES_FILE.exists():
        raise FileNotFoundError(
            f"Arquivo de partidas não encontrado: {MATCHES_FILE}"
        )

    print(f"\nCarregando partidas: {MATCHES_FILE}")

    matches = pd.read_parquet(MATCHES_FILE)

    required_columns = {
        "match_id",
        "match_date",
        "home_team_id",
        "away_team_id",
    }

    # A coluna tournament_id só é obrigatória quando o filtro é solicitado.
    if tournament_id is not None:
        required_columns.add("tournament_id")

    missing_columns = required_columns - set(matches.columns)

    if missing_columns:
        raise ValueError(
            "Colunas obrigatórias ausentes em matches.parquet: "
            + ", ".join(sorted(missing_columns))
        )

    matches = matches.copy()

    matches["match_id"] = pd.to_numeric(
        matches["match_id"],
        errors="coerce",
    )

    matches["match_date"] = pd.to_datetime(
        matches["match_date"],
        errors="coerce",
    )

    matches = matches.dropna(
        subset=["match_id", "match_date"]
    )

    matches["match_id"] = matches["match_id"].astype("int64")

    # Seleção obrigatória do ano.
    matches = matches[
        matches["match_date"].dt.year == year
    ].copy()

    # Seleção opcional do campeonato.
    if tournament_id is not None:
        matches["tournament_id"] = pd.to_numeric(
            matches["tournament_id"],
            errors="coerce",
        )

        matches = matches[
            matches["tournament_id"] == tournament_id
        ].copy()

    # Seleção dos clubes, quando solicitada.
    if not all_teams:
        matches["home_team_id"] = pd.to_numeric(
            matches["home_team_id"],
            errors="coerce",
        )

        matches["away_team_id"] = pd.to_numeric(
            matches["away_team_id"],
            errors="coerce",
        )

        team_filter = (
            matches["home_team_id"].isin(team_ids)
            | matches["away_team_id"].isin(team_ids)
        )

        matches = matches[team_filter].copy()

    matches = (
        matches
        .drop_duplicates(subset=["match_id"])
        .sort_values("match_date")
        .reset_index(drop=True)
    )

    return matches


# ============================================================
# VALIDAÇÃO DO JSON
# ============================================================

def is_valid_statistics_json(data):
    if not isinstance(data, dict):
        return False

    statistics = data.get("statistics")

    if not isinstance(statistics, list):
        return False

    if not statistics:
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

                if not required_fields.issubset(item.keys()):
                    return False

    return True


# ============================================================
# ARQUIVOS
# ============================================================

def get_output_path(match_id):
    return OUTPUT_DIR / f"{match_id}.json"


def existing_valid_file(match_id):
    output_path = get_output_path(match_id)

    if not output_path.exists():
        return False

    try:
        with output_path.open("r", encoding="utf-8") as file:
            data = json.load(file)

        if is_valid_statistics_json(data):
            return True

        print(
            f"  Arquivo existente inválido. Será coletado novamente: "
            f"{output_path.name}"
        )

        return False

    except (json.JSONDecodeError, OSError):
        print(
            f"  Não foi possível validar o arquivo existente: "
            f"{output_path.name}"
        )

        return False


def save_json_atomic(match_id, data):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    output_path = get_output_path(match_id)
    temporary_path = output_path.with_suffix(".tmp")

    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            indent=2,
        )

    temporary_path.replace(output_path)


# ============================================================
# REQUISIÇÃO
# ============================================================

def fetch_statistics(page, match_id):
    url = f"{BASE_URL}/{match_id}/statistics"

    response = page.goto(
        url,
        wait_until="domcontentloaded",
        timeout=NAVIGATION_TIMEOUT,
    )

    if response is None:
        raise RuntimeError(
            f"Não foi recebida resposta HTTP para a partida {match_id}."
        )

    status = response.status

    if status == 403:
        raise FatalCollectionError(
            "HTTP 403: acesso proibido pelo servidor."
        )

    if status == 429:
        raise FatalCollectionError(
            "HTTP 429: limite de requisições atingido."
        )

    if status == 404:
        print("  HTTP 404: estatísticas não encontradas.")
        return None

    if status >= 500:
        raise RuntimeError(
            f"Erro HTTP {status} no servidor."
        )

    if status != 200:
        raise FatalCollectionError(
            f"HTTP {status}: requisição não autorizada ou inválida."
        )

    try:
        data = response.json()
    except Exception as error:
        raise RuntimeError(
            f"Não foi possível interpretar o JSON: {error}"
        )

    if not is_valid_statistics_json(data):
        raise RuntimeError(
            "A resposta não apresentou a estrutura esperada de estatísticas."
        )

    return data


def fetch_with_retry(page, match_id):
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            return fetch_statistics(page, match_id)

        except FatalCollectionError:
            raise

        except Exception as error:
            print(
                f"  Tentativa {attempt}/{MAX_RETRIES} falhou: {error}"
            )

            if attempt == MAX_RETRIES:
                print("  Partida não coletada após as tentativas.")
                return False

            wait_time = 2 ** (attempt - 1)

            print(f"  Aguardando {wait_time} segundo(s)...")
            time.sleep(wait_time)

    return False


# ============================================================
# PROCESSAMENTO
# ============================================================

def process_match(page, match_id):
    if existing_valid_file(match_id):
        print("  Já existe um arquivo válido. Pulando.")
        return "skipped"

    print(f"\nPartida {match_id}")

    data = fetch_with_retry(page, match_id)

    if data is False:
        return "error"

    if data is None:
        return "not_found"

    save_json_atomic(match_id, data)

    print(f"  Estatísticas salvas: {match_id}.json")

    return "collected"


# ============================================================
# EXECUÇÃO
# ============================================================

def main():
    args = parse_arguments()

    team_ids = args.team_ids
    all_teams = args.all_teams

    if all_teams:
        selection_description = "Todos os clubes"
    else:
        selection_description = (
            "Clubes: " + ", ".join(str(team_id) for team_id in team_ids)
        )

    print("\n" + "=" * 60)
    print("COLETA DE ESTATÍSTICAS DAS PARTIDAS")
    print("=" * 60)
    print(f"Ano: {args.year}")
    print(f"Seleção: {selection_description}")

    if args.tournament_id is not None:
        print(f"Campeonato (tournament_id): {args.tournament_id}")
    else:
        print("Campeonato: todos")

    matches = load_matches(
        year=args.year,
        team_ids=team_ids,
        all_teams=all_teams,
        tournament_id=args.tournament_id,
    )

    print(f"Partidas encontradas para a seleção: {len(matches)}")

    if matches.empty:
        print("\nNenhuma partida encontrada. Encerrando.")
        return

    # Uma partida específica tem prioridade sobre o limite.
    if args.match_id is not None:
        matches = matches[
            matches["match_id"] == args.match_id
        ].copy()

        if matches.empty:
            print(
                "\nA partida informada não pertence ao ano, campeonato "
                "ou seleção de clubes escolhida."
            )
            return

    else:
        # Identifica partidas que já possuem arquivos válidos.
        existing_mask = matches["match_id"].apply(
            lambda match_id: existing_valid_file(int(match_id))
        )

        existing_count = int(existing_mask.sum())

        # Mantém somente partidas ainda pendentes.
        matches = matches[~existing_mask].copy()

        print(
            f"Partidas já existentes ignoradas na seleção: "
            f"{existing_count}"
        )

        # Aplica o limite somente às partidas pendentes.
        if args.limit is not None:
            matches = matches.head(args.limit).copy()

        if matches.empty:
            print("\nNenhuma partida pendente para coleta. Encerrando.")
            return

    print(f"Partidas selecionadas para processamento: {len(matches)}")

    print("\nPeríodo selecionado:")
    print(f"  Primeira partida: {matches.iloc[0]['match_date']}")
    print(f"  Última partida:   {matches.iloc[-1]['match_date']}")

    print("\nA coleta será iniciada.")
    print("O intervalo entre requisições será de 2 segundos.")
    print("HTTP 403 ou 429 interrompe a execução.")
    print("=" * 60)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    results = {
        "collected": 0,
        "skipped": 0,
        "not_found": 0,
        "error": 0,
    }

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=HEADLESS
        )

        page = browser.new_page()
        page.set_default_navigation_timeout(NAVIGATION_TIMEOUT)

        try:
            for position, (_, row) in enumerate(matches.iterrows(), start=1):
                match_id = int(row["match_id"])

                print(
                    f"\n[{position}/{len(matches)}] "
                    f"{row['match_date'].date()} | ID {match_id}"
                )

                try:
                    result = process_match(page, match_id)

                except FatalCollectionError as error:
                    print(f"\nCOLETA INTERROMPIDA: {error}")
                    print(
                        "Nenhuma nova tentativa será realizada nesta execução."
                    )
                    break

                results[result] += 1

                # Intervalo entre partidas processadas.
                if position < len(matches):
                    time.sleep(SLEEP_BETWEEN_REQUESTS)

        finally:
            browser.close()

    print("\n" + "=" * 60)
    print("RESUMO DA COLETA")
    print("=" * 60)
    print(f"Coletadas:       {results['collected']}")
    print(f"Já existentes:   {results['skipped']}")
    print(f"Não encontradas: {results['not_found']}")
    print(f"Com erro:        {results['error']}")
    print("=" * 60)


if __name__ == "__main__":
    try:
        main()

    except KeyboardInterrupt:
        print("\nExecução interrompida pelo usuário.")
        sys.exit(1)

    except Exception as error:
        print(f"\nERRO: {error}")
        sys.exit(1)
