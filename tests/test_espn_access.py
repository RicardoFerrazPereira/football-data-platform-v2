
import json

from playwright.sync_api import sync_playwright


# Partida de referência: Fluminense x Cruzeiro, 27/11/2026.
LEAGUE = "bra.1"
MATCH_DATE = "20261127"

BASE_URL = "https://site.api.espn.com/apis/site/v2/sports/soccer"


def read_json_response(page, url):
    """Abre uma URL no Chromium e interpreta a resposta como JSON."""
    response = page.goto(
        url,
        wait_until="domcontentloaded",
        timeout=30_000,
    )

    if response is None:
        raise RuntimeError("O navegador não recebeu uma resposta HTTP.")

    status = response.status
    print(f"HTTP: {status}")
    print(f"URL: {url}")

    if status != 200:
        return None

    body = page.locator("body").inner_text()
    return json.loads(body)


def get_team_names(event):
    """Extrai os nomes dos clubes de um evento da ESPN."""
    names = []

    competitions = event.get("competitions", [])

    if competitions:
        competitors = competitions[0].get("competitors", [])

        for competitor in competitors:
            team = competitor.get("team", {})
            name = team.get("displayName")

            if name:
                names.append(name)

    return names


def main():
    scoreboard_url = (
        f"{BASE_URL}/{LEAGUE}/scoreboard"
        f"?dates={MATCH_DATE}"
    )

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(locale="pt-BR")

        try:
            print("\n=== TESTE 1: AGENDA DA ESPN ===")

            scoreboard = read_json_response(page, scoreboard_url)

            if scoreboard is None:
                print("Não foi possível consultar a agenda.")
                return

            events = scoreboard.get("events", [])
            print(f"Eventos encontrados: {len(events)}")

            # Localiza Fluminense x Cruzeiro pelo nome dos clubes.
            selected_event = None

            for event in events:
                teams = " ".join(get_team_names(event)).casefold()

                if "fluminense" in teams and "cruzeiro" in teams:
                    selected_event = event
                    break

            if selected_event is None:
                print("\nPartida não encontrada nessa agenda.")
                print("Eventos disponíveis:")

                for event in events:
                    print(
                        f"- ID {event.get('id')}: "
                        f"{event.get('name')}"
                    )

                return

            event_id = selected_event["id"]

            print("\nPartida encontrada:")
            print(f"Nome: {selected_event.get('name')}")
            print(f"ESPN Event ID: {event_id}")

            print("\n=== TESTE 2: DETALHES E ESCALAÇÕES ===")

            summary_url = (
                f"{BASE_URL}/{LEAGUE}/summary"
                f"?event={event_id}"
            )

            summary = read_json_response(page, summary_url)

            if summary is None:
                print("Não foi possível consultar os detalhes.")
                return

            print("\nChaves principais da resposta:")
            print(list(summary.keys()))

            # Verifica as estruturas que podem conter escalações.
            for key in ("rosters", "boxscore", "leaders"):
                value = summary.get(key)

                print(f"\nEstrutura '{key}':")

                if value is None:
                    print("Não encontrada.")
                elif isinstance(value, dict):
                    print("Chaves:", list(value.keys()))
                elif isinstance(value, list):
                    print("Lista com", len(value), "elementos.")
                    if value:
                        print("Chaves do primeiro elemento:",
                              list(value[0].keys())
                              if isinstance(value[0], dict)
                              else type(value[0]).__name__)
                else:
                    print("Tipo:", type(value).__name__)

            print("\nTeste concluído.")

        finally:
            browser.close()


if __name__ == "__main__":
    main()
