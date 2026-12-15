"""Corridas: mapa de resultados da temporada e o detalhe de cada Grande Prêmio."""

import pandas as pd
import streamlit as st

from paddock import charts, components, data, fmt, lake, theme
from paddock import season as analysis
from paddock.components import note

year = components.require_season()
seasons = components.available_seasons() or [year]


def _sync_race_year() -> None:
    chosen = st.session_state.get("corridas_ano")
    if chosen is not None and int(chosen) != st.session_state.get("ano"):
        components.request_season(int(chosen))
        st.session_state.pop("gp", None)
        st.query_params.pop("gp", None)


st.session_state["corridas_ano"] = year

try:
    results = data.race_results(year)
    standings = data.standings(year)
    sessions = data.sessions(year)
except lake.LakeUnavailable as exc:
    components.callout("offline", str(exc), title="Lake indisponível")
    st.stop()

calendar = analysis.calendar(results, sessions)
if calendar.empty:
    components.page_header(f"Corridas de {year}")
    st.selectbox(
        "Ano da corrida",
        seasons,
        key="corridas_ano",
        format_func=str,
        on_change=_sync_race_year,
        width=140,
        help="Temporada das corridas exibidas (sincronizada com ?ano=).",
    )
    components.callout("empty", "Esta temporada ainda não tem corridas no lake.")
    st.stop()

sprints = int(calendar["sprint"].sum())
components.page_header(
    f"Corridas de {year}",
    caption="Corridas principais da temporada. Sprints contam pontos, mas não entram no "
    "mapa nem nos resultados abaixo.",
    badges=[
        (fmt.count(len(calendar), "corrida", "corridas"), "gray", ":material/flag:"),
        *(
            [
                (
                    fmt.count(
                        sprints, "fim de semana com sprint", "fins de semana com sprint"
                    ),
                    "violet",
                    ":material/bolt:",
                )
            ]
            if sprints
            else []
        ),
    ],
)

components.section(
    "Mapa de resultados",
    caption="Posição de chegada em cada corrida, pilotos na ordem do campeonato. Sem número: "
    "não completou (DNF), não largou (DNS), desclassificado (DSQ) ou não classificado (NC).",
)
components.plot(
    charts.results_heatmap(analysis.results_matrix(results, standings)), key="mapa"
)
st.markdown(
    " &nbsp; ".join(
        f"{theme.chip(color)}<small>{label}</small>"
        for label, color, _ in charts.RESULT_CATEGORIES.values()
    ),
    unsafe_allow_html=True,
)

components.section("Grande Prêmio")
labels = calendar["label"].tolist()
with st.container(horizontal=True, vertical_alignment="bottom", gap="medium"):
    st.selectbox(
        "Ano da corrida",
        seasons,
        key="corridas_ano",
        format_func=str,
        on_change=_sync_race_year,
        width=140,
        help="Temporada das corridas exibidas (sincronizada com a temporada global ?ano=).",
    )
    choice = st.selectbox(
        "Grande Prêmio",
        labels,
        index=len(labels) - 1,
        key="gp",
        bind="query-params",
        width=340,
    )
event = calendar[calendar["label"].eq(choice)].iloc[0]
detail = analysis.race_detail(results, sessions, int(event["round_number"]))
kpis = analysis.race_kpis(detail)
st.caption(
    f"{event['event']} · {fmt.day(event['date'])}"
    + (" · fim de semana com sprint" if event["sprint"] else "")
)

podium = detail[detail["official_finish"].le(3)].sort_values("official_finish")
components.stat_row(
    [
        note(
            f"{int(row['official_finish'])}º lugar",
            fmt.short_name(row["driver_name"]),
            delta=" · ".join(
                part for part in (row["team_name"], row["interval"]) if part
            ),
            help=row["driver_name"],
        )
        for _, row in podium.iterrows()
    ]
)
gain = kpis["best_gain"]
components.stat_row(
    [
        note(
            "Pole",
            fmt.short_name(kpis["pole"]) if kpis["pole"] else "—",
            delta=f"terminou em {kpis['pole_finish']}º"
            if kpis["pole"] and str(kpis["pole_finish"]).isdigit()
            else (f"resultado: {kpis['pole_finish']}" if kpis["pole"] else None),
            help="Quem largou em 1º no grid oficial e onde terminou.",
        ),
        note(
            "Margem da vitória",
            fmt.seconds(kpis["margin"]) if kpis["margin"] is not None else "—",
            help="Diferença entre o vencedor e o 2º colocado na chegada (Bronze).",
        ),
        note(
            "Abandonos",
            fmt.number(kpis["dnfs"]),
            delta=f"de {fmt.count(kpis['starts'], 'largada', 'largadas')}",
            help="Pilotos que largaram e não completaram a prova (DNF).",
        ),
        note(
            "Maior recuperação",
            fmt.signed(gain[1]) if gain else "—",
            delta=fmt.short_name(gain[0]) if gain else None,
            help="Mais posições ganhas entre o grid e a chegada.",
        ),
    ]
)

components.section("Resultado")
view = pd.DataFrame(
    {
        "Pos": detail["position"],
        "Piloto": detail["driver_name"],
        "Equipe": detail["team_name"],
        "Grid": detail["official_grid"],
        "+/−": detail["gained"].map(
            lambda value: fmt.signed(value) if pd.notna(value) else ""
        ),
        "Intervalo": detail["interval"],
        "Pontos": detail["points"].map(fmt.points),
        "Situação": [
            analysis.situation(status, reason)
            for status, reason in zip(detail["status"], detail["reason"], strict=True)
        ],
    }
)
colors = detail["color"].tolist()
st.dataframe(
    view.style.apply(lambda column: [f"color: {c}" for c in colors], subset=["Equipe"]),
    hide_index=True,
    height=38 + 35 * len(view),
    column_config={
        "Pos": st.column_config.TextColumn(width=56),
        "Piloto": st.column_config.TextColumn(width=200),
        "Equipe": st.column_config.TextColumn(width=160),
        "Grid": st.column_config.NumberColumn(format="%d", width=64, alignment="right"),
        "+/−": st.column_config.TextColumn(
            width=64, help="Posições ganhas entre o grid e a chegada"
        ),
        "Intervalo": st.column_config.TextColumn(
            width=110,
            help="Tempo total do vencedor; diferença para ele ou voltas de atraso",
        ),
        "Pontos": components.number_text(width=72),
        "Situação": st.column_config.TextColumn(
            help="Status oficial e, quando a fonte informa, o motivo"
        ),
    },
)

left, right = st.columns(2, gap="large")
with left:
    components.section(
        "Do grid à chegada",
        caption="Posições ganhas (azul) ou perdidas (laranja) por quem completou.",
    )
    if detail["gained"].notna().any():
        components.plot(charts.positions_gained(detail), key="ganho")
    else:
        components.callout("empty", "Sem posições de grid para esta corrida.")
with right:
    components.section(
        f"Abandonos em {year}",
        caption="Corridas principais não completadas (DNF) sobre as largadas da equipe "
        "(dois carros por corrida).",
    )
    teams = analysis.dnfs_by_team(results)
    if teams.empty:
        components.callout("empty", "Nenhum abandono nesta temporada.")
    else:
        components.plot(
            charts.horizontal_bars(
                teams["team"].tolist(),
                teams["dnfs"].tolist(),
                theme.NEGATIVE,
                [
                    f"{value} de {starts}"
                    for value, starts in zip(
                        teams["dnfs"], teams["starts"], strict=True
                    )
                ],
                height_per=24,
            ),
            key="abandonos_equipe",
        )
    reasons = analysis.retirements(sessions)
    if reasons.empty:
        st.caption(
            "A fonte não detalha o motivo dos abandonos nesta temporada (registra só "
            "“Retired”)."
        )
    else:
        components.section("Motivos registrados")
        components.plot(
            charts.horizontal_bars(
                reasons["reason"].tolist(),
                reasons["count"].tolist(),
                theme.MUTED,
                [fmt.number(value) for value in reasons["count"]],
                height_per=24,
            ),
            key="motivos",
        )
