"""Leitura somente leitura das tabelas Delta do lake, com cache por versão.

O modo vem de `LAKE_READ_MODE`, interpretado por `lake_contracts.configured_snapshot`:

- `legacy` (padrão): cada tabela em `LAKE_ROOT/<camada>/<tabela>`, na versão mais recente,
  checada a cada `VERSION_TTL` segundos;
- `published`: caminho e versão vêm do manifesto do release em `current.json`, então todas as
  tabelas lidas pertencem ao mesmo conjunto validado.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pyarrow as pa
import streamlit as st
from deltalake import DeltaTable
from deltalake.exceptions import DeltaError
from lake_contracts import TABLES, ContractError, configured_snapshot

from paddock import settings


class LakeUnavailable(RuntimeError):
    """Tabela ausente ou ilegível; a página mostra a mensagem em vez de quebrar."""


def _now() -> float:
    return time.time()


def _bucket() -> int:
    return int(_now() // settings.VERSION_TTL)


def table_path(layer: str, name: str) -> str:
    return str(settings.lake_root() / layer / name)


# --------------------------------------------------------------------- release


@st.cache_data(ttl=settings.VERSION_TTL * 2, show_spinner=False)
def _release(root: str, mode: str, bucket: int) -> dict | None:
    del mode, bucket  # chaves de cache: outro modo ou nova janela relêem current.json
    try:
        snapshot = configured_snapshot(root)
        if snapshot is None:
            return None
        tables = {name: snapshot.table(name) for name in TABLES}
    except ContractError as exc:
        raise LakeUnavailable(
            f"Release publicado indisponível em {root}: {exc}"
        ) from exc
    manifest = snapshot.manifest
    return {
        "release_id": snapshot.release_id,
        "tables": {
            name: (str(path), version) for name, (path, version) in tables.items()
        },
        "created_at": manifest.get("created_at"),
        "code_revision": manifest.get("code_revision"),
        "quality": (manifest.get("quality") or {}).get("status"),
        "mode": manifest.get("mode"),
        "reference_year": manifest.get("reference_year"),
        "inventory": manifest.get("inventory") or {},
    }


def release() -> dict | None:
    """Release publicado em uso, ou `None` no modo legacy."""
    return _release(str(settings.lake_root()), settings.read_mode(), _bucket())


# ---------------------------------------------------------------------- leitura


@st.cache_data(ttl=settings.VERSION_TTL * 2, show_spinner=False)
def _version(path: str, bucket: int) -> int:
    del bucket  # só separa janelas de checagem
    try:
        return DeltaTable(path).version()
    except (DeltaError, OSError) as exc:
        raise LakeUnavailable(
            f"Tabela Delta indisponível em {path}. Execute o pipeline ou confira LAKE_ROOT."
        ) from exc


def locate(layer: str, name: str) -> tuple[str, int]:
    """Caminho e versão Delta que devem ser lidos para `<camada>/<tabela>`."""
    published = release()
    if published is None:
        path = table_path(layer, name)
        return path, _version(path, _bucket())
    key = f"{layer}/{name}"
    if key not in published["tables"]:
        raise LakeUnavailable(f"A tabela {key} não faz parte do release publicado.")
    path, version = published["tables"][key]
    return path, version


def version(layer: str, name: str) -> int:
    return locate(layer, name)[1]


@st.cache_data(max_entries=96, show_spinner=False)
def _read(
    path: str, version: int, columns: tuple | None, filters: tuple
) -> pd.DataFrame:
    try:
        table = DeltaTable(path, version=version)
        return table.to_pandas(
            columns=list(columns) if columns else None, filters=list(filters) or None
        )
    except (DeltaError, OSError, ValueError) as exc:
        raise LakeUnavailable(f"Não foi possível ler {path}: {exc}") from exc


def read(
    layer: str, name: str, columns: list[str] | None = None, filters: tuple = ()
) -> pd.DataFrame:
    """Lê só as colunas e linhas pedidas; a chave de cache inclui a versão Delta."""
    path, table_version = locate(layer, name)
    return _read(
        path, table_version, tuple(columns) if columns else None, tuple(filters)
    )


def season_filter(season: int, column: str = "season") -> tuple:
    return ((column, "=", int(season)),)


# ------------------------------------------------------------------- catálogo


@st.cache_data(max_entries=64, show_spinner=False)
def _table_info(path: str, table_version: int, layer: str, name: str) -> dict:
    table = DeltaTable(path, version=table_version)
    actions = pa.table(table.get_add_actions(flatten=True))
    history = table.history()
    commit = next(
        (entry for entry in history if entry.get("version") == table_version),
        history[0] if history else {},
    )
    records = actions.column("num_records").to_pylist() if actions.num_rows else []
    return {
        "layer": layer,
        "table": name,
        "available": True,
        "version": table_version,
        "rows": int(sum(value or 0 for value in records)),
        "files": actions.num_rows,
        "size_mb": sum(actions.column("size_bytes").to_pylist()) / 1_048_576
        if actions.num_rows
        else 0.0,
        "columns": len(table.schema().fields),
        "last_write": datetime.fromtimestamp(commit["timestamp"] / 1000, tz=UTC)
        if commit.get("timestamp")
        else None,
        "operation": commit.get("operation", ""),
    }


def table_info(layer: str, name: str) -> dict:
    """Metadados Delta (sem ler os dados): versão, linhas, arquivos, última escrita."""
    try:
        path, table_version = locate(layer, name)
        return _table_info(path, table_version, layer, name)
    except (LakeUnavailable, DeltaError, OSError):
        return {"layer": layer, "table": name, "available": False}


def tables() -> list[tuple[str, str]]:
    """Tabelas Delta de Bronze e Silver: as do release ou as presentes no disco."""
    published = release()
    if published is not None:
        return sorted(tuple(key.split("/", 1)) for key in published["tables"])
    found = []
    for layer in ("bronze", "silver"):
        base = settings.lake_root() / layer
        if not base.is_dir():
            continue
        for child in sorted(base.iterdir()):
            if (child / "_delta_log").is_dir():
                found.append((layer, child.name))
    return found


def raw_inventory() -> dict:
    """Sessões Raw: inventário do release publicado ou Parquets em raw/results."""
    published = release()
    if published is not None:
        inventory = published["inventory"]
        return {
            "files": len(inventory),
            "latest": max(inventory) if inventory else None,
            "size_mb": None,
            "last_write": None,
        }
    files = sorted((Path(settings.lake_root()) / "raw" / "results").glob("*.parquet"))
    if not files:
        return {"files": 0, "latest": None, "size_mb": 0.0, "last_write": None}
    newest = max(files, key=lambda file: file.stat().st_mtime)
    return {
        "files": len(files),
        "latest": newest.name,
        "size_mb": sum(file.stat().st_size for file in files) / 1_048_576,
        "last_write": datetime.fromtimestamp(newest.stat().st_mtime, tz=UTC),
    }


def clear_caches() -> None:
    for cached in (_release, _version, _read, _table_info):
        cached.clear()
