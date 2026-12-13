"""Nomes das features da ABT em linguagem de leitor: família, modo e janela.

`qty_1place_r_20` = vitórias em corridas nas últimas 20 **rodadas** distintas (a SQL conta
rodadas, não sessões; Race e Sprint da mesma rodada caem na mesma janela).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd
from lake_contracts import WINDOWS

FAMILIES = (
    "Vitórias",
    "Pódios",
    "Pontos",
    "Classificação",
    "Chegadas",
    "Ultrapassagens",
    "Experiência",
)
OTHER = "Outras"
# base → (rótulo, família)
BASES = {
    "qty_1place": ("Vitórias", "Vitórias"),
    "qty_poli_win": ("Vitórias saindo da pole", "Vitórias"),
    "qty_2place": ("Segundos lugares", "Pódios"),
    "qty_3place": ("Terceiros lugares", "Pódios"),
    "qty_place": ("Pódios", "Pódios"),
    "total_points": ("Pontos", "Pontos"),
    "qty_sessions_with_points": ("Sessões com pontos", "Pontos"),
    "qty_gridposition_1": ("Poles", "Classificação"),
    "avg_gridposition": ("Grid médio", "Classificação"),
    "qty_gridpos5": ("Largadas no top 5", "Classificação"),
    "avg_position": ("Chegada média", "Chegadas"),
    "qty_pos5": ("Chegadas no top 5", "Chegadas"),
    "qty_sessions_finished": ("Sessões concluídas", "Chegadas"),
    "qty_sessions_with_overtake": ("Sessões ganhando posições", "Ultrapassagens"),
    "avg_overtake": ("Posições ganhas (média)", "Ultrapassagens"),
    "qty_seasons": ("Temporadas", "Experiência"),
    "qty_sessions": ("Sessões", "Experiência"),
}
_PATTERN = re.compile(r"^(?P<base>[a-z_0-9]+?)(?:_(?P<mode>[rsS]))?_(?P<window>\d+)$")


@dataclass(frozen=True)
class Feature:
    name: str
    base: str
    mode: str  # "", "r" (corridas) ou "s" (sprints)
    window: int
    label: str
    family: str


def parse(name: str) -> Feature | None:
    match = _PATTERN.match(str(name))
    if not match or match["base"] not in BASES:
        return None
    text, family = BASES[match["base"]]
    mode = (match["mode"] or "").lower()
    if mode == "r":
        text += " em corridas"
    elif mode == "s":
        text += " em sprints"
    window = int(match["window"])
    return Feature(
        name=str(name),
        base=match["base"],
        mode=mode,
        window=window,
        label=f"{text} · últimas {window} rodadas",
        family=family,
    )


def label(name: str) -> str:
    """`qty_1place_r_20` → "Vitórias em corridas · últimas 20 rodadas"."""
    feature = parse(name)
    return feature.label if feature else str(name)


def family(name: str) -> str:
    feature = parse(name)
    return feature.family if feature else OTHER


def window(name: str) -> int | None:
    feature = parse(name)
    return feature.window if feature else None


def group(frame: pd.DataFrame, value: str) -> pd.DataFrame:
    """Soma `value` por família (para SHAP: efeito líquido de cada família)."""
    if frame.empty:
        return pd.DataFrame(columns=["family", value, "features"])
    grouped = (
        frame.assign(family=frame["feature"].map(family))
        .groupby("family", as_index=False)
        .agg(**{value: (value, "sum"), "features": ("feature", "count")})
    )
    return grouped.reindex(
        grouped[value].abs().sort_values(ascending=False).index
    ).reset_index(drop=True)


def importance_shares(importances: pd.Series) -> pd.DataFrame:
    """Importância global (soma 1) por família, em ordem decrescente."""
    if importances.empty or importances.sum() <= 0:
        return pd.DataFrame(columns=["family", "share"])
    shares = importances / importances.sum()
    table = (
        shares.groupby(shares.index.map(family))
        .sum()
        .rename_axis("family")
        .reset_index(name="share")
    )
    return table.sort_values("share", ascending=False).reset_index(drop=True)


def importance_matrix(importances: pd.Series) -> pd.DataFrame:
    """Família × janela (5…50 rodadas) com a fração da importância total."""
    if importances.empty or importances.sum() <= 0:
        return pd.DataFrame(index=list(FAMILIES), columns=list(WINDOWS), dtype=float)
    shares = importances / importances.sum()
    frame = pd.DataFrame(
        {
            "family": shares.index.map(family),
            "window": shares.index.map(window),
            "share": shares.to_numpy(),
        }
    ).dropna(subset=["window"])
    matrix = frame.pivot_table(
        index="family", columns="window", values="share", aggfunc="sum", fill_value=0.0
    )
    rows = [name for name in (*FAMILIES, OTHER) if name in matrix.index]
    return matrix.reindex(index=rows, columns=list(WINDOWS), fill_value=0.0)


def top_importances(importances: pd.Series, n: int = 12) -> pd.DataFrame:
    if importances.empty or importances.sum() <= 0:
        return pd.DataFrame(columns=["feature", "importance", "label"])
    top = (
        (importances / importances.sum())
        .sort_values(ascending=False)
        .head(n)
        .rename("importance")
        .rename_axis("feature")
        .reset_index()
    )
    top["label"] = top["feature"].map(label)
    return top
