FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.0 /uv /usr/local/bin/uv
WORKDIR /app/app/streamlit
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PATH="/app/app/streamlit/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
# Instala exatamente o uv.lock testado (sem versões soltas).
COPY packages/lake_contracts /app/packages/lake_contracts
COPY app/streamlit/pyproject.toml app/streamlit/uv.lock ./
RUN uv sync --frozen --no-dev
COPY app/streamlit/.streamlit ./.streamlit
COPY app/streamlit/main.py ./
COPY app/streamlit/paddock ./paddock
COPY app/streamlit/views ./views
EXPOSE 8501
CMD ["streamlit", "run", "main.py", "--server.address=0.0.0.0", "--server.port=8501"]
