# Lake FastF1 · Paddock (Streamlit)

Dashboard em tema escuro que apresenta os dados produzidos pelo pipeline: os marts do Silver,
a ABT, o Bronze, o catálogo Delta e o modelo publicado na API.

| Página | Conteúdo |
|---|---|
| **Visão geral** (`/`) | KPIs da temporada, "Leitura rápida", disputa pelo título (atrás do líder, pontos ou posição por rodada), classificação com Δ de posição e forma, construtores |
| **Corridas** (`/corridas`) | Mapa de resultados (pilotos × rodadas), seletor sincronizado de Ano da corrida + GP, pódio e KPIs de cada GP, resultado com intervalos e situação, grid → chegada, abandonos por equipe e motivos registrados |
| **Pilotos** (`/pilotos`) | Perfil e KPIs, corrida a corrida (grid → chegada), confronto com o companheiro e com qualquer piloto, forma recente (últimas 5–50 rodadas) e carreira no lake |
| **Previsão** (`/previsao`) | Chances de título com faixa p10–p90 em qualquer data da temporada, pontos × chance, evolução, quem subiu e caiu e explicação SHAP por família ou por feature |
| **Modelo** (`/modelo`) | Model card: backtests contra o baseline, calibração, importância por família e janela, limitações |
| **Dados** (`/dados`) | Frescor, regras de qualidade do contrato, cobertura por temporada, catálogo Delta e linhagem |

A navegação fica no topo. O cabeçalho traz o seletor visível de **Temporada** (`?ano=`), a data do
último dado no lake e o glossário ("Como ler"); na página **Corridas**, o seletor de **Ano da
corrida** fica lado a lado com o **Grande Prêmio** e sincronizado com o cabeçalho. Só **Previsão**
e **Modelo** chamam a API; as demais páginas leem apenas o lake e continuam funcionando sem ela.

## Links

Os controles principais ficam na URL, então qualquer visão pode ser compartilhada:

| Parâmetro | Página | Exemplo |
|---|---|---|
| `ano` | todas (mantido ao trocar de página) | `/?ano=2021` |
| `gp` | Corridas | `/corridas?ano=2024&gp=R06+·+Miami` |
| `piloto`, `vs` | Pilotos | `/pilotos?piloto=Lewis+Hamilton&vs=George+Russell` |
| `ref` | Previsão | `/previsao?ano=2024&ref=R13+·+Hungarian` |

Os parâmetros usam o rótulo exibido: o nome do piloto, ou a rodada com o nome do GP como vem
da fonte. Datas de sprint ganham " · sprint". Quando o valor é o padrão da página, o Streamlit
o omite da URL.

## Executar

```bash
cd app/streamlit
uv sync --locked
uv run streamlit run main.py        # http://localhost:8501
```

| Variável | Padrão local | Uso |
|---|---|---|
| `LAKE_ROOT` | `<repo>/data` | Raiz com `raw/`, `bronze/` e `silver/` |
| `LAKE_READ_MODE` | `legacy` | `published` lê todas as tabelas nas versões fixadas pelo release em `current.json` (via `lake_contracts`) |
| `API_URL` | `http://localhost:5002` | API de previsão (Previsão e Modelo) |

No Compose (`docker compose up --build -d streamlit`), `data/` é montada somente leitura em
`/data` e a API é `http://api-driver-champion:5002`. `/_stcore/health` responde ao
healthcheck. A imagem instala exatamente o `uv.lock`.

A porta publicada no host vem de `STREAMLIT_PORT` no `.env` (padrão `8501`). Por exemplo,
com `STREAMLIT_PORT=8502`, abra `http://localhost:8502`. Para recuperar um container antigo
que iniciou sem publicar a porta, execute `docker compose up -d --force-recreate streamlit`
na raiz do repositório.

## Estrutura

```
main.py            page config, navegação no topo, cabeçalho (temporada, frescor, glossário)
views/             visao_geral · corridas · pilotos · previsao · modelo · dados
paddock/           biblioteca do app (sem páginas)
  settings.py      LAKE_ROOT, LAKE_READ_MODE, API_URL e TTLs
  lake.py          leitura Delta legacy ou do release publicado; cache por versão (TTL 60 s)
  data.py          loaders por caso de uso: únicos donos das colunas e filtros lidos
  api.py           cliente da API; valida o contrato e só guarda em cache respostas válidas
  season.py        pandas puro: classificação, disputa, GPs, mapa, abandonos
  drivers.py       pandas puro: perfil, confronto, forma recente, carreira
  forecast.py      pandas puro: candidatos, datas, pontos × chance, variações, textos
  features.py      nomes de feature → família, janela e rótulo legível
  quality.py       regras do contrato analítico, cobertura e frescor
  theme.py         tokens de cor (espelham .streamlit/config.toml) e CSS mínimo
  charts.py        template Plotly "paddock" e figuras
  components.py    KPIs, callouts, seções e glossário
  fmt.py           formatação pt-BR
.streamlit/        tema e configuração do servidor
```

`lake.py` e `api.py` concentram o `st.cache_data`; `data.py` define o que cada página lê.
`season`, `drivers`, `forecast`, `features` e `quality` não importam Streamlit.

## Definições

- **Pontos** somam corrida e sprint (`mart_standings`). Vitórias, pódios, poles e abandonos
  vêm da corrida principal (`mart_driver_round`). A classificação é reconstruída dos
  resultados no lake e não substitui o resultado oficial.
- **Cobertura parcial**: temporada com menos de 75% da mediana de corridas no Bronze. Aparece
  em destaque na Visão geral, na carreira e em Dados.
- **Intervalo** (Corridas): tempo total do vencedor, diferença para ele ou voltas de atraso.
  Para retardatários, o `Time` da fonte não é a diferença para o vencedor; vale a contagem de
  voltas. Desde 2023 a fonte registra os abandonos só como "Retired", sem o motivo.
- **Forma recente**: métricas das últimas N rodadas (corrida + sprint) na data mais recente da
  ABT, as mesmas que alimentam o modelo. `driver_statistic_life` não é usada: é uma janela
  legada, fora do DAG.
- **Previsão**: candidatos são os pilotos que já estrearam até cada data da ABT. As chances de
  uma data somam 100%. "Pilotos na disputa" = 1/Σp². O selo indica se a temporada ficou fora
  do treino (previsão genuína) ou dentro dele (simulação), conforme `trained_through` do model
  card.
- **Explicação**: contribuições SHAP do estimador de árvores para o piloto e a data
  escolhidos, antes da calibração e da normalização entre pilotos. Por isso não somam a chance.
- **Cores**: cor da equipe clareada até 3:1 de contraste. O companheiro difere por traço e
  símbolo. Sem cor na fonte (anos antigos), cada piloto recebe um slot fixo da paleta.

## Testes

```bash
uv run --locked pytest -q
```

Um mini-lake Delta coerente é escrito em `tmp_path` e apontado por `LAKE_ROOT`. Há também uma
versão publicada (manifesto, `published.json`, `current.json`) para o modo `published`. Os
testes cobrem os módulos puros, `lake` (TTL, release fixado, erros de contrato), `api`
(respostas fora do contrato não entram em cache), os gráficos e cada página via
`streamlit.testing.v1.AppTest`, com a API simulada online e fora do ar.
