
from pathlib import Path

from playwright.sync_api import sync_playwright


# Caminhos e endereços usados no teste.
PROJECT_ROOT = Path(__file__).resolve().parents[2]

CHROME_PATH = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe"
)

PROFILE_PATH = PROJECT_ROOT / "data" / "browser_profile"

MATCH_URL = (
    "https://www.sofascore.com/pt/football/match/"
    "atletico-mineiro-vasco-da-gama/zOsCO#id:15235669"
)

API_URL = (
    "https://www.sofascore.com/api/v1/event/15235669/lineups"
)


def main():
    # Abre o Chrome com um perfil persistente exclusivo do projeto.
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_PATH),
            executable_path=CHROME_PATH,
            headless=False,
            locale="pt-BR",
        )

        try:
            page = context.new_page()

            print("\nAbrindo a página da partida...")
            page.goto(
                MATCH_URL,
                wait_until="domcontentloaded",
                timeout=60_000,
            )

            print("\nConfira a página aberta no Chrome.")
            print(
                "Se aparecer uma verificação humana, "
                "conclua-a manualmente no navegador."
            )

            input(
                "\nQuando a página estiver carregada e as escalações "
                "estiverem visíveis, pressione ENTER aqui..."
            )

            # Consulta o endpoint na mesma sessão do navegador.
            print("\nConsultando o endpoint de escalações...")

            response = page.goto(
                API_URL,
                wait_until="domcontentloaded",
                timeout=60_000,
            )

            if response is None:
                print("Nenhuma resposta HTTP foi recebida.")
            else:
                print(f"\nStatus HTTP: {response.status}")

                body = response.text()
                print("\nInício da resposta:")
                print(body[:1000])

                if response.status == 200:
                    print("\nTeste bem-sucedido: endpoint respondeu 200.")

        finally:
            context.close()


if __name__ == "__main__":
    main()

