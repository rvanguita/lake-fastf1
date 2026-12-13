"""Lake FastF1 · Paddock — ponto de entrada do Streamlit."""

import streamlit as st

import lake
import ui

st.set_page_config(
    page_title="Lake FastF1 · Paddock",
    page_icon=":material/sports_motorsports:",
    layout="wide",
)

PAGES = {
    "Temporada": st.Page("views/temporada.py", title="Temporada", default=True),
    "Pilotos": st.Page("views/pilotos.py", title="Pilotos", url_path="pilotos"),
    "Previsões": st.Page("views/previsao.py", title="Previsões", url_path="previsao"),
    "Dados": st.Page("views/dados.py", title="Dados", url_path="dados"),
}
page = st.navigation(list(PAGES.values()), position="hidden")
active_label = next(
    label for label, target in PAGES.items() if target.url_path == page.url_path
)
if st.session_state.get("_rendered_route") != page.url_path:
    st.session_state["main_navigation"] = ui.TAB_LABELS[active_label]
st.session_state["_rendered_route"] = page.url_path

ui.styles()
st.caption("PADDOCK · LAKE FASTF1")
tabs = st.tabs(
    list(ui.TAB_LABELS.values()),
    key="main_navigation",
    default=ui.TAB_LABELS[active_label],
    on_change="rerun",
)
selected = next(
    label
    for label, visual in ui.TAB_LABELS.items()
    if visual == st.session_state["main_navigation"]
)
if selected != active_label:
    st.switch_page(PAGES[selected], query_params=st.query_params.to_dict())


@st.cache_data(ttl=300, show_spinner=False)
def _seasons(path: str, version: int) -> list[int]:
    del path, version  # chave de cache: outra tabela ou nova versão refazem a lista
    frame = lake.read("silver", "mart_standings", columns=["season"])
    return sorted(frame["season"].astype(int).unique().tolist(), reverse=True)


def select_season():
    st.query_params["ano"] = str(st.session_state["ano"])


with st.sidebar:
    st.markdown("### :material/sports_motorsports: Lake FastF1")
    st.caption("Resultados FastF1 → Delta Lake → modelo de campeão")
    try:
        seasons = _seasons(
            lake.table_path("silver", "mart_standings"),
            lake.version("silver", "mart_standings"),
        )
    except lake.LakeUnavailable as exc:
        st.error(str(exc), icon=":material/cloud_off:")
        seasons = []
    # O valor vai para a URL (?ano=), então qualquer visão pode ser compartilhada.
    if seasons:
        requested = st.query_params.get("ano", str(seasons[0]))
        selected_year = next(
            (year for year in seasons if str(year) == requested), seasons[0]
        )
        st.session_state["ano"] = selected_year
        st.selectbox("Temporada", seasons, key="ano", on_change=select_season)
        select_season()
    st.divider()
    st.caption(
        "Pontos somam Race e Sprint. A classificação é reconstruída dos resultados "
        "no lake e não substitui o resultado oficial do campeonato."
    )

if not seasons and active_label != "Dados":
    st.stop()
with tabs[list(PAGES).index(active_label)]:
    page.run()
