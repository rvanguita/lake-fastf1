from datetime import date

import pandas as pd
import pytest
from conftest import ABT_SIGNAL, SPRINT_DATE

from paddock import forecast, season


def _predict(candidates):
    """Mesma regra da API simulada nos testes de página: (sinal + 1) / soma por data."""
    out = {}
    for _, group in candidates.groupby("prediction_group"):
        weights = group["qty_1place_r_20"] + 1
        for identifier, weight in zip(
            group["id"], weights / weights.sum(), strict=True
        ):
            out[identifier] = {
                "probability": weight,
                "lower": weight * 0.8,
                "upper": weight,
            }
    return out


@pytest.fixture
def setup(standings, driver_round, bronze, abt):
    sessions = bronze[bronze["Year"].eq(2024)]
    candidates = forecast.candidates(abt, forecast.debuts(sessions))
    frame = forecast.forecast_frame(_predict(candidates), candidates)
    roster = season.standings_table(
        standings[standings["season"].eq(2024)],
        driver_round[driver_round["season"].eq(2024)],
    )
    return sessions, candidates, frame, roster


def test_candidates_exclude_drivers_before_debut(setup):
    _, candidates, _, _ = setup
    per_date = candidates.groupby("prediction_group")["DriverId"].agg("".join)
    assert per_date.to_dict() == {
        "2024-03-01": "abc",
        "2024-03-09": "abc",
        "2024-03-10": "abcd",
        "2024-03-20": "abcd",
    }
    assert candidates["id"].iloc[0] == "2024-03-01:a"


def test_snapshot_labels_are_unique_and_mark_sprints(setup):
    sessions, _, frame, _ = setup
    labels = forecast.snapshot_labels(sessions, frame["dt_ref"].unique())
    assert labels.tolist() == [
        "R01 · GP Um",
        "R02 · GP Dois · sprint",
        "R02 · GP Dois",
        "R03 · GP Três",
    ]
    assert labels.is_unique


def test_snapshot_labels_disambiguate_collisions():
    sessions = pd.DataFrame(
        {
            "Date": pd.to_datetime(["2024-03-01", "2024-03-02"]),
            "RoundNumber": [1, 1],
            "EventName": ["GP Um", "GP Um"],
            "Mode": ["Race", "Race"],
        }
    )
    labels = forecast.snapshot_labels(
        sessions, pd.to_datetime(["2024-03-01", "2024-03-02"])
    )
    assert labels.tolist() == ["R01 · GP Um · 01/03", "R01 · GP Um · 02/03"]


def test_points_at_counts_sessions_up_to_the_date(bronze):
    sessions = bronze[bronze["Year"].eq(2024)]
    assert forecast.points_at(sessions, SPRINT_DATE).to_dict() == {
        "a": 32.0,
        "b": 26.0,
        "c": 0.0,
    }
    assert forecast.points_at(sessions, date(2024, 3, 20))["a"] == 75.0


def test_odds_table_compares_points_and_chance(setup):
    sessions, _, frame, roster = setup
    sprint = forecast.odds_table(frame, pd.Timestamp(SPRINT_DATE), sessions, roster)
    assert sprint["driver_id"].tolist() == ["b", "a", "c"]  # b favorito, a líder
    assert sprint.loc[0, "probability"] == pytest.approx(4 / 9)
    assert sprint.set_index("driver_id")["points_rank"].to_dict() == {
        "b": 2,
        "a": 1,
        "c": 3,
    }
    final = forecast.odds_table(frame, pd.Timestamp("2024-03-20"), sessions, roster)
    deltas = final.set_index("driver_id")["delta_pp"]
    assert deltas["a"] == pytest.approx((6 / 13 - 4 / 13) * 100)
    assert deltas["b"] == pytest.approx((3 / 13 - 5 / 13) * 100)
    assert final.loc[0, "gap"] == 0.0 and final.loc[0, "driver"] == "Ana Alpha"
    first = forecast.odds_table(frame, pd.Timestamp("2024-03-01"), sessions, roster)
    assert first["delta_pp"].isna().all()


def test_effective_contenders_and_movers(setup):
    sessions, _, frame, roster = setup
    assert forecast.effective_contenders(pd.Series([1.0])) == 1.0
    assert forecast.effective_contenders(pd.Series([0.5, 0.5])) == 2.0
    table = forecast.odds_table(frame, pd.Timestamp("2024-03-20"), sessions, roster)
    moved = forecast.movers(table, n=2)
    assert moved["driver_id"].tolist() == ["b", "a"]  # maior queda primeiro


@pytest.mark.parametrize(
    ("season_year", "trained", "kind"),
    [
        (2026, 2025, "out"),  # temporada corrente: sempre fora do treino
        (2024, 2023, "out"),
        (2024, 2024, "in"),
        (2024, None, "unknown"),
        (2024, True, "unknown"),
    ],
)
def test_sample_status(season_year, trained, kind):
    assert forecast.sample_status(season_year, trained, current_year=2026).kind == kind


def test_insights_explain_divergence_and_contenders(setup):
    sessions, _, frame, roster = setup
    table = forecast.odds_table(frame, pd.Timestamp(SPRINT_DATE), sessions, roster)
    lines = forecast.insights(table, "R01 · GP Um")
    assert lines[0].startswith("**Bruno Beta** é o favorito, com 44,4% de chance")
    assert "Ana Alpha lidera em pontos (32)" in lines[1]
    assert "forma" in lines[1]
    assert lines[2].startswith("Maior alta desde R01 · GP Um: Bruno Beta, +11,1 pp")
    assert lines[3].startswith("Na prática, cerca de 2,8 pilotos")


def test_trajectories_and_final_leader(setup, standings):
    _, _, frame, roster = setup
    labels = pd.Series({pd.Timestamp(day): str(day) for day in ABT_SIGNAL})
    lines = forecast.trajectories(frame, ["c", "a"], roster, labels)
    assert lines["driver_id"].unique().tolist() == ["c", "a"]
    assert lines["label"].notna().all()
    assert forecast.final_leader(standings[standings["season"].eq(2024)]) == "a"


def test_explanation_frame_labels_and_medians(setup):
    _, candidates, _, _ = setup
    field = candidates[candidates["dt_ref"].eq(pd.Timestamp("2024-03-20"))]
    result = {
        "base_value": 0.1,
        "contributions": [
            {"feature": "qty_1place_r_20", "value": 5.0, "contribution": 0.2},
            {"feature": "avg_position_5", "value": -10000, "contribution": -0.1},
        ],
    }
    frame = forecast.explanation_frame(result, field)
    assert frame["label"].tolist()[0] == "Vitórias em corridas · últimas 20 rodadas"
    assert frame["family"].tolist() == ["Vitórias", "Chegadas"]
    assert frame["median"].tolist()[0] == 2.0
    assert pd.isna(frame["value"].iloc[1])  # preenchimento -10000 vira ausente
