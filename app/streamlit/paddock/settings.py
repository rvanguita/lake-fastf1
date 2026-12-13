"""Configuração por variáveis de ambiente e constantes compartilhadas."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

_HERE = Path(__file__).resolve()
# Repositório local: a pasta que contém o docker-compose.yml. No container, LAKE_ROOT=/data.
REPO = next(
    (path for path in _HERE.parents if (path / "docker-compose.yml").is_file()),
    _HERE.parents[1],
)

VERSION_TTL = 60  # segundos entre checagens de versão Delta / release publicado
API_GET_TTL = 300
API_POST_TTL = 600
# Mesmo valor do SimpleImputer do treino para features ausentes.
FEATURE_FILL = -10000


def lake_root() -> Path:
    return Path(os.getenv("LAKE_ROOT") or REPO / "data")


def read_mode() -> str:
    """`legacy` (padrão) ou `published`; interpretado por `lake_contracts`."""
    return os.getenv("LAKE_READ_MODE", "legacy")


def api_url() -> str:
    return (os.getenv("API_URL") or "http://localhost:5002").rstrip("/")


def current_year() -> int:
    """Ano corrente: a temporada dele é tratada como em aberto (o treino a exclui)."""
    return datetime.now(UTC).year
