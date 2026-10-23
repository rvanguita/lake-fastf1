# SDD — Lake FastF1

Documento de Design de Software · versão 1.0 · 23/10/2026

Base de análise: código no commit `1d7307b`. Este documento acompanha o [PRD](PRD.md), descreve a implementação observada e identifica propostas futuras. A inspeção não incluiu executar o pipeline, consultar serviços externos ou medir o lake instalado.

## 1. Contexto e responsabilidades

O sistema organiza resultados FastF1 em um lakehouse local, produz features e marts, registra um classificador no MLflow e oferece análises por dois dashboards. Quatro projetos Python independentes usam `uv`: raiz, API, Streamlit e Dash.

| Componente | Responsabilidade e fonte |
|---|---|
| Ingestão | [extract_data.py](../src/extract_data.py): consulta sessões e grava Parquet |
| Bronze / Silver | [spark_session.py](../src/spark_session.py), [silver_data.py](../src/silver_data.py) e [SQL](../src/queries/): materializam tabelas Delta |
| Orquestração | [data_pipeline.py](../dags/data_pipeline.py): DAG Airflow e dependências entre camadas |
| Treino | [train_driver_champion.py](../src/train_driver_champion.py): preparação, backtests, calibração e registro |
| Serving | [API](../app/api/main.py): carregamento de modelo, previsão e explicação |
| Paddock | [Streamlit](../app/streamlit/): marts, análises por piloto, previsão e catálogo |
| Race Control | [Dash](../app/dash/): análises próprias do Bronze, previsão e comparação de eras |
| Integrações | [sender_local.py](../src/sender_local.py) para MySQL; [sender.py](../src/sender.py) para S3 |

Não existe um backend único para todas as análises: os dashboards leem Delta diretamente, sem Spark, via `deltalake`/Arrow/pandas. A API é necessária para previsões e metadados do modelo.

## 2. Arquitetura e fluxos atuais

```mermaid
flowchart LR
    F[FastF1] --> R[Raw / Parquet]
    subgraph DAG[Airflow: data-pipeline]
        B[Consolidar Bronze]
        S[Transformar Silver]
        Y[Espelhar no MySQL]
        B --> S --> Y
    end
    R --> B
    B --> BD[(Bronze / results)]
    BD --> S
    S --> SD[(Silver / estatisticas, ABT e marts)]
    BD --> Y
    SD --> Y
    Y --> MY[(MySQL externo)]
    R -. envio manual .-> S3[(S3 externo)]
    SD --> T[Treino separado do DAG]
    T --> M[(MLflow externo)]
    M --> A[FastAPI]
    BD --> ST[Streamlit / Paddock]
    SD --> ST
    BD --> DA[Dash / Race Control]
    SD --> DA
    A --> ST
    A --> DA
```

O [Compose](../docker-compose.yml) inicia Airflow, API, Streamlit e Dash. MLflow, MySQL e S3 são dependências externas. O envio S3 não integra o DAG, e o treino é iniciado separadamente.

O DAG `data-pipeline` usa Airflow SDK com tarefas, grupos e `Asset`s. Executa às segundas-feiras, `00:00 UTC`, com `catchup=False` e `max_active_runs=1`. A sequência é `raw >> bronze >> silver >> sender_mysql`. A ausência de novos arquivos não interrompe as etapas seguintes: o short-circuit está comentado.

Dentro do Silver, `champions` e estatísticas podem avançar independentemente; as cinco janelas compartilham uma sessão Spark e Bronze em cache. A consolidação depende das janelas, a ABT depende da consolidação e de `champions`, e os marts têm seu próprio grupo. As tarefas fecham suas sessões Spark em `finally`.

## 3. Dados e persistência

### 3.1 Camadas e contratos

| Dataset | Grão / chave lógica | Construção e consumo |
|---|---|---|
| Raw `results/*.parquet` | Arquivo por `(ano, rodada, identificador de sessão)`; linhas por piloto | FastF1; nome `{year}_{round:02}_{identifier}.parquet`, com identificador `R` ou `S` |
| Bronze `results` | Resultado por `(Year, RoundNumber, Mode, DriverId)` | Concatenação do Raw; a escrita não impõe unicidade |
| Silver `champions` | Uma linha por `Year` concluído | Maior soma de pontos; desempate por vitórias, segundos e terceiros lugares |
| `driver_statistic_N` | `(dt_ref, DriverId)` | Janelas de 5, 10, 20, 40 e 50 rodadas, com métricas gerais/Race/Sprint |
| `driver_all_statistic` | `(dt_ref, DriverId)` | Inner join das cinco janelas; métricas recebem sufixos `_5` até `_50` |
| `tb_abt` | `(dt_ref, DriverId)` | Features consolidadas e rótulo `flChampion` via left join com `champions` |
| `mart_driver_round` | `(season, round_number, driver_id)` | Apenas Race; resultados e metadados de cada corrida |
| `mart_standings` | `(season, round_number, driver_id)` | Pontos Race + Sprint, acumulado e rank por rodada |

O [contrato analítico](analytics-data-contract.md) é a referência dos marts. `event_date`/`dt_ref` representam tempo de evento, não o momento da ingestão. Não há manifesto global de versões que vincule atualmente todas as tabelas de uma execução.

### 3.2 Ingestão e recomposição

O extrator usa o ano corrente por padrão e tenta rodadas de 1 a 29 para `R` e `S`. Acrescenta temporada, data, modo, rodada e metadados do evento; converte `Q1`, `Q2`, `Q3` e `Time` para segundos. Arquivos existentes são ignorados sem `reload_data`; resultados vazios não geram arquivo. Erros de sessão tratados como `ValueError` na obtenção da sessão retornam vazio; outras falhas podem encerrar a execução.

`reload_data=True` substitui a seleção de anos pelo intervalo de 1980 até o ano anterior ao corrente. Não é uma atualização automática de correções históricas nem uma garantia de cobertura. O fluxo normal não busca novamente arquivos já existentes.

Bronze lê todos os Parquets locais e sobrescreve `results`. Silver também usa overwrite com substituição de schema; não há merge/upsert. `spark_save_table` preserva o particionamento do DataFrame, salvo `output_partitions` explícito. Uma repetição com a mesma entrada recompõe o conteúdo, mas cria novas versões físicas Delta.

### 3.3 Features, marts e qualidade

As janelas são de **rodadas distintas**, ordenadas por ano e rodada, e podem atravessar temporadas. Race e Sprint da mesma rodada pertencem à mesma janela. Cada `dt_ref` inclui apenas sessões até aquela data; candidatos devem ter participação já registrada na temporada de referência. O limite inferior ativo da consulta é o primeiro ano disponível no Bronze, não o placeholder comentado `year_start`.

O rótulo `flChampion` vale 1 para o líder anual reconstruído e 0 nos demais joins. O ano corrente não tem linha em `champions` e, portanto, recebe 0 na ABT; essas linhas são removidas antes do treino. O rótulo não equivale a uma tabela oficial de campeões históricos.

O mart de classificação cruza pilotos da temporada com todas as rodadas, inclusive anteriores à estreia; ausência recebe zero ponto. Usa metadados mais recentes da temporada e preserva empates por `RANK`. Não deve servir sozinho como prova da data real de estreia. A ABT e os filtros do Dash têm informação temporal própria; o Paddock deriva um filtro adicional de estreia do mart, cuja grade completa limita essa verificação.

`mart_driver_round` deriva `result_status` de `ClassifiedPosition`: posição numérica é FINISHED; `R` é DNF; `D/E`, DSQ; `W`, DNS; `F`, DNQ; `N`, NC. O Dash também interpreta `Status` e identifica abandonos mesmo com posição classificada. Essa diferença deve ser preservada na documentação e reconciliada antes de exigir equivalência das métricas.

`validate_analytical_marts` verifica chaves nulas/duplicadas e pontos ou acumulado negativos **depois de escrever ambos os marts**. Uma falha bloqueia o avanço do DAG para MySQL, mas não desfaz tabelas já publicadas. O Paddock acrescenta verificações de domínio de status, DNS/partida e duplicidades em ABT/`champions`. Nem todos os domínios declarados no contrato são bloqueados no pipeline.

### 3.4 Integrações de armazenamento

O espelho MySQL procura diretórios `_delta_log`, converte cada tabela inteira para pandas e executa `to_sql(if_exists="replace")` em lotes de 1.000 linhas. Usa databases `bronze` e `silver`, que precisam existir e estar acessíveis, e nomes `{MYSQL_ID_TABLE}_{caminho_relativo_com_underscores}`. Não há publicação transacional conjunta de todas as tabelas; uma falha pode deixar o espelho parcialmente atualizado.

O envio S3 considera arquivos `.parquet` do diretório informado, sem busca recursiva. Remove cada arquivo local após upload bem-sucedido e o preserva em falhas tratadas. Não existe restauração automática S3 → Raw: antes de um overwrite completo, o histórico necessário deve estar localmente disponível. O arquivamento não pode ser tratado como cópia local permanente.

## 4. Treinamento e ciclo do modelo

1. **Preparação:** carregar `tb_abt`, filtrar `year(dt_ref) < ano corrente` em Spark e coletar em pandas. Ordenar por data/piloto; excluir de features `dt_ref`, `DriverId`, `flChampion`, `Year` e `id`. Rejeitar conjunto vazio ou sem ambas as classes.
2. **Estimador base:** `SimpleImputer` constante `-10000` e `RandomForestClassifier`, com 400 árvores, `min_samples_leaf=40`, `class_weight="balanced_subsample"` e semente definida.
3. **Backtest:** iniciar após oito temporadas de treino; para cada temporada de teste, ajustar o estimador base apenas em anos anteriores. Normalizar scores por data para acerto do campeão por snapshot; ROC-AUC, Brier, log loss e curva de calibração usam os scores brutos.
4. **Baseline:** selecionar o maior total recente disponível, procurando `total_points_r_20`, `total_points_20`, `total_points_r_10` e `total_points_10`, nessa ordem. Sem coluna compatível, o baseline retorna zero. O nome textual `recent_points_20_sessions` do model card não expressa todos esses fallbacks nem o fato de as janelas SQL serem por rodada.
5. **Modelo final:** treinar um estimador em anos anteriores ao último concluído e ajustar uma regressão logística calibradora nos scores desse último ano. Reajustar o estimador base em todo o histórico concluído e acoplá-lo à calibradora. Exige ao menos duas temporadas concluídas; não há backtest completo desse procedimento calibrado no fluxo atual.
6. **Registro:** registrar dataset, métricas do último fold elegível, model card e modelo com código importável no MLflow. `TemporalCalibratedClassifier` precisa manter seu caminho de módulo; serialização/carregamento skops utiliza tipos explicitamente confiados.

O status é `validated` quando há avaliações e a média de acerto do modelo base supera a do baseline; caso contrário, `experimental`. Isso não aprova automaticamente uma versão para produção. A API escolhe a maior versão numérica dentre `latest_versions` retornadas pelo registry, sem filtrar pelo status do model card.

O modelo carregado fica em cache por processo durante `MODEL_CACHE_TTL`, padrão 300 segundos. Após expiração, uma falha de recarga é registrada no log e resulta em indisponibilidade; não existe fallback explícito para servir o modelo expirado. Alterações no registry e caches dos clientes podem atrasar a visibilidade de uma nova versão.

## 5. API e contratos existentes

Implementação em [app/api/main.py](../app/api/main.py). A aplicação declara versão `2.0.0`; os caminhos versionados continuam usando `/v1`. Não há autenticação implementada nas rotas.

| Método / rota | Entrada | Resposta principal |
|---|---|---|
| `GET /health_check` | Nenhuma | `{"status":"OK"}`; verifica processo, não modelo/MLflow |
| `GET /model_info` | Nenhuma | `n_features`, `features`, `importances`, `classes` |
| `POST /predict` | `values` | `predictions` por ID e classe; sem normalização entre pilotos |
| `POST /v1/predict` | `values`, `include_intervals=true` | `predictions` por ID e `metadata` |
| `POST /v1/explain` | `values`, `top_n=10` entre 1 e 30 | `explanations` por ID, com `base_value` e `contributions` |
| `GET /v1/model-card` | Nenhuma | Status, corte de treino, estratégia, avaliações, calibração e limitações, quando presentes no artefato |

### 5.1 Previsões

`values` é uma lista de dicionários. Cada linha precisa de `id` e todas as features de `/model_info`. Recomenda-se enviar `prediction_group` explicitamente; sem ele, a API usa o prefixo de `id` anterior ao último `_`. Os dashboards enviam grupo por data e IDs no formato `data:piloto`.

Exemplo ilustrativo para **um modelo hipotético com features `f1` e `f2`**; não é um payload pronto para o modelo registrado:

```json
{
  "values": [
    {"id": "2024-06-09:a", "prediction_group": "2024-06-09", "f1": 1.0, "f2": 2.0},
    {"id": "2024-06-09:b", "prediction_group": "2024-06-09", "f1": 3.0, "f2": 4.0}
  ],
  "include_intervals": false
}
```

Resposta ilustrativa, sem associação com pilotos ou desempenho reais:

```json
{
  "predictions": {
    "2024-06-09:a": {"raw_score": 0.3, "probability": 0.6},
    "2024-06-09:b": {"raw_score": 0.2, "probability": 0.4}
  },
  "metadata": {
    "normalization": "within_prediction_group",
    "interval_method": "not_requested",
    "probability_sum_tolerance": 1e-9,
    "model_name": "f1-champion",
    "status": "experimental"
  }
}
```

`raw_score` é a saída positiva do modelo carregado, que pode já incluir calibração. `probability` divide o score pela soma do grupo; se todos forem zero, distribui uniformemente. A API não consulta o lake para garantir que todos os participantes estejam na requisição.

Com intervalos habilitados, normaliza cada membro do ensemble e retorna `lower`/`upper` nos quantis 0,10/0,90, com `interval_method="ensemble_p10_p90"`. Sem membros disponíveis, os dois limites igualam a probabilidade (`point_estimate`). Desabilitar intervalos omite os limites e evita o cálculo dos membros; os limites individuais não precisam somar 1.

### 5.2 Explicações, erros e limites

`/v1/explain` utiliza `shap.TreeExplainer` no estimador de árvores, após transformações da pipeline. Cada contribuição inclui `feature`, `value` e `contribution`. Não explica integralmente a regressão calibradora nem a normalização entre candidatos. `/model_info` expõe importâncias globais, que têm significado diferente de SHAP local.

| Situação | Comportamento observado |
|---|---|
| Modelo indisponível | HTTP 500, `Model not found`; causa detalhada nos logs |
| `values` vazio, com modelo carregado | HTTP 400, `No features provided` |
| Features ausentes ou estrutura Pydantic inválida | HTTP 422 |
| SHAP não instalado | HTTP 501 |
| Modelo sem estimador de árvores para explicação | HTTP 422 |
| ID ausente/duplicado ou tipos internos inválidos | Validação incompleta: pode haver erro não tratado ou sobrescrita de chave na resposta |

Não há limite explícito de tamanho do lote nem schemas tipados por feature. A etapa de qualidade propõe reforçar essas validações, sem declarar que já produzem erros controlados hoje.

## 6. Dashboards e caches

```mermaid
sequenceDiagram
    actor U as Usuario
    participant D as Dashboard
    participant L as Lake Delta
    participant A as API
    participant M as MLflow
    U->>D: Selecionar temporada ou snapshot
    D->>L: Ler colunas e filtros por versao
    L-->>D: Resultados e features disponiveis
    opt Pagina de previsao
        D->>A: Consultar features e prever candidatos
        opt Modelo ausente do cache ou expirado
            A->>M: Buscar artefato registrado
            M-->>A: Modelo
        end
        A-->>D: Probabilidades ou erro
    end
    D-->>U: Analise ou estado de indisponibilidade
```

O diagrama resume as dependências; a ordem das leituras varia por página. Só as páginas de previsão consultam a API. Os dois dashboards consultam versões Delta em janelas de 60 segundos e incluem versão, projeção e filtros nas chaves de cache; não há invalidação coordenada entre tabelas/processos.

| Aspecto | Paddock / Streamlit | Race Control / Dash |
|---|---|---|
| Organização | `views/`, `metrics`, `charts`, `lake`, `model_api`, `ui` e `fmt` | Dash Pages, `analytics`, `figures`, `repository`, `components` e `formatting` |
| Estado | `?ano=` e `?piloto=` vinculados aos widgets | `?ano=`, `?de=` e `?ate=`; callbacks alteram URL/seleções |
| Fonte descritiva | Marts Silver, Bronze e catálogo | Bronze normalizado por análises pandas independentes |
| Previsão | ABT; último snapshot com intervalos, histórico sem intervalos; explicação individual | ABT da data escolhida; sem intervalos; compara previsão com pontos |
| Cache HTTP | GET: 300 s; POST: 600 s, até 16 entradas | Metadados e previsões: janelas de 300 s por processo |
| Falha da API | Página de previsão informa motivo; outras páginas continuam acessíveis | Previsão informa motivo e preserva a classificação na data |

O Dash rejeita ABT duplicada/incompleta para participantes observados até o snapshot, respostas parciais, probabilidades inválidas e soma incompatível. O cliente Streamlit valida features, conjunto de IDs e domínio, mas não verifica explicitamente a soma por grupo; sua verificação semântica ocorre depois do cache HTTP. Falhas de transporte levantadas durante as chamadas não são cacheadas, mas um objeto HTTP 200 inválido semanticamente pode permanecer no cache Streamlit até expiração.

O Dash remove linhas inválidas/duplicadas na preparação e contabiliza essas ocorrências. Isso é tratamento no consumo, não uma correção persistida do Bronze. Cores e estilos de linha distinguem equipes/companheiros; testes cobrem contratos dos gráficos, sem constituir uma auditoria completa de acessibilidade.

## 7. Configuração e execução

São necessários Python 3.13+ e `uv` para desenvolvimento; Java 17 para os estágios Spark. As dependências exatas estão nos manifests/locks de cada projeto. A [.devcontainer](../.devcontainer/) configura o ambiente Spark. O [template de configuração](../.env.example) não contém credenciais válidas.

| Grupo | Variáveis e significado |
|---|---|
| Lake do pipeline | `PATH_RAW`, `PATH_BRONZE`, `PATH_SILVER`, `PATH_QUERIES` |
| MLflow/API | `MLFLOW_URI`, `MLFLOW_MODEL_REGISTERED`, `MLFLOW_EXPERIMENT_NAME`, `API_PORT`, `MODEL_CACHE_TTL`; lista adicional opcional `MODEL_SKOPS_TRUSTED_TYPES` |
| Streamlit | `LAKE_ROOT` e `API_URL`; `STREAMLIT_PORT` controla a porta publicada no Compose |
| Dash | `TABLE_PATH_BRONZE` aponta para `results`; `TABLE_PATH_SILVER`, apesar do nome, aponta para `tb_abt`; `API_URL`, `DASH_PORT` e bind local `DASH_HOST` |
| MySQL | `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_ID_TABLE` |
| S3/Airflow | `AWS_KEY`, `AWS_SECRET_KEY`, `REGION_NAME`; `AIRFLOW_PORT` e `AIRFLOW_UID` |

Para executar localmente, criar e preencher `.env` e exportar suas variáveis antes dos módulos que as leem no import. Os módulos do pipeline não carregam `.env` automaticamente; o repositório do Dash o carrega sem substituir variáveis exportadas.

```bash
cp .env.example .env
# Preencher .env antes de continuar; usar somente arquivo local confiável.
set -a
source .env
set +a
uv sync --locked
uv run python -m src.extract_data
uv run python -m src.spark_session
uv run python -m src.silver_data
uv run python -m src.train_driver_champion
```

Os comandos acima alteram o lake e registram modelo; são instruções de operação, não verificações executadas para produzir este documento. Para iniciar cada aplicação, em terminais separados com configuração exportada:

```bash
(cd app/api && uv run --locked python main.py)
(cd app/streamlit && uv run --locked streamlit run main.py)
uv run --locked --project app/dash python app/dash/main.py
```

Alternativamente, `docker compose up --build -d` inicia os quatro serviços. Portas padrão: Airflow 8080, API 5002, Streamlit 8501 e Dash 8050. A API está mapeada como `5002:5002` no Compose; mudar somente `API_PORT` exige também revisar esse mapeamento e os consumidores.

O Streamlit monta todo `data/` em leitura; o Dash monta Bronze/results e Silver/tb_abt em leitura. `API_URL` nos containers aponta para `http://api-driver-champion:5002`. `MLFLOW_URI=localhost` dentro da API aponta para o próprio container, não para o host.

As três imagens de aplicação usam `uv sync --frozen --no-dev`; a imagem Airflow usa pip/`requirements.txt`, que precisa acompanhar dependências dos DAGs. O Dash usa Gunicorn com dois workers, cada qual com seu cache. O Compose atual não configura autenticação ou TLS para a API nem provisiona as integrações externas.

## 8. Falhas, observabilidade e recuperação atuais

| Falha / condição | Efeito e recuperação |
|---|---|
| Raw incompleto ou sessão corrigida | Arquivos existentes não são atualizados no fluxo normal; selecionar/recarregar a fonte e recompor os dependentes |
| Validação Silver falha | DAG não avança ao espelho; tabelas já escritas continuam visíveis. Corrigir entrada/regra e recompor, sem presumir rollback automático |
| MySQL falha após algumas tabelas | Espelho pode ficar misto; corrigir conectividade/permissões e repetir o espelhamento das camadas |
| MLflow/modelo falha | API de modelo retorna 500 e registra causa; corrigir acesso, versão ou tipos confiados e repetir a consulta |
| Delta ausente/ilegível | Dashboard exibe indisponibilidade; conferir mounts/caminhos e materializar a camada |
| Raw removido por envio S3 | Restaurar o histórico necessário antes de executar novamente a consolidação completa |

Airflow fornece estado/logs por tarefa e linhagem declarada; Delta oferece histórico por tabela; MLflow guarda artefatos e métricas. Não há monitoramento integrado de atualização, política própria de alertas ou relatório durável de qualidade por execução.

`/health_check`, `/healthz` do Dash e `/_stcore/health` do Streamlit verificam o processo. Não atestam compatibilidade do modelo, presença dos dados ou sucesso da última ingestão. Caches e ausência de publicação conjunta podem apresentar versões de idades diferentes.

## 9. Compatibilidade e limites técnicos

- Manter `/predict` e `/v1/*` com seus contratos distintos. Mudanças incompatíveis devem introduzir nova versão; alterações de grão exigem novo mart, conforme o contrato analítico.
- Features são selecionadas por nome e ordenadas conforme o modelo. Alterar a ABT exige verificar compatibilidade com o modelo registrado e os dois clientes.
- Consultas de estatísticas usam interpolação Python `.format()`; chaves literais precisam ser escapadas como `{{` e `}}`.
- Treino e espelho MySQL usam `toPandas()`, impondo limite de memória no driver. Não há processamento incremental ou publicação atômica entre múltiplas tabelas.
- A soma de pontos históricos e os critérios de desempate implementados não substituem regras oficiais completas. Ausência de calendário reconciliado limita a detecção de sessões faltantes.
- Tipos skops confiados vêm do artefato e da lista revisada da aplicação; a procedência do registry é uma dependência de segurança. O repositório não demonstra controles operacionais desse serviço externo.

## 10. Rastreabilidade e testes

| Requisitos do PRD | Implementação | Evidência existente e limites |
|---|---|---|
| RF-001 | Extrator FastF1 | [test_extract_data](../tests/test_extract_data.py): seleção, arquivos existentes, nomes e transformação com fonte simulada |
| RF-002, RF-003 | Spark/helpers, SQL e Silver | [test_spark_helpers](../tests/test_spark_helpers.py) e [test_silver_sql](../tests/test_silver_sql.py): escrita simulada, leitura/formatação SQL e reuso de cache; não executam a semântica SQL em Spark |
| RF-004, RF-009 | Paddock, marts e verificações | [test_metrics](../app/streamlit/tests/test_metrics.py), [test_lake](../app/streamlit/tests/test_lake.py), [test_app](../app/streamlit/tests/test_app.py): fixtures Delta, qualidade e páginas com AppTest |
| RF-005 | Race Control | [test_analytics](../app/dash/tests/test_analytics.py), [test_pages](../app/dash/tests/test_pages.py): resultados, eras, rotas, callbacks e estados de erro |
| RF-006, RNF-001 | Preparação e artefato do modelo | [test_training](../tests/test_training.py): exclusão do ano corrente, normalização e reabertura skops; não cobre treino/backtest completo |
| RF-007, RF-008, RNF-005 | API legada/versionada | [test_api](../app/api/tests/test_api.py): contratos, normalização, intervalos, cache e carregamento; explicação SHAP é simulada no teste de rota |
| RF-010 | MySQL/S3 | [test_sender_local](../tests/test_sender_local.py): descoberta e engine; [test_sender_s3](../tests/test_sender_s3.py): upload/exclusão e preservação em erro; sem integração real |
| RNF-002, RNF-003 | Repositórios e clientes | [test_repository](../app/dash/tests/test_repository.py), [test_model_api](../app/streamlit/tests/test_model_api.py) e testes de lake/páginas: falhas, filtros, versões e contratos |
| RNF-004 | Projetos `uv` e CI | [workflow](../.github/workflows/tests.yml): quatro suítes pytest, Ruff lint e format check |
| RNF-006 | Configuração/volumes | [gitignore](../.gitignore), [Compose](../docker-compose.yml) e template `.env`; evidência estática, sem teste de controle de acesso |
| RF-011 a RF-013 | Evoluções propostas | Sem implementação/testes dedicados; cenários de aceite definidos na seção seguinte |

Comandos de validação do código, a executar em seus ambientes independentes:

```bash
uv run --locked pytest -q
(cd app/api && uv run --locked pytest -q)
(cd app/streamlit && uv run --locked pytest -q)
(cd app/dash && uv run --locked pytest -q)
uvx ruff@0.16.2 check .
uvx ruff@0.16.2 format --check .
uv run pytest --cov=src --cov-report=term-missing
```

Não há percentual mínimo de cobertura configurado. As suítes usam mocks ou armazenamento temporário, sem exigir serviços externos; alguns testes usam Delta e serialização MLflow reais localmente. Faltam testes end-to-end do DAG, execução das transformações SQL em Spark, publicação coerente e avaliação do pipeline calibrado final.

O [benchmark Delta](../scripts/benchmark_delta_reads.py) compara leituras completas/sazonais por linhas, `Arrow Table.nbytes` e tempo. O limite padrão `--max-byte-ratio=0.10` é configurável; bytes materializados não medem tráfego físico de disco/rede. Depende de dados locais e não integra os jobs pytest da CI.

## 11. Evolução técnica proposta

Esta seção é design futuro, vinculado ao roadmap do PRD. Não descreve recursos disponíveis nem altera contratos por si só.

### Etapa 1 — Contratos e publicação validada

**Direção:** gerar tabelas candidatas em caminhos por execução, validar todas antes da promoção e manter um manifesto com versões/caminhos coerentes. Para o lake local, propor troca atômica de um ponteiro de publicação no mesmo filesystem; consumidores devem resolver o conjunto publicado, em vez de buscar independentemente a versão mais recente de cada tabela. Isso exige adaptação dos leitores, treino e espelho; não é garantido apenas pela atomicidade de uma escrita Delta.

Ampliar regras para schema, chaves, domínios, cobertura de candidatos e coerência temporal. Reconciliar diferenças entre marts e análises do Dash por definição de métrica, sem apagar categorias de resultado. Adoção deve começar em validação paralela à saída atual; preservar a publicação anterior permite reversão. O contrato legado só será desativado após migração dos consumidores.

**Aceite:** testar chave nula/duplicada, status inválido, pontos negativos, feature ausente, candidato faltante, ID de previsão duplicado e falha entre escritas. Nenhuma dessas falhas deve promover um conjunto inválido. Incluir testes Spark/SQL com temporada pequena, Sprint, ausência e troca de equipe; comparar resultados com expectativas de negócio.

### Etapa 2 — Execuções observáveis e recuperação

**Dependência:** identificar o conjunto publicado na etapa 1. Persistir por execução entradas/saídas e versões, instante de evento e de processamento, volumes, duração, resultados de qualidade e causa de falha. Distinguir processo ativo de prontidão de dados e modelo, mantendo os healthchecks existentes compatíveis.

Documentar recuperação por estágio e publicar indicadores de atraso/falha. Limiares operacionais devem partir de medições e do calendário de eventos, sem confundir uma semana sem corrida com falha de ingestão. Nenhum serviço específico de monitoramento está sendo adicionado por esta documentação.

**Aceite:** induzir indisponibilidade da fonte, falha de transformação, falha parcial no MySQL e erro de carga do modelo; localizar cada ocorrência pelo identificador da execução, manter a publicação válida identificável e recuperar sem duplicar dados. Validar que readiness reporta dependências ausentes mesmo com processo ativo.

### Etapa 3 — Atualização incremental equivalente

**Dependências:** contratos bloqueantes, publicação controlada e registro de execuções. Propor um inventário de sessões com identificador, conteúdo/assinatura e versão de origem para detectar novas entradas, correções e remoções. Arquivo existente não deve ser a única evidência de ausência de mudança.

Recomputar todos os dependentes afetados: classificação acumulada até o fim da temporada; janelas móveis, inclusive de temporadas seguintes; `champions` e rótulos históricos da ABT quando resultados mudarem. A abrangência deve vir das dependências dos dados, não de uma atualização isolada da linha corrigida. Preservar o caminho de recomposição completa como referência e recuperação.

**Aceite:** comparar chaves, valores e schemas da execução incremental com a completa usando o mesmo snapshot de origem. Cobrir nova Race/Sprint, correção de pontos, remoção de sessão, mudança do líder anual, janela atravessando temporadas, rerun sem alterações e interrupção antes da promoção. Publicação deve continuar íntegra e divergências devem impedir promoção.

## 12. Referências e manutenção

- [PRD — objetivos, requisitos, indicadores e roadmap](PRD.md).
- [Contrato de dados analíticos](analytics-data-contract.md).
- [README](../README.md) e [guia de contribuição](../AGENTS.md).
- [Documentação do Paddock](../app/streamlit/README.md) e [Race Control](../app/dash/README.md).

Atualizar este SDD junto de mudanças em contratos, grãos, processamento, comportamento do modelo ou operação. Registrar evidência antes de marcar um requisito proposto como implementado. Os dois documentos não substituem resultados de testes ou medições do ambiente efetivamente utilizado.
