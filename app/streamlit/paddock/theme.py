"""Tokens visuais do Paddock e cores de equipe.

Os tokens espelham `.streamlit/config.toml` (um teste garante que continuam iguais): o tema
nativo cuida de widgets e tabelas, e o template Plotly de `charts` usa os mesmos valores.
"""

from __future__ import annotations

import re

BACKGROUND = "#0d0d0d"
SURFACE = "#1a1a19"
SURFACE_RAISED = "#262624"
BORDER = "#2c2c2a"
INK = "#f2f1ec"
INK_2 = "#c3c2b7"
MUTED = "#8a8a84"
GRID = "#2c2c2a"
AXIS = "#3a3a37"
ACCENT = "#3987e5"
POSITIVE = "#199e70"
NEGATIVE = "#d95926"
WARNING = "#fab219"
FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
# Paleta categórica escura validada (CVD e contraste 3:1) contra SURFACE; ordem fixa.
SERIES = [
    "#3987e5",
    "#d95926",
    "#199e70",
    "#c98500",
    "#d55181",
    "#008300",
    "#9085e9",
    "#e66767",
]
# Pódio no mapa de resultados.
GOLD, SILVER, BRONZE = "#e3b341", "#b9bdc4", "#c27c48"
FALLBACK_COLOR = MUTED
_SURFACE_LUMINANCE = 0.0103  # luminância relativa de SURFACE

CSS = f"""<style>
[data-testid="stMainBlockContainer"] {{ padding-top: 4.5rem; }}
.st-key-topbar {{
    border-bottom: 1px solid {BORDER}; padding-bottom: .6rem; margin-bottom: .4rem;
}}
[data-testid="stMetricValue"], [data-testid="stMetricValue"] > div {{
    white-space: normal !important; overflow-wrap: anywhere; text-overflow: clip !important;
    font-variant-numeric: tabular-nums;
}}
[data-testid="stMetricLabel"] p {{ white-space: normal; }}
[data-testid="stIconMaterial"], .material-symbols-rounded,
span[role="img"][style*="Material Symbols"] {{
    font-variation-settings: "FILL" 1, "wght" 500, "GRAD" 0, "opsz" 24 !important;
}}
.paddock-chip {{
    display: inline-block; width: .7rem; height: .7rem; border-radius: 2px;
    margin-right: .4rem; vertical-align: baseline;
}}
.paddock-podium {{ font-size: .8rem; color: {MUTED}; text-transform: uppercase; }}
</style>"""


def _luminance(rgb: tuple[float, ...]) -> float:
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def team_color(value) -> str:
    """Cor da equipe clareada até 3:1 de contraste com a superfície escura."""
    color = str(value or "").strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", color):
        return FALLBACK_COLOR
    rgb = tuple(int(color[i : i + 2], 16) / 255 for i in (0, 2, 4))
    while (_luminance(rgb) + 0.05) / (_SURFACE_LUMINANCE + 0.05) < 3:
        rgb = tuple(c + (1 - c) * 0.15 for c in rgb)
    return "#" + "".join(f"{round(c * 255):02X}" for c in rgb)


def line_dashes(driver_teams: list[tuple[str, str]]) -> dict[str, str]:
    """Companheiros dividem a cor da equipe; o segundo na ordem recebe traço pontilhado."""
    seen: set[str] = set()
    dashes = {}
    for driver_id, team in driver_teams:
        dashes[driver_id] = "dot" if team in seen else "solid"
        seen.add(team)
    return dashes


def chip(color: str) -> str:
    """Quadradinho HTML com a cor da equipe, para textos em markdown."""
    return f'<span class="paddock-chip" style="background:{color}"></span>'
