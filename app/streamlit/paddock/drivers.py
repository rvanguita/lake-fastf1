"""Pilotos: perfil na temporada, corrida a corrida, confrontos, forma recente e carreira."""

from __future__ import annotations

import pandas as pd
from lake_contracts import WINDOWS

from paddock import season, theme

FORM_METRICS = {
    "qty_sessions": "Sessões",
    "qty_1place": "Vitórias",
    "qty_place": "Pódios",
    "qty_sessions_with_points": "Com pontos",
    "total_points": "Pontos",
    "avg_gridposition": "Grid médio",
    "avg_position": "Chegada média",
}


def profile(standings: pd.DataFrame, results: pd.DataFrame, driver_id: str) -> dict:
    """KPIs do piloto na temporada, com séries por rodada para as sparklines."""
    table = season.standings_table(standings, results)
    row = table[table["driver_id"].eq(driver_id)]
    if row.empty:
        return {}
    row = row.iloc[0]
    mine = results[results["driver_id"].eq(driver_id)]
    finished = mine[mine["result_status"].eq("FINISHED")]
    rounds = standings[standings["driver_id"].eq(driver_id)].sort_values("round_number")
    return {
        "driver": row["driver"],
        "code": row["code"],
        "team": row["team"],
        "color": row["color"],
        "rank": int(row["rank"]),
        "points": row["points"],
        "gap": row["gap"],
        "wins": int(row["wins"]),
        "podiums": int(row["podiums"]),
        "poles": int(row["poles"]),
        "dnfs": int(row["dnfs"]),
        "starts": int(mine["started"].astype(bool).sum()),
        "avg_finish": finished["official_finish"].astype(float).mean(),
        "avg_grid": mine["official_grid"].astype(float).mean(),
        "cumulative": rounds["cumulative_points"].tolist(),
        "round_points": rounds["round_points"].tolist(),
        "ranks": rounds["championship_rank"].tolist(),
    }


def race_by_race(results: pd.DataFrame, driver_id: str) -> pd.DataFrame:
    mine = results[results["driver_id"].eq(driver_id)].sort_values("round_number")
    mine = mine.assign(
        official_grid=mine["official_grid"].astype(float),
        official_finish=mine["official_finish"].astype(float),
    )
    return mine.assign(
        position=mine.apply(season.position_label, axis=1)
        if len(mine)
        else pd.Series(dtype=str)
    ).reset_index(drop=True)


def teammates(results: pd.DataFrame, driver_id: str) -> list[str]:
    """Companheiros de equipe na temporada, do mais frequente ao menos frequente."""
    mine = results[results["driver_id"].eq(driver_id)][["round_number", "team_id"]]
    others = results[results["driver_id"].ne(driver_id)][
        ["round_number", "team_id", "driver_id"]
    ]
    shared = mine.merge(others, on=["round_number", "team_id"])
    return shared["driver_id"].value_counts().index.tolist()


def head_to_head(
    results: pd.DataFrame, driver_id: str, other_id: str, *, same_team: bool = False
) -> dict:
    """Confronto nas corridas disputadas pelos dois (na mesma equipe, se `same_team`).

    "À frente na corrida" usa a ordem de resultado; "no grid" só conta corridas em que os
    dois tiveram posição de largada.
    """
    columns = ["round_number", "team_id", "result_order", "official_grid", "points"]
    left = results[results["driver_id"].eq(driver_id)][columns]
    right = results[results["driver_id"].eq(other_id)][columns]
    keys = ["round_number", "team_id"] if same_team else ["round_number"]
    if not same_team:
        right = right.drop(columns="team_id")
        left = left.drop(columns="team_id")
    pairs = left.merge(right, on=keys, suffixes=("", "_other"))
    if pairs.empty:
        return {"races": 0}
    race = pairs["result_order"] < pairs["result_order_other"]
    grid = pairs["official_grid"].astype(float)
    grid_other = pairs["official_grid_other"].astype(float)
    both = grid.notna() & grid_other.notna()
    return {
        "races": int(pairs["round_number"].nunique()),
        "race": (int(race.sum()), int((~race).sum())),
        "grid": (
            int((both & (grid < grid_other)).sum()),
            int((both & (grid > grid_other)).sum()),
        ),
        "points": (float(pairs["points"].sum()), float(pairs["points_other"].sum())),
    }


def duel_rows(duel: dict) -> pd.DataFrame:
    """Linhas do gráfico de cabo de guerra: métrica, valor do piloto, valor do outro."""
    if not duel.get("races"):
        return pd.DataFrame(columns=["metric", "mine", "other"])
    return pd.DataFrame(
        [
            ("À frente na corrida", *duel["race"]),
            ("À frente no grid", *duel["grid"]),
            ("Pontos nas mesmas corridas", *duel["points"]),
        ],
        columns=["metric", "mine", "other"],
    )


def cumulative(standings: pd.DataFrame, driver_ids: list[str]) -> pd.DataFrame:
    """Pontos acumulados por rodada de alguns pilotos (formato do gráfico de linhas)."""
    frame = standings[standings["driver_id"].isin(driver_ids)].copy()
    frame["value"] = frame["cumulative_points"]
    frame["order"] = frame["driver_id"].map({d: i for i, d in enumerate(driver_ids)})
    frame["color"] = frame["team_color"].map(theme.team_color)
    return frame.sort_values(["order", "round_number"]).reset_index(drop=True)


def recent_form(abt_row: pd.Series) -> pd.DataFrame:
    """Linha da ABT → tabela janela × métrica (sessões Race + Sprint nas últimas N rodadas)."""
    rows = []
    for window in WINDOWS:
        row = {"window": f"Últimas {window} rodadas"}
        for metric, label in FORM_METRICS.items():
            row[label] = abt_row.get(f"{metric}_{window}")
        rows.append(row)
    return pd.DataFrame(rows)


def career(standings: pd.DataFrame, results: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por temporada de um piloto (entrada já filtrada pelo piloto)."""
    columns = ["season", "team", "rank", "points", "wins", "podiums", "poles", "starts"]
    if standings.empty:
        return pd.DataFrame(columns=columns)
    last = standings.sort_values("round_number").drop_duplicates("season", keep="last")
    seasons = last.rename(
        columns={
            "team_name": "team",
            "championship_rank": "rank",
            "cumulative_points": "points",
        }
    )[["season", "team", "rank", "points"]]
    stats = (
        results.assign(
            wins=results["official_finish"].eq(1),
            podiums=results["official_finish"].le(3),
            poles=results["official_grid"].eq(1),
            starts=results["started"].astype(bool),
        )
        .groupby("season", as_index=False)[["wins", "podiums", "poles", "starts"]]
        .sum()
    )
    table = seasons.merge(stats, on="season", how="left")
    counts = ["wins", "podiums", "poles", "starts"]
    table[counts] = table[counts].fillna(0).astype(int)
    return table.sort_values("season").reset_index(drop=True)[columns]
