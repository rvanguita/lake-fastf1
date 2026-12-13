import json

import pyarrow as pa
import pytest
from deltalake import write_deltalake

from paddock import data, lake


def test_read_projects_columns_and_filters(lake_root):
    frame = lake.read(
        "silver",
        "mart_driver_round",
        columns=["season", "driver_id"],
        filters=lake.season_filter(2023),
    )
    assert list(frame.columns) == ["season", "driver_id"]
    assert set(frame["season"]) == {2023}


def test_new_version_is_seen_after_ttl(lake_root, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(lake, "_now", lambda: clock[0])
    first = lake.read("silver", "champions", columns=["Year"])
    write_deltalake(
        lake.table_path("silver", "champions"),
        pa.table({"Year": [2025]}),
        mode="overwrite",
        schema_mode="overwrite",
    )
    clock[0] = 30.0  # mesma janela: versão em cache
    assert lake.read("silver", "champions", columns=["Year"]).equals(first)
    clock[0] = 61.0  # nova janela: lê a versão 1
    assert lake.read("silver", "champions", columns=["Year"])["Year"].tolist() == [2025]
    assert lake.version("silver", "champions") == 1


def test_missing_table_raises_readable_error(lake_root):
    with pytest.raises(lake.LakeUnavailable, match="Tabela Delta indisponível"):
        lake.read("silver", "nao_existe")


def test_catalog_uses_delta_metadata(lake_root):
    assert ("bronze", "results") in lake.tables()
    assert ("silver", "tb_abt") in lake.tables()
    assert lake.release() is None  # modo legacy
    info = lake.table_info("silver", "mart_driver_round")
    assert info["available"] and info["version"] == 0
    assert info["rows"] == 12 and info["files"] >= 1 and info["operation"]
    assert info["last_write"] is not None
    assert lake.table_info("silver", "nao_existe") == {
        "layer": "silver",
        "table": "nao_existe",
        "available": False,
    }
    raw = lake.raw_inventory()
    assert raw["files"] == 1 and raw["latest"] == "2024_01_R.parquet"


def test_published_mode_pins_manifest_versions(published_root):
    path, version = lake.locate("silver", "champions")
    assert version == 0 and path.endswith("releases/r1/silver/champions")
    # Uma escrita nova na tabela do release não muda o que o Paddock lê.
    write_deltalake(
        path, pa.table({"Year": [1999]}), mode="overwrite", schema_mode="overwrite"
    )
    lake.clear_caches()
    assert lake.read("silver", "champions", columns=["Year"])["Year"].tolist() == [
        2023,
        2024,
    ]
    assert data.seasons() == [2024, 2023]
    published = lake.release()
    assert published["release_id"] == "r1" and published["quality"] == "passed"
    assert len(lake.tables()) == 11
    assert lake.raw_inventory()["files"] == 2
    assert lake.table_info("silver", "champions")["version"] == 0


def test_published_mode_without_release_is_unavailable(lake_root, monkeypatch):
    monkeypatch.setenv("LAKE_READ_MODE", "published")
    with pytest.raises(lake.LakeUnavailable, match="Release publicado indisponível"):
        lake.read("silver", "champions")


def test_invalid_manifest_is_unavailable(published_root):
    manifest = published_root / "releases" / "r1" / "manifest.json"
    body = json.loads(manifest.read_text())
    body["quality"]["status"] = "failed"
    manifest.write_text(json.dumps(body))
    with pytest.raises(lake.LakeUnavailable, match="Release publicado"):
        data.seasons()


def test_unknown_read_mode_is_unavailable(lake_root, monkeypatch):
    monkeypatch.setenv("LAKE_READ_MODE", "outro")
    with pytest.raises(lake.LakeUnavailable, match="legacy or published"):
        lake.version("silver", "champions")


def test_loaders_normalize_dates_and_filter(lake_root):
    sessions = data.sessions(2024)
    assert set(sessions["Year"]) == {2024}
    assert {"Status", "Time", "EventName"} <= set(sessions.columns)
    abt = data.abt(2024, ["qty_1place_r_20"], driver_id="b")
    assert set(abt["DriverId"]) == {"b"} and len(abt) == 4
    assert str(abt["dt_ref"].dtype).startswith("datetime64")
    assert data.last_event().strftime("%d/%m/%Y") == "20/03/2024"
    standings, results = data.career("a")
    assert sorted(standings["season"].unique()) == [2023, 2024]
    assert len(results) == 4


def test_blank_team_colors_come_from_bronze_by_team_id(lake_root):
    frame = data.standings(2024).assign(team_color="", team_name="Outro nome")
    filled = data._with_team_colors(frame, 2024)
    assert set(filled.loc[filled["team_id"].eq("blue"), "team_color"]) == {"3671C6"}
    assert set(filled.loc[filled["team_id"].eq("green"), "team_color"]) == {"00D7B6"}


def test_team_names_are_unified_per_season(lake_root):
    path = lake_root / "silver" / "mart_standings"
    frame = lake.read("silver", "mart_standings")
    renamed = frame["driver_id"].eq("b") & frame["round_number"].eq(1)
    frame.loc[renamed, "team_name"] = "Blue Racing"
    write_deltalake(
        str(path), pa.Table.from_pandas(frame, preserve_index=False), mode="overwrite"
    )
    results_path = lake_root / "silver" / "mart_driver_round"
    results = lake.read("silver", "mart_driver_round")
    results.loc[results["driver_id"].eq("b"), "team_name"] = "Blue Racing"
    write_deltalake(
        str(results_path),
        pa.Table.from_pandas(results, preserve_index=False),
        mode="overwrite",
    )
    lake.clear_caches()
    for loaded in (data.standings(2024), data.race_results(2024)):
        names = loaded.groupby("team_id")["team_name"].unique()
        assert names.map(list).to_dict() == {"blue": ["Blue"], "green": ["Green"]}
