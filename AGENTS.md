# Repository Guidelines

Guidance for AI coding agents and contributors working in this repository.

## Overview

A long-term data engineering and ML project for Formula 1 data. It pulls race and session results with FastF1, runs them through a Raw → Bronze → Silver medallion pipeline (Parquet → Delta Lake, transformed with PySpark/SQL), trains a championship-prediction model tracked in MLflow, and serves predictions through a FastAPI service consumed by a Streamlit dashboard ("Paddock"). Orchestration is Apache Airflow.

## Project Structure & Module Organization

- `src/`: FastF1 ingestion (`extract_data.py`), Spark/Delta processing (`spark_session.py`, `silver_data.py`), lake data contracts and release publication (`contracts.py`, `publication.py`), model training (`train_driver_champion.py`), storage integrations (`sender_local.py`, `sender.py`), Silver SQL (`src/queries/`), Airflow DAG (`src/dags/data_pipeline.py`), and shared contracts package (`src/lake_contracts/`).
  - Note: `src/lake_fastf1/__init__.py` (and the `lake-fastf1` console script) is leftover `uv init` scaffolding — the real code lives in `src/*.py`, `src/dags/`, `src/lake_contracts/`, and `app/`.
- `src/lake_contracts/`: lightweight shared package defining lake publication contracts and prediction validation, installed across the root pipeline, `app/api`, and `app/streamlit`.
- `src/dags/data_pipeline.py`: Airflow orchestration (`dag_id="data-pipeline"`, `formula_one_data_pipeline`) for Raw → Bronze → Silver → MySQL.
- `app/api/`: FastAPI prediction service (`main.py`), with its own `pyproject.toml`, `uv.lock`, and `Dockerfile`.
- `app/streamlit/`: Paddock dashboard (`main.py` top navigation + visible season picker, `views/*.py` six pages, and `paddock/` package), with its own `pyproject.toml`, `uv.lock`, and `Dockerfile`.
- `tests/` and each app's `tests/`: three separate `pytest` suites.
- `img/`: project visuals referenced by `README.md` (`lake-fastf1-hero.webp`, `arquitetura.svg`, `modelo.svg`, `roc_curve.png`, and Paddock screenshots); generated lake data lives in gitignored `data/`.
- `.devcontainer/`: VS Code setup ("Python 3.13 and Java 17") — the one place Spark/Delta stages run without extra local setup. It presets `JAVA_HOME` and `PYSPARK_SUBMIT_ARGS` and forwards Jupyter (`8888`) and the Spark UI (`4040`). Outside `.devcontainer/` or `docker compose`, Bronze/Silver stages require a local JVM + Java 17.

## Build, Development, and Pipeline Commands

Use Python 3.13+ and `uv`. The root, `app/api`, and `app/streamlit` are independent `uv` projects with their own `pyproject.toml` and `uv.lock` files. `app/api` and `app/streamlit` set `[tool.uv] package = false` (not built as wheels) and declare `pytest` (plus `httpx` for API `TestClient`) in `[dependency-groups].dev`.

```bash
# Install dependencies (repeat inside app/api or app/streamlit when changing those apps)
uv sync --locked

# Lint and format (Ruff uses defaults, no repo-specific config; CI pins 0.16.2)
uvx ruff@0.16.2 check .
uvx ruff@0.16.2 format --check .   # omit --check to format (or use `uv run ruff ...`)

# Build and start the full stack (Airflow :8080, FastAPI :5002, Streamlit :8501 / STREAMLIT_PORT)
# Each service Dockerfile builds with the repo root as context so src/lake_contracts is included.
docker compose up --build -d

# Run pipeline stages locally/ad hoc (each module has a __main__)
uv run python -m src.extract_data            # FastF1 -> data/raw (Parquet)
uv run python -m src.spark_session           # Bronze: consolidate Raw Parquet -> Delta
uv run python -m src.silver_data             # Silver: champions, driver_statistic_*, driver_all_statistic, tb_abt, marts
uv run python -m src.train_driver_champion   # Train model, log to MLflow

# Serve Streamlit locally on port 8501
(cd app/streamlit && uv run streamlit run main.py)

# Tests (three independent uv projects)
uv run --locked pytest -q                              # root: src/ (tests/)
uv run pytest --cov=src --cov-report=term-missing      # root coverage (no minimum threshold configured)
(cd app/api && uv run --locked pytest -q)              # FastAPI routes (app/api/tests/)
(cd app/streamlit && uv run --locked pytest -q)        # paddock/ modules, lake, API client, and AppTest pages
```

When running Airflow via `docker compose`, `AIRFLOW_HOME` is `/opt/airflow/project/.airflow` and the DAGs folder is `/opt/airflow/project/src/dags` (repo root mounted at `/opt/airflow/project`).

## Configuration & Environment Variables

Configuration is entirely via environment variables loaded from `.env` (gitignored). Copy `.env.example` to `.env`, configure required paths and service settings, and export/source them for local pipeline runs. Never commit credentials or generated data.

Every pipeline module (`src/*.py`) reads required paths via `os.environ[...]` and raises `KeyError` if unset — always run through `docker compose` or with `.env` sourced.

Key variables:
- **Lake & SQL:** `PATH_RAW`, `PATH_BRONZE`, `PATH_SILVER`, `PATH_QUERIES`, `PATH_IMG` (optional; defaults to `<repo>/img`)
- **MLflow:** `MLFLOW_URI`, `MLFLOW_MODEL_REGISTERED`, `MLFLOW_EXPERIMENT_NAME`
- **API:** `API_PORT`, `MODEL_CACHE_TTL`, `MODEL_SKOPS_TRUSTED_TYPES`
- **Streamlit:** `STREAMLIT_PORT`, `LAKE_ROOT` (`/data` read-only mount in Compose; `<repo>/data` locally), `LAKE_READ_MODE` (`legacy` default or `published`), `API_URL` (`http://api-driver-champion:5002` in Compose; `http://localhost:5002` locally)
- **MySQL mirror (`src/sender_local.py`):** `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_ID_TABLE`
- **S3 upload (`src/sender.py`):** `AWS_KEY`, `AWS_SECRET_KEY`, `REGION_NAME`

## Architecture

### Data pipeline layers

The DAG (`src/dags/data_pipeline.py`, `dag_id="data-pipeline"`, `formula_one_data_pipeline`) wires stages with Airflow `Asset` inlets/outlets for explicit lineage: `raw >> bronze >> silver >> sender_mysql`.

1. **Raw** (`src/extract_data.py`, `ExtractData`): pulls each year/round/session (identifiers `"R"` race, `"S"` sprint) from FastF1, flattens session results into a DataFrame, and writes one Parquet file per `{year}_{round:02}_{identifier}.parquet` under `PATH_RAW/results`. Skips files that already exist unless `reload_data=True` (backfills from 1980 to present). Sleeps between requests to be polite to the FastF1/Ergast backend.
2. **Bronze** (`src/spark_session.py`, `consolidate_data`): reads all Raw Parquet files with Spark and overwrites the Delta table at `PATH_BRONZE/results`. `spark_session()` and `spark_save_table()` are the shared Spark/Delta helpers used by the Silver layer too; writes preserve Spark's partitioning unless `output_partitions` is explicitly supplied.
3. **Silver** (`src/silver_data.py`, `SilverData`): loads SQL from `PATH_QUERIES/*.sql` (via `src/queries/`) and runs it against Spark SQL temp views created from Bronze/Silver Delta tables. Produces:
   - `champions` (`champions.sql`) — one row per year: the points leader, `rank_driver`.
   - `driver_statistic_{5,10,20,40,50}` (`driver_statistic.sql`, parameterized by `{last_rounds}`) — rolling-window driver stats as of each `dt_ref` (one row per session date), looking back N rounds, split into overall/Race/Sprint metrics. This is the most complex query in the repo: it builds a per-date "as of" rolling window from `results`, not simple groupby aggregates.
   - `driver_all_statistic` (`consolidate_drivers_statistic`) — inner-joins all five `driver_statistic_N` tables on `(dt_ref, DriverId)`, suffixing every metric column with its window size (`_5`, `_10`, ...) via `add_suffix`.
   - `tb_abt` (`tb_abt.sql`) — the model's analytical base table: `driver_all_statistic` left-joined to `champions` to produce the `flChampion` label (whether this driver was champion that year, as of that `dt_ref`).
   - `mart_driver_round` (`mart_driver_round.sql`) and `mart_standings` (`mart_standings.sql`) — analytical marts built by `analytical_marts()` for dashboard consumption.
4. **MySQL mirror** (`src/sender_local.py`, `send_layer_to_mysql`): walks a layer directory (Bronze or Silver) for `_delta_log` subfolders (every Delta table under that layer), reads each with Spark, converts to pandas, and replaces the corresponding MySQL table (`{MYSQL_ID_TABLE}_{relative_path_with_underscores}`). This serves downstream/BI consumers outside Spark/Delta.
5. **S3 upload** (`src/sender.py`, standalone CLI, not wired into the DAG): uploads all `*.parquet` files from a local folder to S3 and deletes them locally afterward — a manual archival path for Raw data (`python -m src.sender --bucket ...`).

All Silver SQL files are read as raw strings and `.format()`-ed (not parameterized queries) — for example, `driver_statistic.sql` uses `{year_start}`, `{year_stop}`, and `{last_rounds}`. Escape any literal curly braces in SQL (including comments) as `{{` and `}}` or `.format()` will fail.

### Model training

`src/train_driver_champion.py` reads `tb_abt` from Silver, filters the current/incomplete season in Spark before collecting to pandas, performs rolling-origin backtests, saves the out-of-time ROC curve to `img/roc_curve.png` via `save_roc_curve` (or `PATH_IMG`), fits a `SimpleImputer` + `RandomForestClassifier` pipeline, calibrates probabilities, and logs the model, ROC curve artifact, and model card to MLflow. Feature selection is name-based through `NON_FEATURES`, so column order is not part of the contract. MLflow 3 saves scikit-learn models in **skops** format and only reopens types listed in `SKOPS_TRUSTED_TYPES` (passed to `log_model`); add any new custom/tree type there, and keep the `__main__` block importing `main` from `src.train_driver_champion` so custom classes serialize under an importable module.

### Serving layer

- **`app/api/main.py`** (FastAPI): serves `MLFLOW_MODEL_REGISTERED`. `model_find` caches the loaded model for `MODEL_CACHE_TTL` seconds and logs the real load error (routes still return 500 `"Model not found"`). `_load_local_model` opens skops models with the `MLmodel` trusted types plus `MODEL_SKOPS_TRUSTED_TYPES` (default `sklearn.tree._tree.Tree`), so models saved under an older skops keep loading. The image installs `uv.lock` (`uv sync --frozen`) because unpinned installs once pulled a newer skops that rejected the registered model. `POST /v1/predict` normalizes candidates per snapshot and accepts `include_intervals` (default `true`); disabling it skips member-level ensemble scoring. The legacy `/predict` contract remains unchanged.
- **`app/streamlit/`** ("Paddock", dark theme): six pages under a native top `st.navigation`: Visão geral (`/`), Corridas, Pilotos, Previsão, Modelo, Dados (`views/`). The library lives in `paddock/`: `lake.py` and `api.py` own every `st.cache_data` (`data.py` holds the per-use-case loaders and their column lists); `season`, `drivers`, `forecast`, `features`, and `quality` are pure pandas (no Streamlit import); presentation/helpers live in `theme`, `charts`, `components`, and `fmt`. Reads Silver marts (`mart_standings`, `mart_driver_round`), `champions`, `tb_abt`, and Bronze via `paddock.lake.read` (projection + predicates, cached by Delta version, 60 s version TTL); with `LAKE_READ_MODE=published`, every table comes from the release pinned by `lake_contracts` (`ContractError` becomes `LakeUnavailable`). Season (`?ano=`, visibly labeled in the header, kept across pages, and mirrored by a synced `Ano da corrida` selectbox alongside `Grande Prêmio` on Corridas), GP (`?gp=`), driver (`?piloto=`/`?vs=`, display name), and forecast date (`?ref=`) are widgets bound with `bind="query-params"`, so their labels must stay unique and stable. Only Previsão and Modelo call the API (`paddock.api`, which validates predictions with `lake_contracts.validate_predictions` inside the cached function so failures and off-contract responses are never cached). Do not use `driver_statistic_life` for careers (it is a legacy capped window outside the DAG); careers come from the marts.

### Spark/Delta conventions

- `spark_save_table()` performs a full overwrite with schema replacement and does not force `coalesce(1)`; `output_partitions` is available for explicit control. There is no merge/upsert processing yet.
- Each Airflow task owns and closes its `SparkSession`; the five rolling-statistic windows share one session and a cached Bronze view within their task.
- Delta tables are read into Spark SQL via `createOrReplaceTempView`, so all Silver transformations are plain Spark SQL against `PATH_QUERIES/*.sql`, not DataFrame API chains.

### Airflow specifics

- Uses the Airflow 3 SDK style (`from airflow.sdk import Asset, dag, task, task_group`), decorator-based tasks, and explicit `Asset` inlets/outlets for lineage between Raw/Bronze/Silver/MySQL stages — not classic `DAG()`/`PythonOperator`.
- Scheduled weekly (`schedule="0 0 * * 1"`, Monday), `catchup=False`, `max_active_runs=1`.
- The Airflow image (root `Dockerfile`) extracts `[project].dependencies` from root `pyproject.toml` and installs them alongside `src/lake_contracts` via `pip`, pinning `apache-airflow==${AIRFLOW_VERSION}` to match the base image.

## Coding Style & Naming Conventions

- Use four-space indentation, `snake_case` modules/functions, `PascalCase` classes, and `UPPER_SNAKE_CASE` constants.
- Follow Ruff formatting (`uvx ruff@0.16.2 format .`).
- Keep dashboard analytics separate from presentation and data access (`paddock/` pure pandas modules vs. `lake.py`/`api.py` vs. `views/`).
- Silver SQL uses Python `.format()` placeholders: escape literal braces as `{{` and `}}`.

## Testing Guidelines & CI

Name test files `test_*.py` and functions `test_*`. All three test suites are deliberately infra-free: FastF1 (network), Spark/Delta (JVM), MLflow, MySQL, and S3 are mocked or replaced with `tmp_path`, so `pytest` runs in seconds.

What's covered:
- **root (`tests/`):** `ExtractData` (FastF1 mocked), `sender_local.find_delta_tables` / `create_mysql_engine`, `sender.Sender` (S3 client mocked), `spark_save_table` Delta write-chain (mock DataFrame), `silver_data.read_sql_file` + the `.format()` brace-safety contract of every file in `src/queries/`, and training helpers (`prepare_training_frame`, snapshot normalization, skops serialization round-trip).
- **`app/api/tests/`:** FastAPI routes with the model mocked via `main.model_find`.
- **`app/streamlit/tests/`:** a coherent mini-lake written as real Delta tables in `tmp_path` (`LAKE_ROOT`), plus a published release (manifest, `published.json`, `current.json`) for `LAKE_READ_MODE=published`: pure `paddock` modules (`season`, `drivers`, `forecast`, `features`, `quality`, `fmt`, `theme`, `charts`), `lake` (version TTL, release pinning, contract errors), `api` (failures and off-contract responses not cached), and every page through `streamlit.testing.v1.AppTest` with the API mocked online and offline.

**Not** covered: actual SQL transformations / Silver Spark execution (only `.format()` safety is smoke-checked, not computed results), the Airflow DAG, and end-to-end training runs against MLflow/Spark.

**CI (`.github/workflows/tests.yml`):** runs on every `push` and `pull_request` — a `format` job (`uvx ruff@0.16.2 check .` and `format --check .`) plus a `pytest` matrix (one job per `uv` project: `root`, `api`, `streamlit`, running `uv run --locked pytest -q`). `setup-uv` is pinned to `0.12.0` to match the root `uv_build` constraint; ruff is pinned to `0.16.2` (matching the root dependency).

## Commit & Pull Request Guidelines

- Follow repository history: `feat(streamlit): ...`, `fix(api): ...`, `docs: ...`, or `test: ...`.
- Keep commits focused.
- PRs should explain behavior changes, link relevant issues, list validation, and include screenshots for dashboard changes.
- Update affected documentation and data contracts.
