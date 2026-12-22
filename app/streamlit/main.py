"""Paddock: ponto de entrada do Streamlit (navegação, cabeçalho e temporada).

A temporada é um widget do script principal ligado à URL (`?ano=`): ele sobrevive à troca
de página e cada página lê o valor com `components.season()`.
"""

import streamlit as st

from paddock import components, data, fmt, lake, theme

st.set_page_config(
    page_title="Paddock · Lake FastF1",
    page_icon=":material/sports_motorsports:",
    layout="wide",
    initial_sidebar_state="collapsed",
)

PAGES = [
    st.Page(
        "views/visao_geral.py",
        title="Visão geral",
        icon=":material/leaderboard:",
        default=True,
    ),
    st.Page(
        "views/corridas.py",
        title="Corridas",
        icon=":material/flag:",
        url_path="corridas",
    ),
    st.Page(
        "views/pilotos.py",
        title="Pilotos",
        icon=":material/person:",
        url_path="pilotos",
    ),
    st.Page(
        "views/previsao.py",
        title="Previsão",
        icon=":material/insights:",
        url_path="previsao",
    ),
    st.Page(
        "views/modelo.py",
        title="Modelo",
        icon=":material/model_training:",
        url_path="modelo",
    ),
    st.Page(
        "views/dados.py", title="Dados", icon=":material/database:", url_path="dados"
    ),
]
page = st.navigation(PAGES, position="top")
st.html(theme.CSS)

try:
    seasons = data.seasons()
    updated = data.last_event()
    st.session_state.pop(components.LAKE_ERROR, None)
except lake.LakeUnavailable as exc:
    seasons, updated = [], None
    st.session_state[components.LAKE_ERROR] = str(exc)

st.session_state[components.SEASONS] = seasons
components.apply_pending_season(seasons)

with st.container(horizontal=True, vertical_alignment="center", key="topbar"):
    st.markdown(
        ":material/sports_motorsports: **Paddock** :gray[· Fórmula 1 no Lake FastF1]",
        width="content",
    )
    st.space("stretch")
    if seasons:
        st.badge(
            f"Dados até {fmt.day(updated)}",
            icon=":material/update:",
            color="gray",
            help="Data da última etapa presente nos marts do Silver.",
        )
        st.markdown(
            ":material/calendar_month: **Temporada**",
            width="content",
        )
        st.selectbox(
            "Temporada",
            seasons,
            key="ano",
            bind="query-params",
            format_func=str,
            label_visibility="collapsed",
            width=130,
            help="Temporada analisada em todas as páginas (vai para a URL como ?ano=).",
        )
    else:
        st.badge("Lake indisponível", icon=":material/cloud_off:", color="orange")
    components.glossary()

page.run()
