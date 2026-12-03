
import json

from playwright.sync_api import sync_playwright


MATCH_URL = (
    "https://www.sofascore.com/pt/football/match/"
    "atletico-mineiro-vasco-da-gama/zOsCO#id:15235669"
)


def inspect_response(response):
    """
    Observa respostas da página relacionadas à partida
    e identifica possíveis fontes dos dados de escalação.
    """

    url = response.url

    if "/api/" not in url:
        return

    if "15235669" not in url and "lineup" not in url.lower():
        return

    print("\n" + "=" * 80)
    print("RESPOSTA IDENTIFICADA")
    print("=" * 80)

    print("URL:", url)
    print("STATUS:", response.status)

    try:
        content_type = response.headers.get("content-type", "")
        print("CONTENT-TYPE:", content_type)

        if "json" in content_type.lower():

            data = response.json()

            if isinstance(data, dict):
                print("CHAVES:", list(data.keys()))

            print("CONTEÚDO:")
            print(
                json.dumps(
                    data,
                    ensure_ascii=False,
                    indent=2,
                )[:3000]
            )

    except Exception as exc:
        print("Não foi possível ler a resposta:", exc)


def main():

    with sync_playwright() as playwright:

        browser = playwright.chromium.launch(
            headless=False
        )

        try:
            page = browser.new_page(
                locale="pt-BR"
            )

            # Registra o observador antes de abrir a página.
            page.on("response", inspect_response)

            print("Abrindo página da partida...")

            page.goto(
                MATCH_URL,
                wait_until="domcontentloaded",
                timeout=60000,
            )

            print("\nPágina carregada.")
            print("No navegador, clique na aba de escalações da partida.")
            print("Depois que as escalações aparecerem, volte ao terminal.")

            input("\nPressione ENTER para encerrar a inspeção...")

            print("\nInspeção finalizada.")

        finally:
            browser.close()


if __name__ == "__main__":
    main()
