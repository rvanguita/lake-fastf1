"""Visão geral: quem lidera a temporada, como a disputa evoluiu e a classificação."""

import pandas as pd
import streamlit as st

from paddock import charts, components, data, fmt, lake, quality, settings
from paddock import season as analysis
from paddock.components import Stat, note

year = components.require_season()
try:
    standings = data.standings(year)
    results = data.race_results(year)
    sessions = data.sessions(year)
    coverage = quality.coverage(data.coverage_index(), current=settings.current_year())
except lake.LakeUnavailable as exc:
    components.callout("offline", str(exc), title="Lake indisponível")
    st.stop()

if standings.empty:
    components.page_header(f"Temporada {year}")
    components.callout("empty", "Esta temporada ainda não tem rodadas nos marts.")
    st.stop()

info = analysis.summary(standings, results)
covered = quality.season_coverage(coverage, year) or {}
sprints = int(sessions.loc[sessions["Mode"].eq("Sprint"), "RoundNumber"].nunique())
season_size = (
    f"{fmt.count(info['races'], 'corrida', 'corridas')} · "
    f"{fmt.count(sprints, 'sprint', 'sprints')}"
)
badges = [
    ("Temporada corrente", "blue", ":material/schedule:")
    if year >= settings.current_year()
    else ("Encerrada", "gray", ":material/check:")
]
if covered.get("status") == "parcial":
    badges.append(
        (
            f"Cobertura parcial · {fmt.count(covered['races'], 'corrida', 'corridas')}",
            "orange",
            ":material/data_alert:",
        )
    )
else:
    badges.append((season_size, "green", ":material/flag:"))
components.page_header(
    f"Temporada {year}",
    caption=(
        f"Última etapa no lake: {info['last_event']}, {fmt.day(info['last_date'])}. "
        "Pontos somam corrida e sprint; a classificação é reconstruída dos resultados do "
        "lake e não substitui o resultado oficial."
    ),
    badges=badges,
)
if covered.get("status") == "parcial":
    components.callout(
        "partial",
        f"O lake tem só {covered['races']} corridas de {year}, contra uma mediana de "
        f"{fmt.number(covered['median'])} por temporada. Classificação, vencedores e líder "
        "refletem apenas as etapas ingeridas, não o campeonato real.",
        title="Temporada com cobertura parcial",
    )

components.stat_row(
    [
        note(
            "Líder",
            "Empate" if info["tied"] else fmt.short_name(info["leader"]),
            delta=f"{fmt.points(info['leader_points'])} pts · {info['leader_team']}",
            help=info["leader"],
        ),
        note(
            "Vantagem",
            f"{fmt.points(info['gap'])} pts" if info["gap"] is not None else "—",
            delta=f"sobre {fmt.short_name(info['second'])}" if info["second"] else None,
            help="Pontos entre o líder e o segundo colocado após a última rodada.",
        ),
        Stat(
            "Vencedores diferentes",
            fmt.number(info["winners"]),
            help="Pilotos que venceram ao menos uma corrida principal.",
        ),
        note(
            "Rodadas",
            fmt.number(info["rounds"]),
            delta=season_size,
            help="Fins de semana de GP presentes no lake nesta temporada.",
        ),
    ]
)
components.insights(analysis.insights(standings, results))

components.section(
    "Disputa pelo título",
    caption="Situação de cada piloto após cada rodada. Passe o mouse para ver o GP.",
)
with st.container(horizontal=True, gap="medium"):
    mode = st.segmented_control(
        "Ver como",
        list(analysis.TITLE_FIGHT_MODES),
        format_func=analysis.TITLE_FIGHT_MODES.get,
        default="gap",
        required=True,
        key="modo_disputa",
    )
    top = st.pills(
        "Pilotos",
        ["Top 3", "Top 5", "Top 10", "Todos"],
        default="Top 5",
        required=True,
        key="top_disputa",
    )
size = None if top == "Todos" else int(top.split()[1])
components.plot(
    charts.title_fight(analysis.title_fight(standings, mode, size), mode), key="disputa"
)

components.section(
    "Classificação",
    caption="Após a última rodada no lake. Δ compara com a rodada anterior; forma = pontos "
    "nas últimas 5 rodadas.",
)
table = analysis.standings_table(standings, results)
half_points = not table["points"].map(float.is_integer).all()
points_format = "localized" if half_points else "%.0f"
view = pd.DataFrame(
    {
        "Pos": table["rank"],
        "Δ": table["delta"].map(fmt.rank_change),
        "Piloto": table["driver"],
        "Equipe": table["team"],
        "Pontos": table["points"],
        "Atrás": table["gap"].map(fmt.points),
        "Vitórias": table["wins"],
        "Pódios": table["podiums"],
        "Poles": table["poles"],
        "Forma": table["form"],
    }
)
colors = table["color"].tolist()
styled = view.style.apply(
    lambda column: [f"color: {color}" for color in colors], subset=["Equipe"]
)
form_max = max((max(values) for values in table["form"] if values), default=1)
st.dataframe(
    styled,
    hide_index=True,
    height=38 + 35 * len(view),
    column_config={
        "Pos": st.column_config.NumberColumn(format="%dº", width=56),
        "Δ": st.column_config.TextColumn(
            width=56, help="Posições ganhas (▲) ou perdidas (▼) na última rodada"
        ),
        "Piloto": st.column_config.TextColumn(width=190),
        "Equipe": st.column_config.TextColumn(width=140),
        "Pontos": st.column_config.ProgressColumn(
            min_value=0,
            max_value=float(table["points"].max() or 1),
            format=points_format,
            width=170,
        ),
        "Atrás": components.number_text(help="Pontos atrás do líder", width=80),
        "Vitórias": st.column_config.NumberColumn(width=80),
        "Pódios": st.column_config.NumberColumn(width=72),
        "Poles": st.column_config.NumberColumn(
            width=64, help="Largadas na pole (grid oficial)"
        ),
        "Forma": st.column_config.BarChartColumn(
            y_min=0,
            y_max=float(form_max),
            help="Pontos nas últimas 5 rodadas",
            width=130,
        ),
    },
)

left, right = st.columns([3, 2], gap="large")
with left:
    components.section(
        "Construtores",
        caption="Pontos de corrida e sprint somados pela equipe de cada sessão.",
    )
    teams = analysis.constructors(sessions)
    if teams.empty:
        components.callout("empty", "Sem sessões no Bronze para esta temporada.")
    else:
        components.plot(charts.constructors(teams), key="construtores")
with right:
    components.section("Continue explorando")
    st.page_link(
        "views/corridas.py",
        label="Corrida a corrida: mapa de resultados e abandonos",
        icon=":material/flag:",
        query_params={"ano": str(year)},
    )
    st.page_link(
        "views/pilotos.py",
        label=f"Perfil de {info['leader']}",
        icon=":material/person:",
        query_params={"ano": str(year), "piloto": info["leader"]},
    )
    st.page_link(
        "views/previsao.py",
        label="Chances de título segundo o modelo",
        icon=":material/insights:",
        query_params={"ano": str(year)},
    )
