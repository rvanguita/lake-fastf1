"""Build isolated releases, validate them, then atomically select a publication.

All commands default to shadow operation: only `promote`/`rollback` change current.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
from deltalake import DeltaTable
from lake_contracts import (
    TABLES,
    ContractError,
    atomic_json,
    current_id,
    load_snapshot,
    promote,
    read_json,
    record_event,
    release_directory,
    utc_now,
)

from src.contracts import content_hash, table_reference, validate_frame, validate_tables

SESSION_NAME = re.compile(r"^(\d{4})_(\d{2})_([RS])$")


def code_fingerprint() -> str:
    base = Path(__file__).resolve().parents[1]
    paths = [
        base / "src" / name
        for name in (
            "publication.py",
            "contracts.py",
            "silver_data.py",
            "spark_session.py",
        )
    ]
    paths += sorted((base / "src/queries").glob("*.sql"))
    paths += sorted((base / "packages/lake_contracts/src").rglob("*.py"))
    return hashlib.sha256(b"".join(path.read_bytes() for path in paths)).hexdigest()


def revision() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def capture_inputs(source: Path, destination: Path, tombstones: set[str]) -> dict:
    destination.mkdir(parents=True)
    for identifier in tombstones:
        if not SESSION_NAME.fullmatch(identifier):
            raise ContractError(f"Invalid removed session: {identifier}")
    inventory = {}
    for original in sorted(source.glob("*.parquet")):
        match = SESSION_NAME.fullmatch(original.stem)
        if not match:
            raise ContractError(f"Unexpected session filename: {original.name}")
        if original.stem in tombstones:
            continue
        copy = destination / original.name
        shutil.copy2(original, copy)
        frame = pd.read_parquet(copy)
        validate_frame("bronze/results", frame)
        year, number, kind = match.groups()
        if (
            frame.empty
            or not (
                frame["Year"].eq(int(year))
                & frame["RoundNumber"].eq(int(number))
                & frame["Mode"].eq("Race" if kind == "R" else "Sprint")
            ).all()
        ):
            raise ContractError(
                f"Session contents disagree with filename: {original.name}"
            )
        inventory[original.stem] = {
            "hash": content_hash(frame),
            "rows": len(frame),
            "year": int(year),
        }
    if not inventory:
        raise ContractError("No session results available")
    return inventory


def _build_tables(
    root: Path, directory: Path, *, parent, year: int, years: set[int] | None
) -> dict:
    from delta.tables import DeltaTable as SparkDeltaTable

    from src.silver_data import SilverData
    from src.spark_session import spark_save_table, spark_session

    if parent and years:
        for name in TABLES:
            path, _ = parent.table(name)
            shutil.copytree(path, directory / name)
    spark = spark_session()
    silver = None
    try:
        raw_files = sorted((directory / "raw/results").glob("*.parquet"))
        selected = [
            path for path in raw_files if not years or int(path.name[:4]) in years
        ]
        # A removal can leave no source file in the affected season.
        source = selected or raw_files[:1]
        bronze = spark.read.option("mergeSchema", "true").parquet(*map(str, source))
        if not selected:
            bronze = bronze.limit(0)
        path = str(directory / "bronze/results")
        if parent and years:
            predicate = f"Year IN ({','.join(map(str, sorted(years)))})"
            SparkDeltaTable.forPath(spark, path).delete(predicate)
            bronze.write.format("delta").mode("append").save(path)
        else:
            spark_save_table(path, bronze)
        silver = SilverData(
            spark=spark,
            bronze=directory / "bronze",
            silver=directory / "silver",
            year=year,
            affected_years=years,
        )
        silver.read_save_query("champions")
        silver.driver_statistics()
        silver.consolidate_drivers_statistic()
        silver.tb_abt()
        silver.analytical_marts()
    finally:
        if silver is not None:
            spark.catalog.clearCache()
        spark.stop()
    return {name: table_reference(root, directory / name) for name in TABLES}


def compare_releases(root: Path, first: dict, second: dict) -> None:
    for name in TABLES:
        frames = []
        for manifest in (first, second):
            reference = manifest["tables"][name]
            frame = DeltaTable(
                str(root / reference["path"]), version=reference["version"]
            ).to_pandas()
            columns = sorted(frame.columns)
            frames.append(
                frame[columns]
                .sort_values(columns, na_position="first")
                .reset_index(drop=True)
            )
        try:
            pd.testing.assert_frame_equal(
                *frames, check_dtype=True, check_exact=False, rtol=1e-9, atol=1e-9
            )
        except AssertionError as exc:
            raise ContractError(f"Incremental/full mismatch in {name}: {exc}") from exc


def build_release(
    root: Path | str,
    raw: Path | str,
    *,
    mode: str = "full",
    year: int | None = None,
    tombstones=(),
) -> dict:
    root, raw = Path(root).resolve(), Path(raw).resolve()
    if mode not in {"full", "incremental", "compare"}:
        raise ContractError("Unknown build mode")
    year = year or datetime.now(UTC).year
    identifier = (
        datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:12]
    )
    directory = release_directory(root, identifier)
    directory.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    record_event(root, identifier, "build", "running", mode=mode)
    try:
        parent_id = current_id(root)
        parent = load_snapshot(root, parent_id) if parent_id else None
        inventory = capture_inputs(raw, directory / "raw/results", set(tombstones))
        old = parent.manifest["inventory"] if parent else {}
        missing = set(old).difference(inventory).difference(tombstones)
        if missing:
            raise ContractError(
                f"Raw sessions disappeared without explicit tombstones: {sorted(missing)}"
            )
        changed = {
            key
            for key in set(old) | set(inventory)
            if old.get(key) != inventory.get(key)
        }
        fingerprint = code_fingerprint()
        compatible = bool(
            parent
            and parent.manifest.get("code_fingerprint") == fingerprint
            and parent.manifest.get("reference_year") == year
        )
        if not changed and compatible and mode != "full":
            record_event(
                root,
                identifier,
                "build",
                "unchanged",
                release_id=parent_id,
                duration_seconds=time.monotonic() - started,
            )
            return {
                "release_id": parent_id,
                "status": "unchanged",
                "run_id": identifier,
            }
        years = (
            {int(key[:4]) for key in changed} if compatible and mode != "full" else None
        )
        references = _build_tables(
            root, directory, parent=parent, year=year, years=years
        )
        quality = validate_tables(root, references, year)
        manifest = {
            "schema_version": 1,
            "release_id": identifier,
            "parent_release_id": parent_id,
            "created_at": utc_now(),
            "reference_year": year,
            "code_revision": revision(),
            "code_fingerprint": fingerprint,
            "inventory": inventory,
            "tombstones": sorted(tombstones),
            "tables": references,
            "quality": quality,
            "mode": "incremental" if years else "full",
            "affected_years": sorted(years)
            if years
            else sorted({v["year"] for v in inventory.values()}),
        }
        if mode == "compare" and years:
            comparison = release_directory(root, identifier + "_reference")
            comparison.mkdir()
            shutil.copytree(directory / "raw", comparison / "raw")
            full_refs = _build_tables(
                root, comparison, parent=None, year=year, years=None
            )
            validate_tables(root, full_refs, year)
            compare_releases(root, manifest, {"tables": full_refs})
            manifest["equivalence"] = "passed"
        atomic_json(directory / "manifest.json", manifest)
        record_event(
            root,
            identifier,
            "build",
            "validated",
            duration_seconds=time.monotonic() - started,
            changed_sessions=sorted(changed),
            tables=quality["tables"],
        )
        return {"release_id": identifier, "status": "validated", "run_id": identifier}
    except Exception as exc:
        record_event(
            root,
            identifier,
            "build",
            "failed",
            error=str(exc),
            duration_seconds=time.monotonic() - started,
        )
        raise


def validate_release(root: Path, identifier: str, *, published=False) -> dict:
    snapshot = load_snapshot(root, identifier, published=published)
    return validate_tables(
        root, snapshot.manifest["tables"], snapshot.manifest["reference_year"]
    )


def publish_release(root: Path, identifier: str, *, rollback=False) -> dict:
    validate_release(root, identifier, published=rollback)
    try:
        snapshot = promote(root, identifier, rollback=rollback)
        record_event(
            root, identifier, "publication", "rolled_back" if rollback else "published"
        )
        return {"release_id": snapshot.release_id, "status": "published"}
    except Exception as exc:
        record_event(root, identifier, "publication", "failed", error=str(exc))
        raise


def status(root: Path) -> dict:
    result = {"release_id": current_id(root), "operations": []}
    for path in sorted(
        (root / "operations").glob("*/*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[:30]:
        result["operations"].append(read_json(path))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=Path(os.getenv("LAKE_ROOT", "data"))
    )
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    build.add_argument(
        "--raw", type=Path, default=Path(os.getenv("PATH_RAW", "data/raw")) / "results"
    )
    build.add_argument(
        "--mode", choices=["full", "incremental", "compare"], default="full"
    )
    build.add_argument("--year", type=int)
    build.add_argument("--remove-session", action="append", default=[])
    for command in ("validate", "promote", "rollback", "mirror"):
        sub.add_parser(command).add_argument("release_id")
    sub.add_parser("status")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.command == "build":
        result = build_release(
            root,
            args.raw,
            mode=args.mode,
            year=args.year,
            tombstones=args.remove_session,
        )
    elif args.command == "validate":
        result = validate_release(root, args.release_id)
    elif args.command in {"promote", "rollback"}:
        result = publish_release(
            root, args.release_id, rollback=args.command == "rollback"
        )
    elif args.command == "mirror":
        from src.sender_local import mirror_release

        result = mirror_release(root, args.release_id)
    else:
        result = status(root)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
