# Repository Guidelines

## Project Structure & Module Organization

- `src/`: FastF1 ingestion, Spark/Delta processing, model training, and storage integrations; `src/queries/` contains Silver SQL transformations.
- `dags/data_pipeline.py`: Airflow orchestration for Raw → Bronze → Silver → MySQL.
- `app/api/`: FastAPI prediction service; `app/streamlit/`: Paddock dashboard; `app/dash/`: Race Control dashboard, with pages in `pages/` and CSS in `assets/`.
- `tests/` and each app's `tests/`: separate pytest suites.
- `docs/`: architecture illustrations and `analytics-data-contract.md`; generated lake data lives in ignored `data/`.

## Build, Test, and Development Commands

Use Python 3.13+ and `uv`. The root and each app have independent `pyproject.toml` and `uv.lock` files.

- `uv sync --locked`: install root dependencies; repeat inside the app being changed.
- `docker compose up --build -d`: build and start Airflow, API, and both dashboards.
- `uv run python -m src.extract_data`: ingest Raw results; subsequently run `src.spark_session`, `src.silver_data`, and `src.train_driver_champion` with the same invocation pattern.
- `uv run --project app/dash python app/dash/main.py`: serve Dash on port 8050.
- `(cd app/streamlit && uv run streamlit run main.py)`: serve Streamlit on port 8501.
- `uvx ruff@0.16.2 check .` and `uvx ruff@0.16.2 format --check .`: reproduce CI lint/format checks; omit `--check` to format.

## Coding Style & Naming Conventions

Use four-space indentation, `snake_case` modules/functions, `PascalCase` classes, and `UPPER_SNAKE_CASE` constants. Follow Ruff formatting. Keep dashboard analytics separate from presentation and data access. Silver SQL uses Python `.format()` placeholders: escape literal braces as `{{` and `}}`. Keep DAG dependencies synchronized between root `pyproject.toml` and `requirements.txt`.

## Testing Guidelines

Run `uv run --locked pytest -q` from the root and independently from `app/api`, `app/streamlit`, and `app/dash`; CI runs all four. Name files `test_*.py` and functions `test_*`. Mock external services and use `tmp_path` for temporary Delta fixtures. Root coverage: `uv run pytest --cov=src --cov-report=term-missing`; no minimum threshold is configured.

## Commit & Pull Request Guidelines

Follow history: `feat(dash): ...`, `fix(api): ...`, `docs: ...`, or `test: ...`. Keep commits focused. PRs should explain behavior changes, link relevant issues, list validation, and include screenshots for dashboard changes. Update affected documentation and data contracts.

## Configuration

Copy `.env.example` to `.env`, configure required paths and service settings, and export them for local pipeline runs. Never commit credentials or generated data. Spark stages require Java 17; `.devcontainer/` provides setup. See `CLAUDE.md` for detailed architecture.
