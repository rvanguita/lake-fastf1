"""Leituras por caso de uso: as páginas pedem dados aqui; colunas e filtros vivem só aqui."""

from __future__ import annotations

from datetime import date

import pandas as pd

from paddock import lake

SESSION_COLUMNS = [
    "Year",
    "RoundNumber",
    "Mode",
    "Date",
    "EventName",
    "DriverId",
    "FullName",
    "DriverNumber",
    "HeadshotUrl",
    "CountryCode",
    "TeamId",
    "TeamName",
    "TeamColor",
    "Points",
    "Status",
    "Time",
    "Laps",
]


def _dates(frame: pd.DataFrame, *columns: str) -> pd.DataFrame:
    for column in columns:
        if column in frame:
            frame[column] = pd.to_datetime(frame[column])
    return frame


def seasons() -> list[int]:
    frame = lake.read("silver", "mart_standings", columns=["season"])
    return sorted(frame["season"].astype(int).unique().tolist(), reverse=True)


def last_event() -> pd.Timestamp | None:
    """Data da última etapa presente nos marts (frescor exibido no cabeçalho)."""
    frame = lake.read("silver", "mart_standings", columns=["event_date"])
    return None if frame.empty else pd.Timestamp(frame["event_date"].max())


def _blank(values: pd.Series) -> pd.Series:
    return values.fillna("").astype(str).str.strip().eq("")


def _with_team_colors(frame: pd.DataFrame, season: int) -> pd.DataFrame:
    """Completa `team_color` vazio com a última cor não vazia da equipe no Bronze.

    O mart herda a cor da sessão mais recente, que às vezes chega sem cor da FastF1.
    """
    blank = _blank(frame["team_color"]) if "team_color" in frame else None
    if blank is None or not blank.any():
        return frame
    source = sessions(season)
    source = source[~_blank(source["TeamColor"])].sort_values("Date")
    # O id da equipe é estável; o nome muda entre fontes ("Red Bull" × "Red Bull Racing").
    key, source_key = (
        ("team_id", "TeamId") if "team_id" in frame else ("team_name", "TeamName")
    )
    latest = source.drop_duplicates(source_key, keep="last")
    colors = dict(zip(latest[source_key], latest["TeamColor"], strict=True))
    frame = frame.copy()
    frame.loc[blank, "team_color"] = frame.loc[blank, key].map(colors)
    return frame


def _team_names(season: int) -> dict[str, str]:
    """Um nome por equipe na temporada: o mais frequente no mart (empate: o mais recente).

    O mart às vezes alterna nomes da mesma equipe ("RB F1 Team" × "Racing Bulls").
    """
    frame = lake.read(
        "silver",
        "mart_standings",
        columns=["round_number", "team_id", "team_name"],
        filters=lake.season_filter(season),
    )
    frame = frame[~_blank(frame["team_id"]) & ~_blank(frame["team_name"])]
    if frame.empty:
        return {}
    ranked = (
        frame.groupby(["team_id", "team_name"])
        .agg(rows=("round_number", "size"), last=("round_number", "max"))
        .reset_index()
        .sort_values(["rows", "last"])
    )
    best = ranked.drop_duplicates("team_id", keep="last")
    return dict(zip(best["team_id"], best["team_name"], strict=True))


def _with_team_names(frame: pd.DataFrame, season: int) -> pd.DataFrame:
    if frame.empty or "team_id" not in frame:
        return frame
    names = frame["team_id"].map(_team_names(season))
    return frame.assign(team_name=names.fillna(frame["team_name"]))


def standings(season: int) -> pd.DataFrame:
    """`mart_standings`: piloto × rodada, pontos acumulados e posição."""
    frame = lake.read("silver", "mart_standings", filters=lake.season_filter(season))
    frame = _with_team_names(_dates(frame, "event_date"), season)
    return _with_team_colors(frame, season)


def race_results(season: int) -> pd.DataFrame:
    """`mart_driver_round`: piloto × corrida principal, grid, chegada e status."""
    frame = lake.read("silver", "mart_driver_round", filters=lake.season_filter(season))
    frame = _with_team_names(_dates(frame, "event_date"), season)
    return _with_team_colors(frame, season)


def sessions(season: int) -> pd.DataFrame:
    """Bronze da temporada: uma linha por piloto e sessão (Race e Sprint)."""
    frame = lake.read(
        "bronze",
        "results",
        columns=SESSION_COLUMNS,
        filters=lake.season_filter(season, "Year"),
    )
    return _dates(frame, "Date")


def _season_dates(season: int) -> tuple:
    return (
        ("dt_ref", ">=", date(season, 1, 1)),
        ("dt_ref", "<", date(season + 1, 1, 1)),
    )


def abt(season: int, columns: list[str], driver_id: str | None = None) -> pd.DataFrame:
    """Linhas da ABT da temporada (todas as datas de referência), só com `columns`."""
    filters = _season_dates(season)
    if driver_id is not None:
        filters = (("DriverId", "=", driver_id), *filters)
    frame = lake.read(
        "silver",
        "tb_abt",
        columns=[
            "dt_ref",
            "DriverId",
            *[c for c in columns if c not in ("dt_ref", "DriverId")],
        ],
        filters=filters,
    )
    return _dates(frame, "dt_ref")


def champions() -> pd.DataFrame:
    return lake.read("silver", "champions")


def coverage_index() -> pd.DataFrame:
    """Sessões no Bronze (todas as temporadas) para medir cobertura."""
    return lake.read("bronze", "results", columns=["Year", "Mode", "RoundNumber"])


def career(driver_id: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Classificação e corridas de um piloto em todas as temporadas do lake."""
    driver = (("driver_id", "=", driver_id),)
    standings_frame = lake.read(
        "silver",
        "mart_standings",
        columns=[
            "season",
            "round_number",
            "team_name",
            "championship_rank",
            "cumulative_points",
        ],
        filters=driver,
    )
    results_frame = lake.read(
        "silver",
        "mart_driver_round",
        columns=["season", "official_finish", "official_grid", "started"],
        filters=driver,
    )
    return standings_frame, results_frame


def quality_inputs() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Colunas mínimas para as regras do contrato analítico."""
    return (
        lake.read(
            "silver",
            "mart_standings",
            columns=["season", "round_number", "driver_id", "round_points"],
        ),
        lake.read(
            "silver",
            "mart_driver_round",
            columns=["season", "round_number", "driver_id", "result_status", "started"],
        ),
        lake.read("silver", "tb_abt", columns=["dt_ref", "DriverId"]),
        lake.read("silver", "champions", columns=["Year"]),
    )
