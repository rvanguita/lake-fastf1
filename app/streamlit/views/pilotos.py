"""Pilotos: temporada de um piloto, confrontos diretos, forma recente e carreira."""

import pandas as pd
import streamlit as st
from lake_contracts import WINDOWS

from paddock import charts, components, data, drivers, fmt, lake, quality, settings
from paddock import season as analysis
from paddock.components import note

year = components.require_season()
try:
    results = data.race_results(year)
    standings = data.standings(year)
    sessions = data.sessions(year)
except lake.LakeUnavailable as exc:
    components.callout("offline", str(exc), title="Lake indisponível")
    st.stop()

table = analysis.standings_table(standings, results)
if table.empty:
    components.page_header(f"Pilotos de {year}")
    components.callout("empty", "Esta temporada ainda não tem pilotos nos marts.")
    st.stop()

names = table["driver"].tolist()
ids = dict(zip(table["driver"], table["driver_id"], strict=True))
name = st.selectbox(
    "Piloto",
    names,
    index=0,
    key="piloto",
    bind="query-params",
    help="Pilotos na ordem do campeonato. Vai para a URL como ?piloto=.",
    width=320,
)
driver_id = ids[name]
profile = drivers.profile(standings, results, driver_id)
mine = sessions[sessions["DriverId"].eq(driver_id)].sort_values("Date")
identity = mine.iloc[-1] if len(mine) else pd.Series(dtype=object)
photos = mine["HeadshotUrl"].fillna("").astype(str)
photos = photos[photos.str.startswith("http")]

photo, header = st.columns([1, 9], vertical_alignment="center")
with photo:
    if len(photos):
        st.image(photos.iloc[-1], width=88)
with header:
    details = [
        part
        for part in (
            profile["team"],
            f"nº {identity['DriverNumber']}"
            if pd.notna(identity.get("DriverNumber"))
            else None,
            identity.get("CountryCode")
            if isinstance(identity.get("CountryCode"), str)
            else None,
        )
        if part
    ]
    components.page_header(
        name,
        caption=" · ".join(details) + f" · {fmt.ordinal(profile['rank'])} em {year}",
    )

components.stat_row(
    [
        note(
            "Posição",
            fmt.ordinal(profile["rank"]),
            delta=f"{fmt.points(profile['gap'])} pts atrás do líder"
            if profile["gap"]
            else "líder",
        ),
        note(
            "Pontos",
            fmt.points(profile["points"]),
            help="Pontos acumulados por rodada (corrida + sprint).",
        ),
        note("Vitórias", fmt.number(profile["wins"])),
        note("Pódios", fmt.number(profile["podiums"])),
        note(
            "Poles",
            fmt.number(profile["poles"]),
            help="Largadas em 1º no grid oficial.",
        ),
        note(
            "Abandonos",
            fmt.number(profile["dnfs"]),
            delta=f"em {fmt.count(profile['starts'], 'largada', 'largadas')}",
        ),
        note(
            "Chegada média",
            fmt.number(profile["avg_finish"], 1),
            help="Média das posições de chegada nas corridas que completou.",
        ),
        note(
            "Grid médio",
            fmt.number(profile["avg_grid"], 1),
            help="Média das posições de largada.",
        ),
    ]
)

components.section(
    "Corrida a corrida",
    caption="Círculo vazio = largada; círculo cheio = chegada; × = não completou.",
)
races = drivers.race_by_race(results, driver_id)
components.plot(charts.race_by_race(races, profile["color"]), key="corridas")


def duel_block(other: str, *, same_team: bool) -> None:
    other_id = ids.get(other)
    duel = drivers.head_to_head(results, driver_id, other_id, same_team=same_team)
    if not duel.get("races"):
        components.callout(
            "empty", "Sem corridas disputadas pelos dois nesta temporada."
        )
        return
    colors = (
        profile["color"],
        table.loc[table["driver_id"].eq(other_id), "color"].iloc[0],
    )
    components.plot(
        charts.duel(
            drivers.duel_rows(duel),
            (fmt.short_name(name), fmt.short_name(other)),
            colors,
        ),
        key=f"duelo_{'equipe' if same_team else 'livre'}_{other_id}",
    )
    st.caption(
        f"{fmt.count(duel['races'], 'corrida disputada', 'corridas disputadas')} pelos dois"
        + (" pela mesma equipe" if same_team else "")
        + ". Grid só conta quando os dois tiveram posição de largada."
    )


left, right = st.columns(2, gap="large")
with left:
    components.section("Contra o companheiro")
    mates = [
        table.loc[table["driver_id"].eq(mate), "driver"].iloc[0]
        for mate in drivers.teammates(results, driver_id)
        if mate in set(table["driver_id"])
    ]
    if not mates:
        components.callout(
            "empty", "Nenhum companheiro de equipe nas corridas do lake."
        )
    else:
        mate = (
            st.segmented_control(
                "Companheiro", mates, default=mates[0], required=True, key="companheiro"
            )
            if len(mates) > 1
            else mates[0]
        )
        duel_block(mate, same_team=True)
with right:
    components.section("Comparar com")
    others = [other for other in names if other != name]
    rival = st.selectbox(
        "Comparar com",
        others,
        index=None,
        placeholder="Escolha um piloto",
        key="vs",
        bind="query-params",
        label_visibility="collapsed",
    )
    if rival:
        duel_block(rival, same_team=False)
        components.plot(
            charts.lines(
                drivers.cumulative(standings, [driver_id, ids[rival]]),
                y_title="Pontos acumulados",
            ),
            key="comparacao",
        )
    else:
        st.caption(
            "Confronto direto e pontos acumulados lado a lado com qualquer piloto."
        )

components.section(
    "Forma recente",
    caption="Sessões (corrida e sprint) nas últimas N rodadas antes da última data do lake: "
    "são os números que alimentam o modelo de previsão.",
)
columns = [
    f"{metric}_{window}" for metric in drivers.FORM_METRICS for window in WINDOWS
]
try:
    abt = data.abt(year, columns, driver_id=driver_id)
except lake.LakeUnavailable as exc:
    abt = pd.DataFrame()
    components.callout("offline", str(exc))
if abt.empty:
    components.callout("empty", "A ABT não tem linhas deste piloto nesta temporada.")
else:
    row = abt.sort_values("dt_ref").iloc[-1]
    form = drivers.recent_form(row)
    decimals = {"Pontos": None, "Grid médio": 1, "Chegada média": 1}
    for column in form.columns[1:]:
        digits = decimals.get(column, 0)
        form[column] = form[column].map(
            fmt.points
            if digits is None
            else (lambda value, d=digits: fmt.number(value, d))
        )
    st.dataframe(
        form,
        hide_index=True,
        column_config={
            "window": st.column_config.TextColumn("Janela", width="medium"),
            **{column: components.number_text() for column in form.columns[1:]},
        },
    )
    st.caption(f"Referência: {fmt.day(row['dt_ref'])}.")

components.section("Carreira no lake")
try:
    career_standings, career_results = data.career(driver_id)
    coverage = quality.coverage(data.coverage_index(), current=settings.current_year())
except lake.LakeUnavailable as exc:
    components.callout("offline", str(exc))
    st.stop()
career = drivers.career(career_standings, career_results)
if career.empty:
    components.callout("empty", "Sem temporadas deste piloto nos marts.")
    st.stop()
status = coverage.set_index("season")["status"]
career["coverage"] = career["season"].map(status).fillna("")
career["points"] = career["points"].map(fmt.points)
partial = career[career["coverage"].eq("parcial")]["season"].tolist()
if len(career) > 1:
    components.plot(charts.career(career), key="carreira")
st.dataframe(
    career.rename(
        columns={
            "season": "Temporada",
            "team": "Equipe",
            "rank": "Posição",
            "points": "Pontos",
            "wins": "Vitórias",
            "podiums": "Pódios",
            "poles": "Poles",
            "starts": "Largadas",
            "coverage": "Cobertura",
        }
    ).sort_values("Temporada", ascending=False),
    hide_index=True,
    column_config={
        "Temporada": st.column_config.NumberColumn(format="%d", width="small"),
        "Posição": st.column_config.NumberColumn(format="%dº", width="small"),
        "Pontos": components.number_text(),
    },
)
if partial:
    st.caption(
        ":material/data_alert: Temporadas com cobertura parcial no lake: "
        + ", ".join(str(value) for value in partial)
        + ". Posição e pontos refletem só as corridas ingeridas."
    )
