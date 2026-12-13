"""Previsão: chances de título ao longo da temporada, comparadas com os pontos.

Uma única chamada `/v1/predict` (com faixas p10–p90) cobre todas as datas da temporada, então
o seletor de data responde sem nova consulta à API.
"""

import pandas as pd
import streamlit as st

from paddock import (
    api,
    charts,
    components,
    data,
    features,
    fmt,
    forecast,
    lake,
    settings,
)
from paddock import season as analysis
from paddock.components import note

year = components.require_season()
try:
    info = api.model_info()
except api.ModelUnavailable as exc:
    components.page_header(f"Previsão do campeão {year}")
    components.callout("offline", str(exc), title="Modelo indisponível")
    st.caption("As páginas descritivas continuam funcionando sem a API.")
    st.stop()
try:
    card = api.model_card()
except api.ModelUnavailable:
    card = {}

status = forecast.sample_status(
    year, card.get("trained_through"), settings.current_year()
)
components.page_header(
    f"Previsão do campeão {year}",
    caption=status.text,
    badges=[
        (
            status.label,
            status.color,
            ":material/verified:" if status.kind == "out" else ":material/history:",
        ),
        (
            f"Modelo {card.get('status', 'sem card')}",
            "gray",
            ":material/model_training:",
        ),
    ],
)

feature_names = list(info.get("features") or [])
try:
    sessions = data.sessions(year)
    standings = data.standings(year)
    results = data.race_results(year)
    abt = data.abt(year, feature_names)
except lake.LakeUnavailable as exc:
    components.callout("offline", str(exc), title="Lake indisponível")
    st.stop()

played = sessions[sessions["Mode"].isin(["Race", "Sprint"])]
candidates = forecast.candidates(abt, forecast.debuts(played))
if candidates.empty:
    components.callout(
        "empty",
        "A ABT ainda não tem datas de referência desta temporada. Rode o pipeline após a "
        "primeira corrida.",
    )
    st.stop()

try:
    with st.spinner("Calculando as chances de todas as datas da temporada…"):
        predictions = api.predict(candidates, feature_names, intervals=True)
except api.ModelUnavailable as exc:
    components.callout("offline", str(exc), title="Previsão indisponível")
    st.stop()

frame = forecast.forecast_frame(predictions, candidates)
roster = analysis.standings_table(standings, results)
dates = sorted(pd.to_datetime(frame["dt_ref"].unique()))
labels = forecast.snapshot_labels(played, dates)
options = [labels[when] for when in dates]
choice = st.select_slider(
    "Data de referência",
    options=options,
    value=options[-1],
    key="ref",
    bind="query-params",
    help="Viaje pela temporada: as chances usam só o que tinha acontecido até a data.",
)
ref = dates[options.index(choice)]
previous = forecast.previous_date(dates, ref)
previous_label = labels[previous] if previous is not None else None
table = forecast.odds_table(frame, ref, played, roster)
favorite = table.iloc[0]
leaders = table[table["points_rank"].eq(1)]
leader = leaders.iloc[0]
contenders = forecast.effective_contenders(table["probability"])
moved = forecast.movers(table, n=4)
biggest = forecast.biggest_move(table)

components.stat_row(
    [
        note(
            "Favorito",
            fmt.short_name(favorite["driver"]),
            delta=f"{fmt.percent(favorite['probability'])} de chance",
            help=(
                f"Faixa p10–p90: {fmt.percent(favorite['lower'], 0)}–"
                f"{fmt.percent(favorite['upper'], 0)}."
                if pd.notna(favorite.get("lower"))
                else None
            ),
        ),
        note(
            "Líder em pontos na data",
            "Empate" if len(leaders) > 1 else fmt.short_name(leader["driver"]),
            delta=f"{fmt.points(leader['points'])} pts"
            + (
                " · é o favorito"
                if leader["driver_id"] == favorite["driver_id"]
                else ""
            ),
            help="Soma de corrida e sprint até a data escolhida.",
        ),
        note(
            "Pilotos na disputa",
            fmt.number(contenders, 1),
            help="Número efetivo de candidatos (1 / Σ p²): 1 = favorito absoluto.",
        ),
        note(
            "Maior variação",
            fmt.pp(biggest["delta_pp"]) if biggest is not None else "—",
            delta=(
                f"{fmt.short_name(biggest['driver'])} desde {previous_label}"
                if biggest is not None
                else ("primeira data" if previous is None else "sem mudanças")
            ),
            help="Maior alta ou queda de chance desde a data anterior, em pontos percentuais.",
        ),
    ]
)
components.insights(forecast.insights(table, previous_label))

left, right = st.columns([5, 6], gap="large")
with left:
    components.section(
        "Chances de título",
        caption="Ponto = chance; linha = faixa p10–p90 entre as árvores do modelo.",
    )
    components.plot(charts.forest(table.head(10)), key="chances")
with right:
    components.section(
        "Pontos × chance",
        caption="O modelo olha a forma recente, não só a tabela: compare as duas ordens.",
    )
    view = pd.DataFrame(
        {
            "Piloto": table["driver"],
            "Pontos": table["points"].map(fmt.points),
            "Atrás": table["gap"].map(fmt.points),
            "Chance": table["probability"].map(fmt.percent),
            "Faixa": [
                f"{fmt.number(low * 100, 0)}–{fmt.number(high * 100, 0)}%"
                if pd.notna(low)
                else "—"
                for low, high in zip(table["lower"], table["upper"], strict=True)
            ],
            "Δ": table["delta_pp"].map(fmt.pp),
        }
    )
    st.dataframe(
        view,
        hide_index=True,
        height=min(38 + 35 * len(view), 38 + 35 * 10),
        column_config={
            "Pontos": components.number_text(width="small"),
            "Atrás": components.number_text(
                width="small", help="Pontos atrás do líder na data"
            ),
            "Chance": components.number_text(
                width="small", help="Chance de título na data"
            ),
            "Faixa": components.number_text(width="small", help="Faixa p10–p90"),
            "Δ": components.number_text(
                width="small",
                help=f"Variação desde {previous_label}"
                if previous_label
                else "Primeira data",
            ),
        },
    )

components.section(
    "Evolução das chances",
    caption="Uma linha por piloto ao longo das datas de referência; a linha pontilhada "
    "marca a data escolhida.",
)
ranking = table["driver"].tolist()
picked = st.pills(
    "Pilotos",
    ranking,
    selection_mode="multi",
    default=ranking[:3],
    key="evolucao",
    label_visibility="collapsed",
)
final = forecast.final_leader(standings) if year < settings.current_year() else None
if picked:
    chosen = [
        table.loc[table["driver"].eq(person), "driver_id"].iloc[0] for person in picked
    ]
    components.plot(
        charts.trajectory(
            forecast.trajectories(frame, chosen, roster, labels), ref, final
        ),
        key="trajetoria",
    )
    if final is not None:
        name = roster.loc[roster["driver_id"].eq(final), "driver"]
        st.caption(
            f"★ {name.iloc[0] if len(name) else final}: líder em pontos ao fim da temporada "
            "no lake."
        )
else:
    st.caption("Escolha ao menos um piloto.")

if previous_label:
    components.section(
        f"Quem subiu e caiu desde {previous_label}",
        caption="Variação da chance de título em pontos percentuais.",
    )
    if moved.empty:
        components.callout(
            "empty", "Nenhuma variação acima de 0,05 pp entre as duas datas."
        )
    else:
        ordered = moved.sort_values("delta_pp", ascending=False)
        components.plot(
            charts.diverging(
                [fmt.short_name(person) for person in ordered["driver"]],
                ordered["delta_pp"].tolist(),
                [fmt.pp(value) for value in ordered["delta_pp"]],
                unit=" pp",
            ),
            key="movimentos",
        )

components.section(
    "Por que o modelo pensa assim",
    caption="Contribuições SHAP do estimador de árvores para o piloto escolhido na data "
    "escolhida. Mostram o que empurra a pontuação bruta para cima (azul) ou para baixo "
    "(laranja), antes da calibração e da normalização entre pilotos: não somam a chance.",
)
field = candidates[candidates["dt_ref"].eq(ref)]


@st.fragment
def explanation() -> None:
    person = st.selectbox("Piloto", ranking, index=0, key="explicar", width=320)
    driver_id = table.loc[table["driver"].eq(person), "driver_id"].iloc[0]
    row = field[field["DriverId"].eq(driver_id)]
    try:
        with st.spinner("Consultando a explicação…"):
            result = api.explain(row, feature_names, top_n=30)
    except api.ModelUnavailable as exc:
        components.callout("offline", str(exc), title="Explicação indisponível")
        return
    contributions = forecast.explanation_frame(result, field)
    if contributions.empty:
        components.callout(
            "empty", "A API não devolveu contribuições para este piloto."
        )
        return
    detail = st.toggle("Ver features individuais", key="shap_detalhe")
    if detail:
        top = contributions.reindex(
            contributions["contribution"].abs().sort_values(ascending=False).index
        ).head(15)
        figure = charts.contributions(
            top["label"].tolist(),
            top["contribution"].tolist(),
            [f"efeito {fmt.signed_number(value)}" for value in top["contribution"]],
            [
                f"{fmt.compact(value)} · mediana {fmt.compact(median)}"
                for value, median in zip(top["value"], top["median"], strict=True)
            ],
        )
        note = (
            f"Rótulo: valor de {fmt.short_name(person)} na feature · mediana dos pilotos na "
            "data. Mostra as 15 features de maior efeito absoluto."
        )
    else:
        grouped = features.group(contributions, "contribution")
        figure = charts.contributions(
            grouped["family"].tolist(),
            grouped["contribution"].tolist(),
            [fmt.count(count, "feature", "features") for count in grouped["features"]],
            [fmt.signed_number(value) for value in grouped["contribution"]],
        )
        note = "Soma, por família, as 30 features de maior efeito absoluto."
    components.plot(figure, key="shap")
    st.caption(f"{note} Base do estimador: {fmt.number(result.get('base_value'), 3)}.")


explanation()
