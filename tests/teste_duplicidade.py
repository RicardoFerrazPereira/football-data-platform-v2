import sys

sys.path.insert(0, "scripts/extract")

import collect_matches

# Partidas fictícias já existentes
existing = {
    100: {
        "match_id": 100,
        "tournament_id": 325,
        "season_id": 72034,
        "status": "scheduled",
        "home_score": None,
        "home_team_name": "Vasco"
    },
    200: {
        "match_id": 200,
        "tournament_id": 325,
        "season_id": 72034,
        "status": "finished"
    }
}

# Dados recebidos em uma nova coleta
collected = {
    100: {
        "match_id": 100,
        "tournament_id": 325,
        "season_id": 72034,
        "status": "finished",
        "home_score": 2,
        "home_team_name": None
    },
    300: {
        "match_id": 300,
        "tournament_id": 325,
        "season_id": 72034,
        "status": "finished"
    }
}

merged = collect_matches.merge_matches(existing, collected)

# 1. Partida antiga não retornada deve permanecer
assert 200 in merged

# 2. Partida nova deve ser adicionada
assert 300 in merged

# 3. Status da partida existente deve ser atualizado
assert merged[100]["status"] == "finished"

# 4. Valor conhecido não deve ser substituído por None
assert merged[100]["home_team_name"] == "Vasco"

# 5. Campo anteriormente None deve aceitar valor novo
assert merged[100]["home_score"] == 2

# 6. Total esperado: duas antigas + uma nova
assert len(merged) == 3

print("TESTE APROVADO")
print("Partidas preservadas: ", 200 in merged)
print("Partida nova adicionada: ", 300 in merged)
print("Status atualizado: ", merged[100]["status"])
print("Nome preservado: ", merged[100]["home_team_name"])
print("Placar atualizado: ", merged[100]["home_score"])
print("Total consolidado: ", len(merged))

# 7. Testar conflito de identidade
# A partida 100 já pertence ao torneio 325 e temporada 72034.
# Simularemos a chegada do mesmo ID associado a outra competição.

collected_conflict = {
    100: {
        "match_id": 100,
        "tournament_id": 390,
        "season_id": 72603,
        "status": "finished"
    }
}

try:
    collect_matches.merge_matches(existing, collected_conflict)

    print("ERRO: conflito de identidade não identificado")

except ValueError as e:

    mensagem = str(e)

    assert "Conflito de identidade" in mensagem

    print("PROTEÇÃO APROVADA:", mensagem)

import tempfile
from pathlib import Path

# 8. Testar criação de backup em ambiente temporário

save_original = collect_matches.SAVE_PATH
history_original = collect_matches.MATCHES_HISTORY_PATH

try:
    with tempfile.TemporaryDirectory() as temp_dir:

        temp_root = Path(temp_dir)

        pasta_dados = temp_root / "data"
        pasta_historico = temp_root / "history"

        pasta_dados.mkdir()

        arquivo_original = pasta_dados / "matches.json"

        conteudo_original = b'[{"match_id": 123}]'

        arquivo_original.write_bytes(conteudo_original)

        collect_matches.SAVE_PATH = pasta_dados
        collect_matches.MATCHES_HISTORY_PATH = pasta_historico

        run_id = "teste_backup_001"

        collect_matches.backup_existing_matches(run_id)

        arquivo_backup = (
            pasta_historico
            / f"matches_{run_id}.json"
        )

        assert arquivo_backup.exists()
        assert arquivo_backup.read_bytes() == conteudo_original
        assert arquivo_original.exists()
        assert arquivo_original.read_bytes() == conteudo_original

        print("BACKUP APROVADO")
        print("Cópia criada:", arquivo_backup.exists())
        print("Conteúdo preservado:", arquivo_backup.read_bytes() == conteudo_original)
        print("Original preservado:", arquivo_original.exists())

finally:
    collect_matches.SAVE_PATH = save_original
    collect_matches.MATCHES_HISTORY_PATH = history_original

# 9. Testar falha na criação do backup

save_original = collect_matches.SAVE_PATH
history_original = collect_matches.MATCHES_HISTORY_PATH

try:
    with tempfile.TemporaryDirectory() as temp_dir:

        temp_root = Path(temp_dir)

        pasta_dados = temp_root / "data"
        pasta_dados.mkdir()

        arquivo_original = pasta_dados / "matches.json"
        conteudo_original = b'[{"match_id": 456}]'
        arquivo_original.write_bytes(conteudo_original)

        # Cria um arquivo onde deveria existir uma pasta de histórico.
        # Isso fará a criação do diretório de backup falhar.
        caminho_invalido = temp_root / "history"
        caminho_invalido.write_text("bloqueio", encoding="utf-8")

        collect_matches.SAVE_PATH = pasta_dados
        collect_matches.MATCHES_HISTORY_PATH = caminho_invalido

        try:
            collect_matches.backup_existing_matches("teste_falha_001")

            print("ERRO: backup deveria ter falhado")

        except OSError as e:

            assert arquivo_original.exists()
            assert arquivo_original.read_bytes() == conteudo_original

            print("PROTEÇÃO APROVADA")
            print("Falha identificada:", type(e).__name__)
            print("Arquivo original preservado:", arquivo_original.exists())

finally:
    collect_matches.SAVE_PATH = save_original
    collect_matches.MATCHES_HISTORY_PATH = history_original

# 10. Testar gravação JSON atômica

import json

with tempfile.TemporaryDirectory() as temp_dir:

    pasta_teste = Path(temp_dir)
    arquivo_teste = pasta_teste / "matches.json"

    dados = [
        {
            "match_id": 123,
            "tournament_id": 325,
            "season_id": 72034
        },
        {
            "match_id": 456,
            "tournament_id": 390,
            "season_id": 72603
        }
    ]

    collect_matches.save_json(dados, arquivo_teste)

    # Verifica se o arquivo definitivo foi criado.
    assert arquivo_teste.exists()

    # Verifica se o conteúdo foi gravado corretamente.
    dados_gravados = json.loads(
        arquivo_teste.read_text(encoding="utf-8")
    )

    assert dados_gravados == dados

    # Verifica se o arquivo temporário foi removido.
    arquivo_temporario = pasta_teste / "matches.json.tmp"

    assert not arquivo_temporario.exists()

    print("GRAVAÇÃO ATÔMICA APROVADA")
    print("Arquivo definitivo criado:", arquivo_teste.exists())
    print("Conteúdo validado:", dados_gravados == dados)
    print("Arquivo temporário removido:", not arquivo_temporario.exists())

    # 11. Testar falha durante a gravação atômica

from unittest.mock import patch

with tempfile.TemporaryDirectory() as temp_dir:

    pasta_teste = Path(temp_dir)
    arquivo_teste = pasta_teste / "matches.json"

    conteudo_original = '[{"match_id": 123}]'

    arquivo_teste.write_text(
        conteudo_original,
        encoding="utf-8"
    )

    novos_dados = [
        {"match_id": 456}
    ]

    try:
        with patch.object(
            Path,
            "replace",
            side_effect=OSError("Falha simulada na substituição")
        ):
            collect_matches.save_json(
                novos_dados,
                arquivo_teste
            )

        print("ERRO: a falha deveria ter sido identificada")

    except OSError as e:

        conteudo_atual = arquivo_teste.read_text(
            encoding="utf-8"
        )

        arquivo_temporario = pasta_teste / "matches.json.tmp"

        assert conteudo_atual == conteudo_original
        assert not arquivo_temporario.exists()

        print("PROTEÇÃO DA GRAVAÇÃO APROVADA")
        print("Falha identificada:", str(e))
        print("Arquivo original preservado:", conteudo_atual == conteudo_original)
        print("Arquivo temporário removido:", not arquivo_temporario.exists())

        # 12. Testar interrupção diante de conflito entre temporadas

from unittest.mock import MagicMock, patch

temporadas_teste = [
    {
        "tournament_id": 325,
        "season_id": 72034,
        "tournament_name": "Brasileiro Série A",
        "season_name": "2025",
    },
    {
        "tournament_id": 390,
        "season_id": 72603,
        "tournament_name": "Outra competição",
        "season_name": "2025",
    },
]

partida_temporada_1 = {
    "match_id": 100,
    "tournament_id": 325,
    "season_id": 72034,
}

partida_temporada_2 = {
    "match_id": 100,
    "tournament_id": 390,
    "season_id": 72603,
}

playwright_mock = MagicMock()
browser_mock = MagicMock()
context_mock = MagicMock()

playwright_mock.chromium.launch.return_value = browser_mock
browser_mock.new_context.return_value = context_mock

with patch.object(
    collect_matches,
    "sync_playwright",
) as mock_playwright, patch.object(
    collect_matches,
    "collect_season",
    side_effect=[
        {100: partida_temporada_1},
        {100: partida_temporada_2},
    ],
) as mock_collect_season, patch.object(
    collect_matches.time,
    "sleep",
):

    mock_playwright.return_value.__enter__.return_value = playwright_mock

    try:
        collect_matches.collect_all_seasons(
            seasons=temporadas_teste,
            existing_matches={},
            full=False,
            run_id="teste_conflito_001",
        )

        print("ERRO: o conflito deveria interromper a execução")

    except ValueError as error:

        assert "match_id 100" in str(error)
        assert "duas temporadas diferentes" in str(error)

        assert mock_collect_season.call_count == 2

        print("PROTEÇÃO CONTRA CONFLITO APROVADA")
        print("Conflito identificado:", str(error))
        print("Temporadas processadas:", mock_collect_season.call_count)
        print("Execução interrompida corretamente: True")

    # 13. Testar proteção quando todas as temporadas falham

from types import SimpleNamespace
from unittest.mock import patch

temporadas_teste = [
    {
        "tournament_id": 325,
        "season_id": 72034,
        "tournament_name": "Brasileiro Série A",
        "season_name": "2025",
    },
]

args_teste = SimpleNamespace(
    tournament_id=None,
    season_id=None,
    full=False,
)

with patch.object(
    collect_matches,
    "parse_arguments",
    return_value=args_teste,
), patch.object(
    collect_matches,
    "load_seasons",
    return_value=temporadas_teste,
), patch.object(
    collect_matches,
    "load_existing_matches",
    return_value={100: {"match_id": 100}},
), patch.object(
    collect_matches,
    "collect_all_seasons",
    return_value=(
        {},
        set(),
        {(325, 72034)},
    ),
), patch.object(
    collect_matches,
    "merge_matches",
) as mock_merge, patch.object(
    collect_matches,
    "backup_existing_matches",
) as mock_backup, patch.object(
    collect_matches,
    "save_json",
) as mock_save:

    try:
        collect_matches.main()

        print("ERRO: a execução deveria ter sido interrompida")

    except RuntimeError as error:

        assert "Nenhuma temporada foi coletada com sucesso" in str(error)

        mock_merge.assert_not_called()
        mock_backup.assert_not_called()
        mock_save.assert_not_called()

        print("PROTEÇÃO CONTRA FALHA TOTAL APROVADA")
        print("Erro identificado:", str(error))
        print("Consolidação executada: False")
        print("Backup executado: False")
        print("Gravação do consolidado executada: False")

    # 14. Testar consolidação com sucesso parcial

from types import SimpleNamespace
from unittest.mock import patch

temporadas_teste = [
    {
        "tournament_id": 325,
        "season_id": 72034,
        "tournament_name": "Brasileiro Série A",
        "season_name": "2025",
    },
    {
        "tournament_id": 390,
        "season_id": 72603,
        "tournament_name": "Outra competição",
        "season_name": "2025",
    },
]

partidas_existentes = {
    100: {
        "match_id": 100,
        "tournament_id": 325,
        "season_id": 72034,
        "status": "scheduled",
        "home_team_name": "Vasco",
    },
    200: {
        "match_id": 200,
        "tournament_id": 390,
        "season_id": 72603,
        "status": "finished",
        "home_team_name": "Vasco",
    },
}

partidas_coletadas = {
    100: {
        "match_id": 100,
        "tournament_id": 325,
        "season_id": 72034,
        "status": "finished",
        "home_team_name": None,
    },
    300: {
        "match_id": 300,
        "tournament_id": 325,
        "season_id": 72034,
        "status": "finished",
        "home_team_name": "Vasco",
    },
}

args_teste = SimpleNamespace(
    tournament_id=None,
    season_id=None,
    full=False,
)

dados_salvos = {}

def capturar_gravacao(data, file_path):
    dados_salvos["data"] = data
    dados_salvos["file_path"] = file_path


with patch.object(
    collect_matches,
    "parse_arguments",
    return_value=args_teste,
), patch.object(
    collect_matches,
    "load_seasons",
    return_value=temporadas_teste,
), patch.object(
    collect_matches,
    "load_existing_matches",
    return_value=partidas_existentes,
), patch.object(
    collect_matches,
    "collect_all_seasons",
    return_value=(
        partidas_coletadas,
        {(325, 72034)},
        {(390, 72603)},
    ),
), patch.object(
    collect_matches,
    "backup_existing_matches",
) as mock_backup, patch.object(
    collect_matches,
    "save_json",
    side_effect=capturar_gravacao,
) as mock_save:

    collect_matches.main()

    resultado = {
        partida["match_id"]: partida
        for partida in dados_salvos["data"]
    }

    assert 100 in resultado
    assert 200 in resultado
    assert 300 in resultado

    assert resultado[100]["status"] == "finished"
    assert resultado[100]["home_team_name"] == "Vasco"

    assert resultado[200] == partidas_existentes[200]

    assert resultado[300]["status"] == "finished"

    assert len(resultado) == 3

    mock_backup.assert_called_once()
    mock_save.assert_called_once()

    print("CONSOLIDAÇÃO COM SUCESSO PARCIAL APROVADA")
    print("Partida existente atualizada: True")
    print("Nome anterior preservado: True")
    print("Partida da temporada com falha preservada: True")
    print("Partida nova adicionada: True")
    print("Backup executado: True")
    print("Gravação executada: True")
    print("Total consolidado:", len(resultado))