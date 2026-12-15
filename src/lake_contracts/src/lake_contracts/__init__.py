"""Portable publication and prediction contracts; no analytics dependencies."""

from __future__ import annotations

import contextlib
import fcntl
import json
import math
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

WINDOWS = (5, 10, 20, 40, 50)
TABLES = (
    "bronze/results",
    "silver/champions",
    *(f"silver/driver_statistic_{n}" for n in WINDOWS),
    "silver/driver_all_statistic",
    "silver/tb_abt",
    "silver/mart_driver_round",
    "silver/mart_standings",
)


class ContractError(ValueError):
    """An input or publication cannot be consumed safely."""


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".writing-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(
                value, stream, ensure_ascii=False, sort_keys=True, allow_nan=False
            )
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise TypeError("Expected an object")
        return value
    except (OSError, TypeError, ValueError) as exc:
        raise ContractError(f"Cannot read publication metadata: {path}") from exc


def safe_path(root: Path, relative: str) -> Path:
    root = root.resolve()
    if not isinstance(relative, str) or Path(relative).is_absolute():
        raise ContractError("Publication paths must be relative")
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ContractError("Publication path escapes the lake")
    return path


def release_directory(root: Path, release_id: str) -> Path:
    if not isinstance(release_id, str) or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,100}", release_id
    ):
        raise ContractError("Invalid release identifier")
    return root / "releases" / release_id


def current_id(root: Path) -> str | None:
    pointer = root / "current.json"
    if not pointer.exists():
        return None
    identifier = read_json(pointer).get("release_id")
    release_directory(root, identifier)
    return identifier


@dataclass(frozen=True)
class Snapshot:
    root: Path
    release_id: str
    manifest: dict

    def table(self, name: str) -> tuple[Path, int]:
        try:
            reference = self.manifest["tables"][name]
            path = safe_path(self.root, reference["path"])
            version = reference["version"]
            if type(version) is not int or version < 0:
                raise ContractError("Invalid Delta version")
            if not (path / "_delta_log").is_dir():
                raise ContractError(f"Missing Delta table: {name}")
            return path, version
        except (KeyError, TypeError) as exc:
            raise ContractError(f"Invalid table reference: {name}") from exc


def load_snapshot(
    root: Path | str, release_id: str | None = None, *, published: bool = True
) -> Snapshot:
    root = Path(root).resolve()
    identifier = release_id or current_id(root)
    if identifier is None:
        raise ContractError(
            "No published lake; build, validate and promote a release first"
        )
    directory = release_directory(root, identifier)
    manifest = read_json(directory / "manifest.json")
    if (
        manifest.get("schema_version") != 1
        or manifest.get("release_id") != identifier
        or set(manifest.get("tables", {})) != set(TABLES)
        or manifest.get("quality", {}).get("status") != "passed"
    ):
        raise ContractError("Incomplete or unvalidated publication manifest")
    if published and not (directory / "published.json").is_file():
        raise ContractError("Release has never been published")
    snapshot = Snapshot(root, identifier, manifest)
    for name in TABLES:
        snapshot.table(name)
    return snapshot


def configured_snapshot(
    root: Path | str, release_id: str | None = None
) -> Snapshot | None:
    mode = os.getenv("LAKE_READ_MODE", "legacy")
    if mode == "legacy":
        return None
    if mode != "published":
        raise ContractError("LAKE_READ_MODE must be legacy or published")
    return load_snapshot(root, release_id)


@contextlib.contextmanager
def publication_lock(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".publication.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def promote(root: Path | str, release_id: str, *, rollback: bool = False) -> Snapshot:
    root = Path(root).resolve()
    with publication_lock(root):
        snapshot = load_snapshot(root, release_id, published=rollback)
        previous = current_id(root)
        if previous == release_id:
            return snapshot
        if not rollback and snapshot.manifest.get("parent_release_id") != previous:
            raise ContractError(
                "Publication changed since this candidate was built; rebuild it"
            )
        directory = release_directory(root, release_id)
        if not (directory / "published.json").exists():
            atomic_json(directory / "published.json", {"published_at": utc_now()})
        atomic_json(root / "current.json", {"release_id": release_id})
        return snapshot


def record_event(root: Path, run_id: str, task: str, status: str, **details) -> None:
    release_directory(root, run_id)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", task):
        raise ContractError("Invalid task identifier")
    atomic_json(
        root / "operations" / run_id / f"{task}.json",
        {
            "run_id": run_id,
            "task": task,
            "status": status,
            "updated_at": utc_now(),
            **details,
        },
    )


def validate_records(values: list[dict], features: list[str]) -> list[dict]:
    identifiers = set()
    records = []
    for row in values:
        identifier = row.get("id")
        if (
            isinstance(identifier, bool)
            or not isinstance(identifier, (str, int))
            or not str(identifier).strip()
        ):
            raise ContractError("Each observation requires a non-empty id")
        if str(identifier) in identifiers:
            raise ContractError("Duplicate observation id")
        identifiers.add(str(identifier))
        missing = [feature for feature in features if feature not in row]
        if missing:
            raise ContractError(f"missing feature columns: {missing}")
        result = dict(row)
        for feature in features:
            value = row[feature]
            if value is None:
                continue
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ContractError(f"Invalid numeric feature: {feature}") from exc
            if not math.isfinite(number):
                raise ContractError(f"Non-finite feature: {feature}")
            result[feature] = number
        if "prediction_group" in row and (
            row["prediction_group"] is None or not str(row["prediction_group"]).strip()
        ):
            raise ContractError("prediction_group must be non-empty")
        records.append(result)
    return records


def validate_predictions(body: dict, rows: list[dict]) -> dict:
    predictions = body.get("predictions") if isinstance(body, dict) else None
    ids = [str(row["id"]) for row in rows]
    if (
        len(set(ids)) != len(ids)
        or not isinstance(predictions, dict)
        or set(predictions) != set(ids)
    ):
        raise ContractError(
            "Prediction response must contain every candidate exactly once"
        )
    totals = {}
    for row, identifier in zip(rows, ids, strict=True):
        prediction = predictions[identifier]
        value = prediction.get("probability") if isinstance(prediction, dict) else None
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not 0 <= value <= 1
        ):
            raise ContractError("Probability outside [0, 1]")
        group = str(row.get("prediction_group", identifier.rsplit("_", 1)[0]))
        totals[group] = totals.get(group, 0.0) + value
        if "lower" in prediction or "upper" in prediction:
            lower, upper = prediction.get("lower"), prediction.get("upper")
            if (
                not all(
                    isinstance(x, (int, float)) and math.isfinite(x)
                    for x in (lower, upper)
                )
                or not 0 <= lower <= upper <= 1
            ):
                raise ContractError("Invalid ensemble interval")
    if any(
        not math.isclose(total, 1.0, rel_tol=0, abs_tol=1e-9)
        for total in totals.values()
    ):
        raise ContractError("Probabilities do not sum to one within each snapshot")
    return predictions
