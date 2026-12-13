import pandas as pd
import pytest

from paddock import features, quality


@pytest.mark.parametrize(
    ("name", "label", "family"),
    [
        ("qty_1place_r_20", "Vitórias em corridas · últimas 20 rodadas", "Vitórias"),
        (
            "qty_gridpos5_S_10",
            "Largadas no top 5 em sprints · últimas 10 rodadas",
            "Classificação",
        ),
        ("total_points_5", "Pontos · últimas 5 rodadas", "Pontos"),
        (
            "avg_overtake_s_50",
            "Posições ganhas (média) em sprints · últimas 50 rodadas",
            "Ultrapassagens",
        ),
        ("qty_seasons_40", "Temporadas · últimas 40 rodadas", "Experiência"),
        ("mystery", "mystery", features.OTHER),
    ],
)
def test_feature_labels_use_rounds(name, label, family):
    assert features.label(name) == label
    assert features.family(name) == family
    assert "sessões ·" not in features.label(name)


def test_group_and_importance_tables():
    contributions = pd.DataFrame(
        {
            "feature": ["qty_1place_r_20", "qty_poli_win_5", "avg_position_5"],
            "contribution": [0.2, 0.1, -0.4],
        }
    )
    grouped = features.group(contributions, "contribution")
    assert grouped["family"].tolist() == [
        "Chegadas",
        "Vitórias",
    ]  # maior |efeito| primeiro
    assert grouped["contribution"].tolist() == pytest.approx([-0.4, 0.3])
    assert grouped["features"].tolist() == [1, 2]
    importances = pd.Series({"qty_1place_r_20": 3.0, "total_points_5": 1.0})
    shares = features.importance_shares(importances)
    assert shares.set_index("family")["share"].to_dict() == {
        "Vitórias": 0.75,
        "Pontos": 0.25,
    }
    matrix = features.importance_matrix(importances)
    assert matrix.loc["Vitórias", 20] == 0.75 and matrix.loc["Pontos", 5] == 0.25
    assert list(matrix.columns) == [5, 10, 20, 40, 50]
    top = features.top_importances(importances, n=1)
    assert top["label"].tolist() == ["Vitórias em corridas · últimas 20 rodadas"]


def test_quality_checks_accept_dnq_and_nc(standings, driver_round, abt):
    rounds = driver_round.copy()
    rounds.loc[0, "result_status"] = "NC"
    rounds.loc[1, ["result_status", "started"]] = ["DNQ", False]
    champions = pd.DataFrame({"Year": [2023, 2024]})
    checks = quality.checks(standings, rounds, abt[["dt_ref", "DriverId"]], champions)
    assert checks["status"].eq("ok").all(), checks
    rounds.loc[1, "started"] = True  # DNQ não pode largar
    rounds.loc[2, "result_status"] = "XYZ"
    failed = quality.checks(standings, rounds, abt[["dt_ref", "DriverId"]], champions)
    assert failed.loc[failed["status"].eq("falha"), "check"].tolist() == [
        "Status no domínio",
        "DNS/DNQ não largam",
    ]


def test_coverage_counts_races_and_sprints(bronze):
    table = quality.coverage(bronze[["Year", "Mode", "RoundNumber"]], current=2026)
    assert table.set_index("season")[["races", "sprints", "status"]].to_dict(
        "index"
    ) == {
        2023: {"races": 1, "sprints": 0, "status": "parcial"},
        2024: {"races": 3, "sprints": 1, "status": "completa"},
    }
    assert quality.coverage(bronze[["Year", "Mode", "RoundNumber"]], current=2024)[
        "status"
    ].tolist() == ["parcial", "em andamento"]
    info = quality.season_coverage(table, 2023)
    assert info["races"] == 1 and info["median"] == 2.0
    assert quality.season_coverage(table, 1999) is None


def test_catalog_marks_stale_and_legacy_tables():
    infos = [
        {
            "layer": "bronze",
            "table": "results",
            "available": True,
            "version": 3,
            "last_write": pd.Timestamp("2024-03-21", tz="UTC"),
        },
        {
            "layer": "silver",
            "table": "tb_abt",
            "available": True,
            "version": 1,
            "last_write": pd.Timestamp("2024-03-20", tz="UTC"),
        },
        {
            "layer": "silver",
            "table": "driver_statistic_life",
            "available": True,
            "version": 0,
            "last_write": pd.Timestamp("2024-03-22", tz="UTC"),
        },
        {"layer": "silver", "table": "fora", "available": False},
    ]
    catalog = quality.catalog(infos).set_index("table")
    assert catalog["state"].to_dict() == {
        "results": "atualizada",
        "driver_statistic_life": "legada",
        "tb_abt": "desatualizada",
    }
    fresh = quality.freshness(catalog.reset_index())
    assert fresh["stale"] == 1 and fresh["bronze_version"] == 3
