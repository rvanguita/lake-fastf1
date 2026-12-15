"""Blocking data contracts for candidate releases, independent of live services."""

from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd
from deltalake import DeltaTable

from lake_contracts import TABLES, WINDOWS, ContractError

BRONZE_COLUMNS = {
    "Year",
    "RoundNumber",
    "Mode",
    "DriverId",
    "Date",
    "Points",
    "Position",
    "GridPosition",
    "ClassifiedPosition",
    "Status",
    "FullName",
    "Abbreviation",
    "TeamId",
    "TeamName",
    "TeamColor",
    "EventName",
}
RESULT_STATUS = {"FINISHED", "DNF", "DNS", "DNQ", "DSQ", "NC"}


def validate_frame(name: str, frame: pd.DataFrame) -> None:
    if name == "bronze/results":
        keys = ["Year", "RoundNumber", "Mode", "DriverId"]
        required = BRONZE_COLUMNS
        non_negative = ["Points"]
    elif name == "silver/champions":
        keys, required, non_negative = (
            ["Year"],
            {"Year", "DriverId", "rank_driver", "total_points"},
            ["total_points"],
        )
    elif name.startswith("silver/mart_"):
        keys = ["season", "round_number", "driver_id"]
        if name.endswith("driver_round"):
            required = {
                *keys,
                "event_date",
                "points",
                "result_status",
                "started",
                "official_grid",
                "official_finish",
            }
            non_negative = ["points"]
        else:
            required = {
                *keys,
                "event_date",
                "round_points",
                "cumulative_points",
                "championship_rank",
            }
            non_negative = ["round_points", "cumulative_points"]
    else:
        keys = ["dt_ref", "DriverId"]
        required = set(keys)
        if name.endswith("tb_abt"):
            required.add("flChampion")
        non_negative = [c for c in frame if c.startswith(("qty_", "total_points"))]
    missing = required.difference(frame.columns)
    if missing:
        raise ContractError(f"{name}: missing columns {sorted(missing)}")
    if frame[keys].isna().any().any() or frame.duplicated(keys).any():
        raise ContractError(f"{name}: null or duplicate key")
    for key in keys:
        if frame[key].astype(str).str.strip().eq("").any():
            raise ContractError(f"{name}: empty key {key}")
    for column in non_negative:
        values = pd.to_numeric(frame[column], errors="coerce")
        if values.isna().any() or not np.isfinite(values).all() or (values < 0).any():
            raise ContractError(f"{name}: invalid {column}")
    for column in frame.select_dtypes(include="number"):
        if np.isinf(frame[column].dropna().astype(float)).any():
            raise ContractError(f"{name}: non-finite {column}")
    for column in ("Year", "RoundNumber", "season", "round_number"):
        if column in frame:
            values = pd.to_numeric(frame[column], errors="coerce")
            if values.isna().any() or (values <= 0).any() or (values % 1 != 0).any():
                raise ContractError(f"{name}: invalid {column}")
    date_column = next(
        (c for c in ("Date", "event_date", "dt_ref") if c in frame), None
    )
    if date_column:
        dates = pd.to_datetime(frame[date_column], errors="coerce")
        if dates.isna().any():
            raise ContractError(f"{name}: invalid event date")
        year_column = next((c for c in ("Year", "season") if c in frame), None)
        if year_column and not dates.dt.year.eq(frame[year_column]).all():
            raise ContractError(f"{name}: event date outside season")
    if name == "bronze/results" and not frame["Mode"].isin(["Race", "Sprint"]).all():
        raise ContractError("bronze/results: unknown session mode")
    if "result_status" in frame:
        if not frame["result_status"].isin(RESULT_STATUS).all():
            raise ContractError(f"{name}: unknown result status")
        if (
            not frame["started"].isin([True, False]).all()
            or (frame["result_status"].isin(["DNS", "DNQ"]) & frame["started"]).any()
        ):
            raise ContractError(f"{name}: inconsistent start")
        for column in ("official_grid", "official_finish"):
            values = frame[column].dropna()
            if (values <= 0).any() or (values % 1 != 0).any():
                raise ContractError(f"{name}: invalid {column}")
    if "flChampion" in frame and not frame["flChampion"].isin([0, 1]).all():
        raise ContractError(f"{name}: invalid label")


def table_reference(root, path) -> dict:
    table = DeltaTable(str(path))
    schema = table.schema().to_json()
    return {
        "path": path.relative_to(root).as_posix(),
        "version": table.version(),
        "schema_hash": hashlib.sha256(schema.encode()).hexdigest(),
        "rows": table.to_pyarrow_table().num_rows,
    }


def validate_tables(root, references: dict, year: int) -> dict:
    if set(references) != set(TABLES):
        raise ContractError("Candidate does not contain all required tables")
    frames = {}
    for name, reference in references.items():
        table = DeltaTable(str(root / reference["path"]), version=reference["version"])
        if (
            hashlib.sha256(table.schema().to_json().encode()).hexdigest()
            != reference["schema_hash"]
        ):
            raise ContractError(f"{name}: schema changed after build")
        frame = table.to_pandas()
        validate_frame(name, frame)
        if len(frame) != reference["rows"]:
            raise ContractError(f"{name}: row count changed after build")
        frames[name] = frame
    bronze = frames["bronze/results"]
    if bronze.empty:
        raise ContractError("Cannot publish an empty lake")
    dates = pd.to_datetime(bronze["Date"]).dt.normalize()
    expected = {
        (date, driver)
        for date in dates.unique()
        for driver in bronze.loc[
            (dates <= date) & dates.dt.year.eq(pd.Timestamp(date).year), "DriverId"
        ].unique()
    }
    feature_tables = [
        *(f"silver/driver_statistic_{n}" for n in WINDOWS),
        "silver/driver_all_statistic",
        "silver/tb_abt",
    ]
    for name in feature_tables:
        frame = frames[name]
        actual = set(
            zip(pd.to_datetime(frame["dt_ref"]), frame["DriverId"], strict=True)
        )
        if actual != expected:
            raise ContractError(f"{name}: incomplete or premature candidates")
    champions = frames["silver/champions"]
    if (champions["Year"] >= year).any():
        raise ContractError("Incomplete season included in champions")
    abt = frames["silver/tb_abt"]
    leaders = set(zip(champions["Year"], champions["DriverId"], strict=True))
    labels = [
        (date.year, driver) in leaders
        for date, driver in zip(
            pd.to_datetime(abt["dt_ref"]), abt["DriverId"], strict=True
        )
    ]
    if not abt["flChampion"].eq(labels).all():
        raise ContractError("ABT label does not match reconstructed champion")
    standings = frames["silver/mart_standings"]
    points = bronze.groupby(["Year", "RoundNumber", "DriverId"])["Points"].sum()
    joined = standings.sort_values(["season", "driver_id", "round_number"])
    actual_points = [
        points.get(key, 0.0)
        for key in joined[["season", "round_number", "driver_id"]].itertuples(
            index=False, name=None
        )
    ]
    if not np.allclose(joined["round_points"], actual_points, rtol=0, atol=1e-9):
        raise ContractError("Standings omit or duplicate session points")
    cumulative = joined.groupby(["season", "driver_id"])["round_points"].cumsum()
    if not np.allclose(joined["cumulative_points"], cumulative, rtol=0, atol=1e-9):
        raise ContractError("Invalid cumulative points")
    return {
        "status": "passed",
        "tables": {name: len(frame) for name, frame in frames.items()},
    }


def content_hash(frame: pd.DataFrame) -> str:
    """Canonical session content, independent of Parquet metadata and row order."""
    frame = frame.reindex(sorted(frame.columns), axis=1)
    records = json.loads(
        frame.to_json(
            orient="records", date_format="iso", date_unit="us", double_precision=15
        )
    )
    rows = sorted(records, key=lambda row: json.dumps(row, sort_keys=True))
    return hashlib.sha256(
        json.dumps(
            {"columns": list(frame), "rows": rows}, sort_keys=True, allow_nan=False
        ).encode()
    ).hexdigest()
