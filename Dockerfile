ARG AIRFLOW_VERSION=3.3.1

FROM apache/airflow:${AIRFLOW_VERSION}-python3.13

ARG AIRFLOW_VERSION

USER root

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        openjdk-17-jre-headless \
    && JAVA_HOME_PATH="$(dirname "$(dirname "$(readlink -f "$(command -v java)")")")" \
    && ln -sfn "${JAVA_HOME_PATH}" /opt/java \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

ENV JAVA_HOME=/opt/java
ENV PATH="${JAVA_HOME}/bin:${PATH}"
ENV PYTHONPATH=/opt/airflow/project
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

USER airflow

COPY --chown=airflow:root pyproject.toml /tmp/pyproject.toml
COPY --chown=airflow:root src/lake_contracts /tmp/lake-contracts

RUN python -c 'import re, tomllib; from pathlib import Path; deps = tomllib.loads(Path("/tmp/pyproject.toml").read_text())["project"]["dependencies"]; Path("/tmp/requirements.txt").write_text("\n".join(d for d in deps if re.split(r"[<>=!~;\[\s]", d, maxsplit=1)[0].lower() not in {"apache-airflow", "lake-contracts"}) + "\n")' \
    && pip install \
        --no-cache-dir \
        --disable-pip-version-check \
        "apache-airflow==${AIRFLOW_VERSION}" \
        -r /tmp/requirements.txt \
        /tmp/lake-contracts \
    && rm -rf /tmp/pyproject.toml /tmp/requirements.txt /tmp/lake-contracts
