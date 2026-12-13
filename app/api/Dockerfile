FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.0 /uv /usr/local/bin/uv
WORKDIR /app/app/api
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PATH="/app/app/api/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
# Instala exatamente o uv.lock testado: versões soltas deixaram a imagem com um
# skops mais novo que recusava o modelo registrado.
COPY packages/lake_contracts /app/packages/lake_contracts
COPY app/api/pyproject.toml app/api/uv.lock ./
RUN uv sync --frozen --no-dev
COPY app/api/main.py ./
CMD ["python", "main.py"]
