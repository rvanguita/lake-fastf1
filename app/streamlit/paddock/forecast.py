"""Previsão: candidatos, datas de referência, chances × pontos, movimentos e leitura.

Pandas puro sobre a ABT, o Bronze da temporada e as respostas da API.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import pandas as pd

from paddock import features, fmt, settings, theme


def candidates(abt: pd.DataFrame, debuts: pd.Series) -> pd.DataFrame:
    """Linhas da ABT de pilotos que já estrearam na temporada até cada `dt_ref`.

    `debuts` vem das sessões do Bronze (primeira participação real), não do mart de
    classificação, que repete todos os pilotos em todas as rodadas.
    """
    frame = abt.copy()
    frame["dt_ref"] = pd.to_datetime(frame["dt_ref"])
    debut = pd.to_datetime(frame["DriverId"].map(debuts)).dt.normalize()
    frame = frame[debut.notna() & (frame["dt_ref"] >= debut)].copy()
    snapshot = frame["dt_ref"].dt.strftime("%Y-%m-%d")
    frame["id"] = snapshot + ":" + frame["DriverId"]
    frame["prediction_group"] = snapshot
    return frame.sort_values(["dt_ref", "DriverId"]).reset_index(drop=True)


def debuts(sessions: pd.DataFrame) -> pd.Series:
    """Primeira sessão (Race ou Sprint) de cada piloto na temporada."""
    return pd.to_datetime(sessions["Date"]).groupby(sessions["DriverId"]).min()


def snapshot_labels(sessions: pd.DataFrame, dates) -> pd.Series:
    """Data de referência → rótulo do GP ("R13 · Hungarian", "R06 · Miami · sprint").

    Os rótulos são únicos (vão para a URL em `?ref=`): colisões recebem a data.
    """
    days = sessions.assign(day=pd.to_datetime(sessions["Date"]).dt.normalize())
    # Race antes de Sprint na mesma data.
    per_day = days.sort_values(["day", "Mode"]).drop_duplicates("day").set_index("day")
    labels = {}
    for when in sorted(set(pd.to_datetime(pd.Series(list(dates))).dt.normalize())):
        if when in per_day.index:
            row = per_day.loc[when]
            label = fmt.round_label(row["RoundNumber"], row["EventName"])
            if row["Mode"] == "Sprint":
                label += " · sprint"
        else:
            label = fmt.day_month(when)
        labels[when] = label
    counts = Counter(labels.values())
    return pd.Series(
        {
            when: f"{label} · {fmt.day_month(when)}" if counts[label] > 1 else label
            for when, label in labels.items()
        },
        dtype=object,
    )


def forecast_frame(predictions: dict, candidates_frame: pd.DataFrame) -> pd.DataFrame:
    """Resposta da API (por id) → linhas com data, piloto, chance e faixa p10–p90."""
    values = pd.DataFrame.from_dict(predictions, orient="index")
    values.index.name = "id"
    values = values.reindex(columns=["probability", "lower", "upper", "raw_score"])
    merged = candidates_frame[["id", "dt_ref", "DriverId"]].merge(
        values.reset_index(), on="id", how="inner"
    )
    return merged.rename(columns={"DriverId": "driver_id"})


def points_at(sessions: pd.DataFrame, when) -> pd.Series:
    """Pontos (Race + Sprint) de cada piloto nas sessões até a data `when`, inclusive."""
    dates = pd.to_datetime(sessions["Date"]).dt.normalize()
    done = sessions[dates <= pd.Timestamp(when).normalize()]
    return done.groupby("DriverId")["Points"].sum()


def with_names(frame: pd.DataFrame, drivers: pd.DataFrame) -> pd.DataFrame:
    """Junta nome, sigla, equipe e cor (tabela de classificação indexada por piloto)."""
    names = drivers.set_index("driver_id")[["driver", "code", "team", "color"]]
    frame = frame.join(names, on="driver_id")
    frame["driver"] = frame["driver"].fillna(frame["driver_id"])
    frame["code"] = frame["code"].fillna(frame["driver_id"].str[:3].str.upper())
    frame["color"] = frame["color"].fillna(theme.FALLBACK_COLOR)
    return frame


def odds_table(
    forecast: pd.DataFrame, ref, sessions: pd.DataFrame, drivers: pd.DataFrame
) -> pd.DataFrame:
    """Chances na data `ref` com pontos até a data, distância ao líder e Δ pp."""
    ref = pd.Timestamp(ref)
    table = forecast[forecast["dt_ref"].eq(ref)].copy()
    earlier = forecast.loc[forecast["dt_ref"] < ref, "dt_ref"]
    if len(earlier):
        before = forecast[forecast["dt_ref"].eq(earlier.max())]
        previous = before.set_index("driver_id")["probability"]
        table["delta_pp"] = (
            table["probability"] - table["driver_id"].map(previous)
        ) * 100
    else:
        table["delta_pp"] = float("nan")
    points = points_at(sessions, ref)
    table["points"] = table["driver_id"].map(points).fillna(0.0)
    table["gap"] = table["points"].max() - table["points"]
    table["points_rank"] = (
        table["points"].rank(method="min", ascending=False).astype(int)
    )
    table = with_names(table, drivers)
    table = table.sort_values(["probability", "points"], ascending=False)
    table = table.reset_index(drop=True)
    table["model_rank"] = range(1, len(table) + 1)
    return table


def previous_date(dates: list, ref):
    earlier = [when for when in dates if when < pd.Timestamp(ref)]
    return max(earlier) if earlier else None


def effective_contenders(probabilities: pd.Series) -> float:
    """Número efetivo de pilotos na disputa: 1 / Σp² (1 = um favorito absoluto)."""
    total = float((probabilities**2).sum())
    return 1 / total if total > 0 else float("nan")


def movers(table: pd.DataFrame, n: int = 3, threshold: float = 0.05) -> pd.DataFrame:
    """Quem mais subiu e caiu em pontos percentuais desde a data anterior."""
    valid = table.dropna(subset=["delta_pp"])
    risers = valid[valid["delta_pp"] > threshold].nlargest(n, "delta_pp")
    fallers = valid[valid["delta_pp"] < -threshold].nsmallest(n, "delta_pp")
    return pd.concat([fallers, risers]).sort_values("delta_pp").reset_index(drop=True)


def biggest_move(table: pd.DataFrame):
    """Maior variação absoluta desde a data anterior (no empate, a alta), ou None."""
    moved = movers(table, n=1)
    if moved.empty:
        return None
    order = moved.assign(size=moved["delta_pp"].abs()).sort_values(
        ["size", "delta_pp"], ascending=False
    )
    return order.iloc[0]


def trajectories(
    forecast: pd.DataFrame,
    driver_ids: list[str],
    drivers: pd.DataFrame,
    labels: pd.Series,
) -> pd.DataFrame:
    """Chance ao longo da temporada dos pilotos escolhidos, na ordem pedida."""
    frame = forecast[forecast["driver_id"].isin(driver_ids)].copy()
    frame = with_names(frame, drivers)
    frame["label"] = frame["dt_ref"].map(labels)
    frame["order"] = frame["driver_id"].map({d: i for i, d in enumerate(driver_ids)})
    return frame.sort_values(["order", "dt_ref"]).reset_index(drop=True)


@dataclass(frozen=True)
class SampleStatus:
    kind: str  # "out" | "in" | "unknown"
    label: str
    color: str
    text: str


def sample_status(season: int, trained_through, current_year: int) -> SampleStatus:
    """Diz se a temporada ficou fora do treino do modelo publicado."""
    if season >= current_year:
        return SampleStatus(
            "out",
            "Fora do treino",
            "green",
            "O treino sempre exclui a temporada corrente: estas chances são previsões "
            "genuínas para dados que o modelo nunca viu.",
        )
    if isinstance(trained_through, int) and not isinstance(trained_through, bool):
        if season > trained_through:
            return SampleStatus(
                "out",
                "Fora do treino",
                "green",
                f"O modelo publicado foi treinado até {trained_through}; esta temporada "
                "ficou fora do treino.",
            )
        return SampleStatus(
            "in",
            "Simulação dentro do treino",
            "orange",
            f"O modelo publicado foi treinado com temporadas até {trained_through}, "
            "inclusive esta: as chances mostram como ele a enxerga hoje, não o que teria "
            "previsto na época.",
        )
    return SampleStatus(
        "unknown",
        "Corte de treino desconhecido",
        "gray",
        "O model card publicado não informa até quando o modelo foi treinado; trate as "
        "chances de temporadas passadas como simulação.",
    )


def insights(table: pd.DataFrame, previous_label: str | None) -> list[str]:
    """Frases curtas da "Leitura rápida" da previsão na data escolhida."""
    if table.empty:
        return []
    favorite = table.iloc[0]
    lines = []
    band = ""
    if pd.notna(favorite.get("lower")) and pd.notna(favorite.get("upper")):
        band = (
            f" (faixa {fmt.percent(favorite['lower'], 0)}–"
            f"{fmt.percent(favorite['upper'], 0)})"
        )
    lines.append(
        f"**{favorite['driver']}** é o favorito, com {fmt.percent(favorite['probability'])}"
        f" de chance{band}."
    )
    leaders = table[table["points_rank"].eq(1)]
    if len(leaders) == 1 and leaders.iloc[0]["driver_id"] != favorite["driver_id"]:
        leader = leaders.iloc[0]
        lines.append(
            f"{leader['driver']} lidera em pontos ({fmt.points(leader['points'])}), "
            f"mas o modelo lhe dá {fmt.percent(leader['probability'])}: ele pesa a forma "
            "nas últimas 5 a 50 rodadas, não a tabela da temporada."
        )
    elif len(leaders) == 1 and len(table) > 1:
        second = table.sort_values("points", ascending=False).iloc[1]
        lines.append(
            f"O favorito também lidera em pontos, "
            f"{fmt.points(favorite['points'] - second['points'])} à frente de "
            f"{second['driver']}."
        )
    top = biggest_move(table)
    if previous_label and top is not None:
        verb = "Maior alta" if top["delta_pp"] > 0 else "Maior queda"
        lines.append(
            f"{verb} desde {previous_label}: {top['driver']}, {fmt.pp(top['delta_pp'])}."
        )
    contenders = effective_contenders(table["probability"])
    if pd.notna(contenders):
        lines.append(
            f"Na prática, cerca de {fmt.number(contenders, 1)} pilotos disputam o título."
        )
    return lines


def final_leader(standings: pd.DataFrame) -> str | None:
    """Líder em pontos na última rodada do lake (o "campeão" reconstruído)."""
    if standings.empty:
        return None
    last = standings[standings["round_number"].eq(standings["round_number"].max())]
    leader = last.sort_values(["championship_rank", "driver_name"]).iloc[0]
    return leader["driver_id"]


def explanation_frame(result: dict, field: pd.DataFrame) -> pd.DataFrame:
    """Contribuições SHAP com rótulo, família, valor do piloto e mediana do grid na data."""
    frame = pd.DataFrame(result.get("contributions") or [])
    if frame.empty:
        return pd.DataFrame(
            columns=["feature", "value", "contribution", "label", "family", "median"]
        )
    frame["value"] = frame["value"].where(frame["value"].ne(settings.FEATURE_FILL))
    frame["label"] = frame["feature"].map(features.label)
    frame["family"] = frame["feature"].map(features.family)
    present = [name for name in frame["feature"] if name in field.columns]
    medians = field[present].median(numeric_only=True) if present else pd.Series()
    frame["median"] = frame["feature"].map(medians)
    return frame
