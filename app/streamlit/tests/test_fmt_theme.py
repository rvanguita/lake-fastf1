import tomllib
from pathlib import Path

import pytest

from paddock import fmt, theme

CONFIG = Path(__file__).resolve().parents[1] / ".streamlit" / "config.toml"


def test_theme_tokens_mirror_streamlit_config():
    config = tomllib.loads(CONFIG.read_text())["theme"]
    assert config["base"] == "dark"
    assert config["primaryColor"] == theme.ACCENT
    assert config["backgroundColor"] == theme.BACKGROUND
    assert config["secondaryBackgroundColor"] == theme.SURFACE
    assert config["textColor"] == theme.INK
    assert config["borderColor"] == theme.BORDER
    assert config["chartCategoricalColors"] == theme.SERIES


def test_team_color_reaches_contrast_and_falls_back():
    assert theme.team_color("3671C6") == "#3671C6"  # já tem 3:1 de contraste
    assert theme.team_color("000080") != "#000080"  # azul-marinho é clareado
    assert theme.team_color("FFFFFF") == "#FFFFFF"
    assert theme.team_color(None) == theme.FALLBACK_COLOR
    assert theme.team_color("nada") == theme.FALLBACK_COLOR


def test_line_dashes_mark_second_teammate():
    dashes = theme.line_dashes([("a", "Blue"), ("b", "Blue"), ("c", "Green")])
    assert dashes == {"a": "solid", "b": "dot", "c": "solid"}


@pytest.mark.parametrize(
    ("function", "value", "expected"),
    [
        (fmt.number, 1234567.891, "1.234.568"),
        (fmt.points, 12.5, "12,5"),
        (fmt.points, 437.0, "437"),
        (fmt.compact, 4.0, "4"),
        (fmt.compact, 2.54, "2,5"),
        (fmt.percent, 0.388, "38,8%"),
        (fmt.pp, 6.24, "+6,2 pp"),
        (fmt.pp, -8.6, "−8,6 pp"),
        (fmt.pp, 0.01, "0,0 pp"),
        (fmt.pp, -0.04, "0,0 pp"),
        (fmt.percent, -0.00001, "0,0%"),
        (fmt.signed_number, 0.4371, "+0,437"),
        (fmt.signed_number, -0.0149, "−0,015"),
        (fmt.signed, 3, "+3"),
        (fmt.signed, -2, "−2"),
        (fmt.seconds, 13.773, "13,8 s"),
        (fmt.seconds, 75.3, "1:15,3"),
        (fmt.duration, 6052.554, "1:40:53"),
        (fmt.rank_change, 2, "▲ 2"),
        (fmt.rank_change, -1, "▼ 1"),
        (fmt.rank_change, 0, "–"),
        (fmt.ordinal, 3, "3º"),
        (fmt.event_short, "Miami Grand Prix", "Miami"),
        (fmt.short_name, "Andrea Kimi Antonelli", "A. Antonelli"),
        (fmt.short_name, "Pedro de la Rosa", "P. de la Rosa"),
        (fmt.short_name, "Nelson Piquet Jr.", "N. Piquet Jr."),
        (fmt.number, None, "—"),
        (fmt.day, None, "—"),
    ],
)
def test_formatting(function, value, expected):
    assert function(value) == expected


def test_count_agrees_with_quantity():
    assert fmt.count(1, "corrida", "corridas") == "1 corrida"
    assert fmt.count(0, "sprint", "sprints") == "0 sprints"
    assert fmt.count(1200, "linha", "linhas") == "1.200 linhas"


def test_round_label():
    assert fmt.round_label(5, "Miami Grand Prix") == "R05 · Miami"
