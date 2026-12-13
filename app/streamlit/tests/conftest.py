"""Mini-lake Delta coerente para os testes (sem Spark, API ou dados reais).

Temporada 2024, três rodadas, equipes Blue (a, b) e Green (c, d):
- R1 (01/03): a vence largando em 2º; b 2º saindo da pole (+2,5 s); c abandona (motor).
- R2 (sprint 09/03: b 8, a 7; corrida 10/03): b vence da pole; a 2º; c 3º; d estreia e
  não larga (DNS).
- R3 (20/03): a vence da pole; c 2º uma volta atrás ("Lapped") saindo de 4º; b abandona
  (colisão).
Final: a 75, b 51, c 33, d 0. Em 2023, uma rodada: b 25, a 18 (cobertura parcial).

A ABT tem datas 01/03, 09/03 (sprint), 10/03 e 20/03 com os quatro pilotos; d aparece antes
da estreia e deve ficar fora dos candidatos até 10/03. A API simulada dá a cada piloto uma
chance proporcional a `qty_1place_r_20 + 1` (valores em ABT_SIGNAL).
"""

import json
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pytest
from deltalake import write_deltalake
from lake_contracts import TABLES, WINDOWS

from paddock import api, drivers, lake

DRIVERS = {
    "a": ("Ana Alpha", "ALP", "blue", "Blue", "3671C6"),
    "b": ("Bruno Beta", "BET", "blue", "Blue", "3671C6"),
    "c": ("Carla Gamma", "GAM", "green", "Green", "00D7B6"),
    "d": ("Davi Delta", "DEL", "green", "Green", "00D7B6"),
}
EVENTS = {
    (2023, 1): (date(2023, 3, 5), "GP Zero"),
    (2024, 1): (date(2024, 3, 1), "GP Um"),
    (2024, 2): (date(2024, 3, 10), "GP Dois"),
    (2024, 3): (date(2024, 3, 20), "GP Três"),
}
SPRINT_DATE = date(2024, 3, 9)
# season, round, driver, points, order, grid, finish, status, started, Status, Time, Laps
RACES = [
    (2023, 1, "b", 25.0, 1, 1, 1, "FINISHED", True, "Finished", 5000.0, 50),
    (2023, 1, "a", 18.0, 2, 2, 2, "FINISHED", True, "Finished", 3.0, 50),
    (2024, 1, "a", 25.0, 1, 2, 1, "FINISHED", True, "Finished", 5400.0, 58),
    (2024, 1, "b", 18.0, 2, 1, 2, "FINISHED", True, "Finished", 2.5, 58),
    (2024, 1, "c", 0.0, 3, 3, None, "DNF", True, "Engine", None, 20),
    (2024, 2, "b", 25.0, 1, 1, 1, "FINISHED", True, "Finished", 5300.0, 57),
    (2024, 2, "a", 18.0, 2, 3, 2, "FINISHED", True, "Finished", 1.234, 57),
    (2024, 2, "c", 15.0, 3, 2, 3, "FINISHED", True, "Finished", 10.5, 57),
    (2024, 2, "d", 0.0, 4, None, None, "DNS", False, "Did not start", None, 0),
    (2024, 3, "a", 25.0, 1, 1, 1, "FINISHED", True, "Finished", 5500.0, 58),
    (2024, 3, "c", 18.0, 2, 4, 2, "FINISHED", True, "Lapped", 25.0, 57),
    (2024, 3, "b", 0.0, 3, 2, None, "DNF", True, "Collision", None, 30),
]
SPRINTS = [(2024, 2, "b", 8.0, 1800.0, 19), (2024, 2, "a", 7.0, 0.8, 19)]
ABT_DATES = [date(2024, 3, 1), SPRINT_DATE, date(2024, 3, 10), date(2024, 3, 20)]
# qty_1place_r_20 por data (a, b, c, d): a API simulada usa (valor + 1) / soma.
ABT_SIGNAL = {
    date(2024, 3, 1): (3, 2, 1, 0),
    SPRINT_DATE: (2, 3, 1, 0),
    date(2024, 3, 10): (3, 4, 2, 0),
    date(2024, 3, 20): (5, 2, 2, 0),
}
FEATURES = ["qty_1place_r_20", "total_points_20", "avg_position_5"]


def _driver_columns(driver_id: str) -> dict:
    name, code, team_id, team, color = DRIVERS[driver_id]
    return {
        "driver_id": driver_id,
        "driver_name": name,
        "abbreviation": code,
        "team_id": team_id,
        "team_name": team,
        "team_color": color,
    }


def build_driver_round() -> pd.DataFrame:
    rows = []
    for (
        season,
        number,
        driver,
        points,
        order,
        grid,
        finish,
        status,
        started,
        *_,
    ) in RACES:
        event_date, event = EVENTS[(season, number)]
        rows.append(
            {
                "season": season,
                "round_number": number,
                "event_date": event_date,
                "event_name": event,
                **_driver_columns(driver),
                "points": points,
                "result_order": order,
                "official_grid": grid,
                "official_finish": finish,
                "result_status": status,
                "started": started,
            }
        )
    frame = pd.DataFrame(rows)
    frame["official_grid"] = frame["official_grid"].astype("Int32")
    frame["official_finish"] = frame["official_finish"].astype("Int32")
    return frame


def build_standings() -> pd.DataFrame:
    points: dict[tuple, float] = {}
    for season, number, driver, value, *_ in RACES:
        points[(season, number, driver)] = (
            points.get((season, number, driver), 0) + value
        )
    for season, number, driver, value, *_ in SPRINTS:
        points[(season, number, driver)] += value
    rows = []
    for season in (2023, 2024):
        rounds = sorted(n for s, n in EVENTS if s == season)
        debut: dict[str, int] = {}
        for s, n, driver, *_ in RACES:
            if s == season:
                debut[driver] = min(debut.get(driver, n), n)
        cumulative = dict.fromkeys(debut, 0.0)
        for number in rounds:
            present = [d for d in debut if debut[d] <= number]
            for driver in present:
                cumulative[driver] += points.get((season, number, driver), 0.0)
            ranking = pd.Series({d: cumulative[d] for d in present}).rank(
                method="min", ascending=False
            )
            event_date, event = EVENTS[(season, number)]
            for driver in present:
                rows.append(
                    {
                        "season": season,
                        **_driver_columns(driver),
                        "round_number": number,
                        "event_date": event_date,
                        "event_name": event,
                        "round_points": points.get((season, number, driver), 0.0),
                        "cumulative_points": cumulative[driver],
                        "championship_rank": int(ranking[driver]),
                    }
                )
    return pd.DataFrame(rows)


def build_bronze() -> pd.DataFrame:
    sessions = [
        (season, number, driver, points, "Race", source, time, laps)
        for season, number, driver, points, *_, source, time, laps in RACES
    ] + [
        (season, number, driver, points, "Sprint", "Finished", time, laps)
        for season, number, driver, points, time, laps in SPRINTS
    ]
    rows = []
    for season, number, driver, points, mode, source, time, laps in sessions:
        name, _, team_id, team, color = DRIVERS[driver]
        event_date, event = EVENTS[(season, number)]
        when = SPRINT_DATE if mode == "Sprint" else event_date
        rows.append(
            {
                "Year": season,
                "RoundNumber": number,
                "Mode": mode,
                "Date": datetime.combine(when, datetime.min.time()),
                "EventName": event,
                "DriverId": driver,
                "FullName": name,
                "DriverNumber": str(ord(driver) - 96),
                "HeadshotUrl": "",
                "CountryCode": "BRA",
                "TeamId": team_id,
                "TeamName": team,
                "TeamColor": color,
                "Points": points,
                "Status": source,
                "Time": time,
                "Laps": float(laps),
            }
        )
    return pd.DataFrame(rows)


def build_abt() -> pd.DataFrame:
    rows = []
    for dt_ref in ABT_DATES:
        for index, driver in enumerate("abcd"):
            row = {"dt_ref": dt_ref, "DriverId": driver, "flChampion": 0}
            for metric in drivers.FORM_METRICS:
                for window in WINDOWS:
                    row[f"{metric}_{window}"] = float(window - index)
            row["qty_1place_r_20"] = float(ABT_SIGNAL[dt_ref][index])
            rows.append(row)
    return pd.DataFrame(rows)


def build_champions() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Year": [2023, 2024],
            "DriverId": ["b", "a"],
            "total_points": [25.0, 75.0],
            "wins": [1, 2],
            "second_places": [0, 1],
            "third_places": [0, 0],
            "rank_driver": [1, 1],
        }
    )


BUILDERS = {
    "bronze/results": build_bronze,
    "silver/mart_standings": build_standings,
    "silver/mart_driver_round": build_driver_round,
    "silver/champions": build_champions,
    "silver/tb_abt": build_abt,
}


def _write(path: Path, frame: pd.DataFrame) -> None:
    write_deltalake(str(path), pa.Table.from_pandas(frame, preserve_index=False))


def write_lake(root: Path) -> Path:
    for name, build in BUILDERS.items():
        _write(root / name, build())
    raw = root / "raw" / "results"
    raw.mkdir(parents=True)
    build_bronze().head(2).to_parquet(raw / "2024_01_R.parquet")
    return root


def write_release(root: Path, release_id: str = "r1") -> Path:
    """Release publicado válido para `lake_contracts`: as 11 tabelas, manifesto e ponteiro."""
    tables = {}
    for name in TABLES:
        relative = f"releases/{release_id}/{name}"
        build = BUILDERS.get(
            name, lambda: pd.DataFrame({"DriverId": ["a"], "value": [1.0]})
        )
        _write(root / relative, build())
        tables[name] = {"path": relative, "version": 0}
    directory = root / "releases" / release_id
    manifest = {
        "schema_version": 1,
        "release_id": release_id,
        "tables": tables,
        "quality": {"status": "passed"},
        "created_at": "2024-03-21T00:00:00+00:00",
        "code_revision": "abc1234",
        "mode": "incremental",
        "reference_year": 2024,
        "inventory": {
            "2024_01_R": {"hash": "h1", "rows": 3, "year": 2024},
            "2024_02_S": {"hash": "h2", "rows": 2, "year": 2024},
        },
    }
    (directory / "manifest.json").write_text(json.dumps(manifest))
    (directory / "published.json").write_text(
        json.dumps({"published_at": "2024-03-21"})
    )
    (root / "current.json").write_text(json.dumps({"release_id": release_id}))
    return root


def clear_caches() -> None:
    lake.clear_caches()
    api.clear_caches()


@pytest.fixture(autouse=True)
def _isolated_caches(monkeypatch):
    monkeypatch.delenv("LAKE_READ_MODE", raising=False)
    clear_caches()
    yield
    clear_caches()


@pytest.fixture
def lake_root(tmp_path, monkeypatch):
    root = write_lake(tmp_path / "data")
    monkeypatch.setenv("LAKE_ROOT", str(root))
    return root


@pytest.fixture
def published_root(tmp_path, monkeypatch):
    root = write_release(tmp_path / "published")
    monkeypatch.setenv("LAKE_ROOT", str(root))
    monkeypatch.setenv("LAKE_READ_MODE", "published")
    return root


@pytest.fixture
def standings():
    return build_standings()


@pytest.fixture
def driver_round():
    return build_driver_round()


@pytest.fixture
def bronze():
    return build_bronze()


@pytest.fixture
def abt():
    return build_abt()
