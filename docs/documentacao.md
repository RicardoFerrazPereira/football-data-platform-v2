# Vasco em Dados — Documentação Técnica e Operacional

## 1. Objetivo

Documentar a arquitetura de dados, a organização das camadas, as regras de transformação, as views analíticas e os procedimentos necessários para executar e validar o projeto.

Esta documentação deve permitir que o projeto seja executado novamente sem depender do histórico das conversas.

## 2. Arquitetura geral

Fluxo conceitual:

**Fonte de dados → Coleta → JSON bruto → Transformação Python → Parquet → DuckDB → Views SQL → Power BI e análises.**

A arquitetura deve separar a coleta e o armazenamento dos dados das regras específicas de análise de cada clube.

## 3. Camada de dados gerais

A camada de origem deve armazenar informações que possam ser utilizadas em análises de diferentes clubes.

Conjuntos de dados existentes:

| Conjunto | Conteúdo |
|---|---|
| matches | Partidas, datas, competições, temporadas, clubes e placares |
| teams | Cadastro de clubes |
| players | Cadastro de jogadores |
| lineups | Escalações, titulares, reservas, posições e formações |
| statistics | Estatísticas coletivas das partidas |
| player_statistics | Estatísticas individuais dos jogadores por partida |

Esses conjuntos são disponibilizados no DuckDB por meio de views sobre arquivos Parquet.

## 4. Camada analítica do Vasco

O Vasco é identificado pelo ID `1974` no Sofascore.

As views específicas do clube utilizam esse identificador para selecionar suas partidas e estatísticas.

Essa separação permite manter uma base geral de dados e desenvolver análises específicas sem restringir a coleta exclusivamente ao Vasco.

Futuramente, a mesma estrutura poderá ser utilizada para análises de outros clubes.

## 5. Views analíticas criadas

Todas as cinco views abaixo foram criadas individualmente no DuckDB, no schema `main`.

### 5.1 vw_vasco_matches

**Responsabilidade:** consolidar as partidas do Vasco.

Informações principais:
- Identificação da partida.
- Data, competição e temporada.
- Mando de campo.
- Adversário.
- Placar do Vasco e do adversário.
- Resultados no tempo normal, decisão por pênaltis e resultado final.

Granularidade: uma linha por partida.

### 5.2 vw_vasco_player_match_statistics

**Responsabilidade:** consolidar as estatísticas individuais dos jogadores do Vasco por partida.

Características:
- Transforma estatísticas originalmente organizadas em linhas em colunas.
- Identifica o jogador e sua posição.
- Relaciona as estatísticas às partidas do Vasco.
- Preserva valores ausentes como NULL.

Granularidade: uma linha por jogador por partida.

Observação: jogadores que aparecem na escalação, mas não possuem estatísticas individuais, não entram nesta view.

### 5.3 vw_vasco_player_season_metrics

**Responsabilidade:** consolidar indicadores individuais por temporada e competição.

Características:
- Agrega estatísticas dos jogadores.
- Calcula métricas por partida e por 90 minutos.
- Calcula indicadores de eficiência e aproveitamento.
- Considera a posição predominante do jogador.
- Utiliza ponderação por minutos para a avaliação média.
- Preserva a ausência de informações, sem converter indiscriminadamente NULL em zero.

Granularidade: uma linha por jogador, temporada e competição.

### 5.4 vw_vasco_team_period_statistics

**Responsabilidade:** consolidar estatísticas coletivas por período da partida.

Características:
- Identifica Vasco e adversário.
- Organiza estatísticas em colunas.
- Mantém os períodos `1ST` e `2ND`.
- Não inclui o período `ALL`, evitando misturar os dados gerais com os dados dos tempos.

Granularidade: uma linha por partida e período.

### 5.5 vw_vasco_team_statistics

**Responsabilidade:** consolidar as estatísticas coletivas gerais das partidas do Vasco.

Características:
- Utiliza exclusivamente o período `ALL`.
- Separa as estatísticas do Vasco e do adversário.
- Organiza os indicadores em colunas.
- Preserva as partidas mesmo quando não há estatísticas gerais disponíveis, por meio de LEFT JOIN.

Granularidade: uma linha por partida.

## 6. Regras e decisões metodológicas

- O ID do Vasco no Sofascore é `1974`.
- A camada geral não deve ser confundida com a camada analítica específica do Vasco.
- As estatísticas coletivas possuem períodos `ALL`, `1ST` e `2ND`.
- Nunca somar `ALL` com `1ST` e `2ND`, pois isso provoca dupla contagem.
- Ausência de informação deve ser preservada como NULL quando não houver justificativa para assumir zero.
- Métricas individuais devem respeitar a granularidade de jogador e partida.
- As views devem possuir responsabilidades claras e granularidades documentadas.

## 7. Procedimento de criação das views

As views foram criadas individualmente pelo DBeaver:

1. Abrir o arquivo SQL correspondente.
2. Confirmar a conexão com o banco `football.duckdb`.
3. Selecionar o conteúdo completo com `Ctrl + A`.
4. Executar com `Ctrl + Enter`.
5. Confirmar a mensagem de sucesso.

Os arquivos SQL ficam na pasta `sql/`.

**Importante:** o script `build_analytics_layer.py` ainda não foi executado. A criação individual das views foi adotada para permitir revisão e validação controladas antes de automatizar a execução.

## 8. Primeira rodada de validação

Foi realizada a validação de granularidade das cinco views.

| View | Linhas | Duplicidades |
|---|---:|---:|
| vw_vasco_matches | 1.380 | 0 |
| vw_vasco_player_match_statistics | 1.559 | 0 |
| vw_vasco_player_season_metrics | 167 | 0 |
| vw_vasco_team_period_statistics | 136 | 0 |
| vw_vasco_team_statistics | 1.380 | 0 |

Resultado: todas as cinco views passaram na validação de granularidade.

Essa etapa confirma a ausência de duplicações nas respectivas chaves de negócio, mas não substitui a validação dos valores e cálculos das métricas.

## 9. Próximas etapas

1. Validar o conteúdo de cada view.
2. Conferir resultados, mandos e adversários.
3. Validar a cobertura e os cálculos das estatísticas individuais.
4. Validar as estatísticas coletivas e seus períodos.
5. Documentar os critérios de tratamento de dados ausentes.
6. Revisar o script de construção da camada analítica.
7. Avaliar a automação da criação e atualização das views.
8. Documentar o procedimento completo de execução do pipeline.

## 10. Controle da documentação

A documentação deve ser atualizada sempre que uma etapa for concluída ou uma decisão arquitetural for tomada.

Não registrar como concluído aquilo que ainda não foi executado ou validado.

Manter separados:
- Decisões confirmadas.
- Procedimentos executados.
- Validações aprovadas.
- Pendências e melhorias futuras.