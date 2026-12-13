from itertools import pairwise

import pandas as pd
import pytest

from paddock import charts, season, theme


@pytest.mark.parametrize(
    ("values", "gap", "expected"),
    [
        ([0, 0, 0], 1, [-1, 0, 1]),
        ([0, 5], 1, [0, 5]),
        ([0, 0.5, 10], 1, [-0.25, 0.75, 10]),
        ([3, 1, 2], 2, [4, 0, 2]),  # a ordem original é preservada
        ([5], 1, [5]),
    ],
)
def test_spread_separates_labels_with_minimal_shift(values, gap, expected):
    assert charts.spread(values, gap) == pytest.approx(expected)


def test_spread_keeps_minimum_gap():
    result = charts.spread([1, 1.1, 1.2, 5, 5.05], 0.5)
    ordered = sorted(result)
    assert all(b - a >= 0.5 - 1e-9 for a, b in pairwise(ordered))


def test_identity_styles_teammates_differ_by_dash_and_symbol():
    frame = pd.DataFrame(
        {
            "driver_id": ["a", "b", "c"],
            "team": ["Blue", "Blue", "Green"],
            "color": ["#111111", "#111111", "#222222"],
        }
    )
    styles = charts.identity_styles(frame)
    assert styles["a"] == ("#111111", "solid", "circle")
    assert styles["b"] == ("#111111", "dot", "diamond")
    fallback = frame.assign(color=theme.FALLBACK_COLOR)
    assert charts.identity_styles(fallback)["b"][0] == theme.SERIES[1]


def test_title_fight_has_end_label_per_driver(standings):
    frame = season.title_fight(standings[standings["season"].eq(2024)], "gap", top=None)
    figure = charts.title_fight(frame, "gap")
    assert len(figure.data) == 4
    assert sorted(annotation.text for annotation in figure.layout.annotations) == [
        "ALP",
        "BET",
        "DEL",
        "GAM",
    ]
    assert figure.layout.yaxis.autorange == "reversed"


def test_results_heatmap_splits_categories(standings, driver_round):
    matrix = season.results_matrix(
        driver_round[driver_round["season"].eq(2024)],
        standings[standings["season"].eq(2024)],
    )
    figure = charts.results_heatmap(matrix)
    assert [trace.name for trace in figure.data] == [
        "Vitória",
        "2º",
        "3º",
        "Não completou",
    ]


def test_forest_and_trajectory_render():
    table = pd.DataFrame(
        {
            "driver": ["Ana", "Bia"],
            "probability": [0.6, 0.4],
            "lower": [0.5, 0.3],
            "upper": [0.7, 0.5],
            "color": ["#3987e5", theme.FALLBACK_COLOR],
        }
    )
    forest = charts.forest(table)
    assert len(forest.data) == 3
    assert forest.data[2].text == ("\u200240,0%", "\u200260,0%")  # maior no topo
    frame = pd.DataFrame(
        {
            "driver_id": ["a", "a"],
            "driver": ["Ana", "Ana"],
            "code": ["ANA", "ANA"],
            "team": ["Blue", "Blue"],
            "color": ["#3987e5", "#3987e5"],
            "dt_ref": pd.to_datetime(["2024-03-01", "2024-03-10"]),
            "probability": [0.5, 0.6],
            "lower": [0.4, 0.5],
            "upper": [0.6, 0.7],
            "label": ["R01", "R02"],
        }
    )
    figure = charts.trajectory(frame, "2024-03-10", final="a")
    assert figure.layout.annotations[0].text == "ANA ★"
    assert len(figure.layout.shapes) == 1


def test_contributions_label_bars_and_leave_room_for_text():
    figure = charts.contributions(
        ["Vitórias", "Chegadas"],
        [0.4, -0.1],
        ["2 features", "1 feature"],
        ["+0,4", "−0,1"],
    )
    bar = figure.data[0]
    assert bar.text == ("−0,1", "+0,4")  # maior efeito no topo
    low, high = figure.layout.xaxis.range
    assert low < -0.1 and high > 0.4


def test_importance_matrix_marks_small_shares():
    matrix = pd.DataFrame(
        {5: [0.2, 0.001], 10: [0.0, 0.03]}, index=["Vitórias", "Pódios"]
    )
    text = charts.importance_matrix(matrix).data[0].text
    assert [list(row) for row in text] == [["20%", ""], ["<1%", "3%"]]
