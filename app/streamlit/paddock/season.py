"""Temporada: classificação, disputa pelo título, construtores, GPs e mapa de resultados.

Pandas puro sobre `mart_standings`, `mart_driver_round` e o Bronze da temporada.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

from paddock import fmt, quality, theme

STANDINGS_COLUMNS = [
    "rank",
    "delta",
    "driver_id",
    "driver",
    "code",
    "team",
    "color",
    "points",
    "gap",
    "wins",
    "podiums",
    "poles",
    "dnfs",
    "form",
]
TITLE_FIGHT_MODES = {
    "gap": "Atrás do líder",
    "points": "Pontos acumulados",
    "rank": "Posição",
}
# Status do Bronze que significam prova concluída (inclusive com voltas de atraso).
_FINISHED = re.compile(r"^(Finished|\+\d+ Laps?|Lapped)$")
_LAPS = re.compile(r"^\+(\d+) Laps?$")
REASONS = {
    "Retired": "Abandono",
    "Engine": "Motor",
    "Collision": "Colisão",
    "Collision damage": "Dano de colisão",
    "Accident": "Acidente",
    "Spun off": "Rodada",
    "Gearbox": "Câmbio",
    "Transmission": "Transmissão",
    "Electrical": "Elétrica",
    "Electronics": "Eletrônica",
    "Suspension": "Suspensão",
    "Brakes": "Freios",
    "Hydraulics": "Hidráulica",
    "Turbo": "Turbo",
    "Clutch": "Embreagem",
    "Throttle": "Acelerador",
    "Out of fuel": "Sem combustível",
    "Fuel system": "Sistema de combustível",
    "Fuel pressure": "Pressão de combustível",
    "Power Unit": "Unidade de potência",
    "Power loss": "Perda de potência",
    "Overheating": "Superaquecimento",
    "Oil leak": "Vazamento de óleo",
    "Water leak": "Vazamento de água",
    "Wheel": "Roda",
    "Puncture": "Pneu furado",
    "Tyre": "Pneu",
    "Steering": "Direção",
    "Mechanical": "Mecânica",
    "Withdrew": "Retirou-se",
    "Disqualified": "Desclassificado",
    "Did not start": "Não largou",
    "Did not qualify": "Não se classificou",
    "Not classified": "Não classificado",
}


# Status do Bronze que não dizem o motivo (a fonte usa só "Retired" desde 2023).
GENERIC = {
    "Retired",
    "Did not start",
    "Did not qualify",
    "Disqualified",
    "Withdrew",
    "Not classified",
}


def final_round(standings: pd.DataFrame) -> pd.DataFrame:
    """Linha de cada piloto na última rodada disputada (o mart repete todos os pilotos)."""
    last = standings["round_number"].max()
    return standings[standings["round_number"].eq(last)]


def race_stats(results: pd.DataFrame) -> pd.DataFrame:
    """Vitórias, pódios, poles e abandonos por piloto (corrida principal)."""
    finish = results["official_finish"]
    return (
        results.assign(
            win=finish.eq(1),
            podium=finish.le(3),
            pole=results["official_grid"].eq(1),
            dnf=results["result_status"].eq("DNF"),
        )
        .groupby("driver_id", as_index=False)[["win", "podium", "pole", "dnf"]]
        .sum()
        .rename(
            columns={"win": "wins", "podium": "podiums", "pole": "poles", "dnf": "dnfs"}
        )
    )


def standings_table(
    standings: pd.DataFrame, results: pd.DataFrame, form_rounds: int = 5
) -> pd.DataFrame:
    """Classificação na última rodada: Δ posição, distância ao líder, estatísticas e forma."""
    if standings.empty:
        return pd.DataFrame(columns=STANDINGS_COLUMNS)
    rounds = sorted(standings["round_number"].unique())
    table = final_round(standings).rename(
        columns={
            "championship_rank": "rank",
            "driver_name": "driver",
            "abbreviation": "code",
            "team_name": "team",
            "cumulative_points": "points",
        }
    )
    if len(rounds) > 1:
        before = standings[standings["round_number"].eq(rounds[-2])]
        previous = before.set_index("driver_id")["championship_rank"]
        # Positivo = subiu posições na última rodada.
        table["delta"] = table["driver_id"].map(previous) - table["rank"]
    else:
        table["delta"] = float("nan")
    stats = race_stats(results) if len(results) else pd.DataFrame(columns=["driver_id"])
    table = table.merge(stats, on="driver_id", how="left")
    counts = ["wins", "podiums", "poles", "dnfs"]
    table[counts] = table.reindex(columns=counts).fillna(0).astype(int)
    recent = rounds[-form_rounds:]
    form = (
        standings[standings["round_number"].isin(recent)]
        .sort_values("round_number")
        .groupby("driver_id")["round_points"]
        .agg(list)
    )
    table["form"] = table["driver_id"].map(form)
    table["gap"] = table["points"].max() - table["points"]
    table["color"] = table["team_color"].map(theme.team_color)
    return table.sort_values(["rank", "driver"])[STANDINGS_COLUMNS].reset_index(
        drop=True
    )


def summary(standings: pd.DataFrame, results: pd.DataFrame) -> dict:
    table = standings_table(standings, results)
    if table.empty:
        return {}
    leader = table.iloc[0]
    second = table.iloc[1] if len(table) > 1 else None
    winners = results.loc[results["official_finish"].eq(1), "driver_id"]
    top_winner = winners.value_counts()
    last = standings.sort_values("round_number").iloc[-1]
    return {
        "leader_id": leader["driver_id"],
        "leader": leader["driver"],
        "leader_team": leader["team"],
        "leader_points": leader["points"],
        "tied": int(table["rank"].eq(1).sum()) > 1,
        "gap": leader["points"] - second["points"] if second is not None else None,
        "second": second["driver"] if second is not None else None,
        "winners": int(winners.nunique()),
        "top_winner_id": top_winner.index[0] if len(top_winner) else None,
        "top_winner_wins": int(top_winner.iloc[0]) if len(top_winner) else 0,
        "races": int(results["round_number"].nunique()),
        "rounds": int(standings["round_number"].nunique()),
        "last_event": last["event_name"],
        "last_date": pd.Timestamp(standings["event_date"].max()),
    }


def momentum(standings: pd.DataFrame, rounds: int = 3) -> pd.Series:
    """Pontos de cada piloto nas últimas `rounds` rodadas, do maior para o menor."""
    recent = sorted(standings["round_number"].unique())[-rounds:]
    window = standings[standings["round_number"].isin(recent)]
    return (
        window.groupby("driver_id")["round_points"].sum().sort_values(ascending=False)
    )


def insights(standings: pd.DataFrame, results: pd.DataFrame) -> list[str]:
    """Frases curtas da "Leitura rápida" da temporada."""
    info = summary(standings, results)
    if not info:
        return []
    names = final_round(standings).set_index("driver_id")["driver_name"]
    lines = []
    if info["tied"]:
        lines.append(
            f"Empate na liderança com {fmt.points(info['leader_points'])} pontos."
        )
    elif info["second"] is not None:
        lines.append(
            f"**{info['leader']}** lidera com {fmt.points(info['leader_points'])} pts, "
            f"{fmt.points(info['gap'])} à frente de {info['second']}."
        )
    if info["races"]:
        top = names.get(info["top_winner_id"], info["top_winner_id"])
        plural = "vitória" if info["top_winner_wins"] == 1 else "vitórias"
        lines.append(
            f"{fmt.count(info['winners'], 'vencedor', 'vencedores diferentes')} em "
            f"{fmt.count(info['races'], 'corrida', 'corridas')}; "
            f"{top} soma {info['top_winner_wins']} {plural}."
        )
    recent = momentum(standings)
    if len(recent) and info["rounds"] >= 3:
        best = recent.index[0]
        lines.append(
            f"Melhor fase recente: {names.get(best, best)}, com "
            f"{fmt.points(recent.iloc[0])} pts nas últimas 3 rodadas."
        )
    return lines


def title_fight(
    standings: pd.DataFrame, mode: str = "gap", top: int | None = 5
) -> pd.DataFrame:
    """Valor por rodada dos `top` primeiros: atrás do líder, pontos ou posição."""
    column = {"gap": "gap", "points": "cumulative_points", "rank": "championship_rank"}[
        mode
    ]
    order = final_round(standings).sort_values(["championship_rank", "driver_name"])
    leaders = order["driver_id"].tolist()
    if top is not None:
        leaders = leaders[:top]
    best = standings.groupby("round_number")["cumulative_points"].transform("max")
    frame = standings.assign(gap=best - standings["cumulative_points"])
    frame = frame[frame["driver_id"].isin(leaders)].copy()
    frame["value"] = frame[column]
    frame["order"] = frame["driver_id"].map({d: i for i, d in enumerate(leaders)})
    frame["color"] = frame["team_color"].map(theme.team_color)
    return frame.sort_values(["order", "round_number"]).reset_index(drop=True)


def constructors(sessions: pd.DataFrame) -> pd.DataFrame:
    """Pontos por equipe (Race + Sprint) somados pela equipe de cada sessão.

    Agrupa pelo id da equipe: o nome varia entre sessões da mesma temporada ("Red Bull" ×
    "Red Bull Racing"). Nome e cor exibidos são os mais recentes não vazios.
    """
    races = sessions[sessions["Mode"].isin(["Race", "Sprint"])].copy()
    if races.empty:
        return pd.DataFrame(columns=["team", "points", "color"])
    key = (
        "TeamId" if "TeamId" in races and races["TeamId"].notna().all() else "TeamName"
    )
    ordered = races.sort_values("Date")
    names = ordered.dropna(subset=["TeamName"]).drop_duplicates(key, keep="last")
    painted = ordered[ordered["TeamColor"].fillna("").astype(str).str.strip().ne("")]
    colors = painted.drop_duplicates(key, keep="last").set_index(key)["TeamColor"]
    table = races.groupby(key, as_index=False)["Points"].sum()
    table["team"] = table[key].map(names.set_index(key)["TeamName"])
    table["color"] = table[key].map(colors).map(theme.team_color)
    table = table.rename(columns={"Points": "points"})
    return table.sort_values("points", ascending=False)[["team", "points", "color"]]


def calendar(results: pd.DataFrame, sessions: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por GP: data, vencedor, pole, sprint e rótulo curto ("R05 · Miami")."""
    columns = ["round_number", "event", "date", "winner", "winner_team", "pole"]
    if results.empty:
        return pd.DataFrame(columns=[*columns, "sprint", "label"])
    events = results.groupby("round_number", as_index=False).agg(
        event=("event_name", "first"), date=("event_date", "max")
    )
    winners = results[results["official_finish"].eq(1)][
        ["round_number", "driver_name", "team_name"]
    ].rename(columns={"driver_name": "winner", "team_name": "winner_team"})
    poles = results[results["official_grid"].eq(1)][
        ["round_number", "driver_name"]
    ].rename(columns={"driver_name": "pole"})
    table = (
        events.merge(winners, on="round_number", how="left")
        .merge(poles, on="round_number", how="left")
        .drop_duplicates("round_number")
    )
    sprint_rounds = set(
        sessions.loc[sessions["Mode"].eq("Sprint"), "RoundNumber"].astype(int)
    )
    table["sprint"] = table["round_number"].astype(int).isin(sprint_rounds)
    table["label"] = [
        fmt.round_label(number, event)
        for number, event in zip(table["round_number"], table["event"], strict=True)
    ]
    return table.sort_values("round_number").reset_index(drop=True)


def position_label(row) -> str:
    if pd.notna(row["official_finish"]):
        return str(int(row["official_finish"]))
    return row["result_status"]


def reason(source_status) -> str:
    """Motivo legível de uma prova não concluída (vazio quando concluiu)."""
    if source_status is None or (
        not isinstance(source_status, str) and pd.isna(source_status)
    ):
        return ""
    text = str(source_status).strip()
    if not text or _FINISHED.match(text):
        return ""
    return REASONS.get(text, text)


def _laps_behind(row, winner_laps) -> int | None:
    laps = _LAPS.match(str(row["source_status"] or ""))
    if laps:
        return int(laps.group(1))
    if (
        row["source_status"] == "Lapped"
        and pd.notna(row.get("laps"))
        and pd.notna(winner_laps)
    ):
        behind = int(winner_laps - row["laps"])
        return behind if behind > 0 else None
    return None


def _interval(row, winner_laps) -> str:
    """Tempo do vencedor, diferença para ele ou voltas de atraso.

    Para retardatários o `Time` da fonte não é a diferença para o vencedor: vale a contagem
    de voltas (status "+N Laps" ou, desde 2023, "Lapped" com `Laps`).
    """
    if row["result_status"] != "FINISHED":
        return ""
    if row["official_finish"] == 1:
        return fmt.duration(row["time"])
    behind = _laps_behind(row, winner_laps)
    if behind:
        return f"+{behind} volta" + ("s" if behind > 1 else "")
    if row["source_status"] == "Lapped":
        return "volta(s) atrás"
    return "+" + fmt.seconds(row["time"]) if pd.notna(row["time"]) else ""


def situation(status: str, reason_text: str) -> str:
    """ "Abandono · Motor"; sem repetir quando o motivo é o próprio status."""
    return (
        status
        if not reason_text or reason_text == status
        else f"{status} · {reason_text}"
    )


def race_detail(
    results: pd.DataFrame, sessions: pd.DataFrame, round_number: int
) -> pd.DataFrame:
    """Resultado oficial de uma corrida com motivo de abandono e intervalo (Bronze)."""
    race = results[results["round_number"].eq(round_number)].sort_values(
        ["result_order", "driver_name"]
    )
    if race.empty:
        return race
    bronze = (
        sessions[sessions["Mode"].eq("Race") & sessions["RoundNumber"].eq(round_number)]
        .drop_duplicates("DriverId")
        .rename(
            columns={
                "DriverId": "driver_id",
                "Status": "source_status",
                "Time": "time",
                "Laps": "laps",
            }
        )
        .reindex(columns=["driver_id", "source_status", "time", "laps"])
    )
    race = race.merge(bronze, on="driver_id", how="left")
    # Inteiros anuláveis viram float: NaN aparece vazio na tabela, não "None".
    grid = race["official_grid"].astype(float)
    finish = race["official_finish"].astype(float)
    race = race.assign(official_grid=grid, official_finish=finish)
    winners = race.loc[finish.eq(1), "laps"]
    winner_laps = winners.iloc[0] if len(winners) else None
    return race.assign(
        position=race.apply(position_label, axis=1),
        gained=grid - finish,
        status=race["result_status"]
        .map(quality.STATUS_LABELS)
        .fillna(race["result_status"]),
        reason=race["source_status"].map(reason),
        interval=race.apply(lambda row: _interval(row, winner_laps), axis=1),
        color=race["team_color"].map(theme.team_color),
    ).reset_index(drop=True)


def race_kpis(detail: pd.DataFrame) -> dict:
    """Vencedor, pole, margem de vitória, abandonos e maior recuperação de uma corrida."""
    winner = detail[detail["official_finish"].eq(1)]
    second = detail[detail["official_finish"].eq(2)]
    pole = detail[detail["official_grid"].eq(1)]
    gains = detail["gained"].dropna()
    best = detail.loc[gains.idxmax()] if len(gains) and gains.max() > 0 else None
    same_lap = len(second) and second["source_status"].iloc[0] == "Finished"
    margin = second["time"].iloc[0] if len(winner) and same_lap else None
    return {
        "winner": winner.iloc[0]["driver_name"] if len(winner) else None,
        "winner_team": winner.iloc[0]["team_name"] if len(winner) else None,
        "pole": pole.iloc[0]["driver_name"] if len(pole) else None,
        "pole_finish": pole.iloc[0]["position"] if len(pole) else None,
        "margin": margin if margin is not None and pd.notna(margin) else None,
        "dnfs": int(detail["result_status"].eq("DNF").sum()),
        "starts": int(detail["started"].astype(bool).sum()),
        "best_gain": (best["driver_name"], int(best["gained"]))
        if best is not None
        else None,
    }


@dataclass(frozen=True)
class Matrix:
    """Mapa de resultados: pilotos (ordem do campeonato) × rodadas."""

    drivers: list[str]
    rounds: list[str]
    events: list[str]
    positions: list[list[float | None]]
    labels: list[list[str]]


def results_matrix(results: pd.DataFrame, standings: pd.DataFrame) -> Matrix:
    order = final_round(standings).sort_values(["championship_rank", "driver_name"])
    order = order[order["driver_id"].isin(results["driver_id"])]
    rounds = sorted(results["round_number"].unique())
    events = results.groupby("round_number")["event_name"].first()
    finish = results.assign(
        finish=results["official_finish"].astype(float)
    ).pivot_table(
        index="driver_id", columns="round_number", values="finish", aggfunc="first"
    )
    status = results.pivot_table(
        index="driver_id",
        columns="round_number",
        values="result_status",
        aggfunc="first",
    )
    finish = finish.reindex(index=order["driver_id"], columns=rounds)
    status = status.reindex(index=order["driver_id"], columns=rounds)
    positions, labels = [], []
    for driver in order["driver_id"]:
        row_positions, row_labels = [], []
        for number in rounds:
            value = finish.at[driver, number]
            code = status.at[driver, number]
            if pd.notna(value):
                row_positions.append(float(value))
                row_labels.append(str(int(value)))
            else:
                row_positions.append(None)
                row_labels.append(str(code) if pd.notna(code) else "")
        positions.append(row_positions)
        labels.append(row_labels)
    codes = order["abbreviation"].fillna("")
    return Matrix(
        drivers=codes.where(codes.str.len() > 0, order["driver_name"]).tolist(),
        rounds=[f"R{int(number):02d}" for number in rounds],
        events=[str(events[number]) for number in rounds],
        positions=positions,
        labels=labels,
    )


def retirements(sessions: pd.DataFrame, top: int = 8) -> pd.DataFrame:
    """Motivos específicos de não conclusão nas corridas principais (sem os genéricos)."""
    races = sessions[sessions["Mode"].eq("Race") & ~sessions["Status"].isin(GENERIC)]
    reasons = races["Status"].map(reason)
    counts = reasons[reasons.ne("")].value_counts().head(top)
    return counts.rename_axis("reason").reset_index(name="count")


def dnfs_by_team(results: pd.DataFrame) -> pd.DataFrame:
    """Abandonos (DNF) por equipe nas corridas principais, com nome e cor mais recentes."""
    columns = ["team", "dnfs", "starts", "color"]
    if results.empty:
        return pd.DataFrame(columns=columns)
    key = "team_id" if "team_id" in results else "team_name"
    ordered = results.sort_values("round_number")
    latest = ordered.drop_duplicates(key, keep="last").set_index(key)
    table = ordered.groupby(key).agg(
        dnfs=("result_status", lambda values: int(values.eq("DNF").sum())),
        starts=("started", lambda values: int(values.astype(bool).sum())),
    )
    table["team"] = latest["team_name"]
    table["color"] = latest["team_color"].map(theme.team_color)
    table = table[table["dnfs"].gt(0)].sort_values(
        ["dnfs", "team"], ascending=[False, True]
    )
    return table.reset_index(drop=True)[columns]
