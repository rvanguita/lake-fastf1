"""Blocos de interface reutilizados pelas páginas (únicos lugares com layout repetido)."""

from __future__ import annotations

from dataclasses import dataclass

import streamlit as st

from paddock import charts

LAKE_ERROR = "lake_error"  # chave de session_state preenchida pelo main.py
SEASONS = "seasons"  # temporadas disponíveis no lake (ordem decrescente)
PENDING_SEASON = "_pending_ano"  # troca solicitada por páginas antes do cabeçalho

GLOSSARY = """
**Rodada**: um fim de semana de GP. Corrida principal e sprint da mesma rodada contam juntas.

**Chance de título**: probabilidade estimada pelo modelo de o piloto terminar a temporada como
líder em pontos. As chances de uma mesma data somam 100%.

**Faixa p10–p90**: 80% das árvores do modelo dão uma chance dentro dessa faixa. Faixa larga
significa incerteza alta.

**Pilotos na disputa**: número efetivo de candidatos, 1 / Σ p². Vale 1 quando há um favorito
absoluto e cresce quando as chances se dividem.

**Fora do treino**: o modelo publicado não viu esta temporada no treino; as chances são uma
previsão genuína. Dentro do treino, são uma simulação.

**Cobertura parcial**: a temporada tem bem menos corridas no lake do que as demais;
classificação e campeão refletem só as etapas ingeridas.
"""


@dataclass
class Stat:
    label: str
    value: str
    help: str | None = None
    delta: str | None = None
    delta_color: str = "normal"
    delta_arrow: str = "auto"
    delta_description: str | None = None
    chart: list | None = None
    chart_type: str = "line"


def _rows(count: int) -> list[int]:
    """Itens por linha: até 5 numa linha; 6 → 3+3; 7–8 → 4+4."""
    if count <= 5:
        return [count]
    if count == 6:
        return [3, 3]
    return [4, count - 4] if count <= 8 else [4, 4, count - 8]


def stat_row(stats: list[Stat]) -> None:
    """KPIs em colunas de mesma largura e altura (sem quebra torta)."""
    position = 0
    for size in _rows(len(stats)):
        for column, stat in zip(st.columns(size), stats[position : position + size]):
            with column:
                st.metric(
                    stat.label,
                    stat.value,
                    delta=stat.delta,
                    delta_color=stat.delta_color,
                    delta_arrow=stat.delta_arrow,
                    delta_description=stat.delta_description,
                    help=stat.help,
                    border=True,
                    height="stretch",
                    chart_data=stat.chart,
                    chart_type=stat.chart_type,
                )
        position += size


def page_header(title: str, caption: str | None = None, badges=()) -> None:
    """Título da página, selos (rótulo, cor, ícone, ajuda) e uma linha de contexto."""
    st.title(title)
    if badges:
        with st.container(horizontal=True, gap="small"):
            for badge in badges:
                label, color, icon, *rest = (*badge, None)[:4]
                st.badge(label, color=color, icon=icon, help=rest[0] if rest else None)
    if caption:
        st.caption(caption)


def section(title: str, caption: str | None = None, help: str | None = None) -> None:
    st.subheader(title, help=help)
    if caption:
        st.caption(caption)


def insights(lines: list[str]) -> None:
    """Caixa "Leitura rápida" com 2–4 frases geradas pelos módulos puros."""
    if not lines:
        return
    with st.container(border=True, key="insights"):
        st.markdown(
            ":material/lightbulb: **Leitura rápida**\n\n"
            + "\n".join(f"- {line}" for line in lines)
        )


def callout(kind: str, text: str, title: str | None = None) -> None:
    """Aviso padronizado: `info`, `partial`, `warning`, `offline` ou `empty`."""
    if kind == "partial":
        st.warning(text, icon=":material/data_alert:", title=title)
    elif kind == "warning":
        st.warning(text, icon=":material/warning:", title=title)
    elif kind == "offline":
        st.warning(text, icon=":material/cloud_off:", title=title)
    elif kind == "empty":
        st.info(text, icon=":material/inbox:", title=title)
    else:
        st.info(text, icon=":material/info:", title=title)


def number_text(label: str | None = None, *, help: str | None = None, width=None):
    """Coluna de número já formatado em pt-BR (texto), alinhada à direita."""
    return st.column_config.TextColumn(label, help=help, width=width, alignment="right")


def plot(fig, key: str | None = None) -> None:
    st.plotly_chart(fig, theme=None, config=charts.CONFIG, key=key)


def glossary() -> None:
    with st.popover("Como ler", icon=":material/help:", type="tertiary", width=130):
        st.markdown(GLOSSARY)


def note(label: str, value: str, delta: str | None = None, **kwargs) -> Stat:
    """KPI cujo complemento (`delta`) é texto neutro, sem seta nem cor de variação."""
    return Stat(
        label, value, delta=delta, delta_color="off", delta_arrow="off", **kwargs
    )


def available_seasons() -> list[int]:
    """Temporadas disponíveis no lake (preenchidas pelo main.py)."""
    return list(st.session_state.get(SEASONS) or [])


def apply_pending_season(seasons: list[int]) -> None:
    """Aplica troca de temporada solicitada por uma página antes do widget `ano`."""
    pending = st.session_state.pop(PENDING_SEASON, None)
    if pending is None:
        return
    value = int(pending)
    if value in seasons:
        st.session_state["ano"] = value


def request_season(year: int) -> None:
    """Agenda a troca da temporada global (`?ano=`) para o cabeçalho aplicar."""
    st.session_state[PENDING_SEASON] = int(year)


def season() -> int | None:
    """Temporada escolhida no cabeçalho (None quando o lake não está disponível)."""
    if st.session_state.get(LAKE_ERROR):
        return None
    value = st.session_state.get("ano")
    return int(value) if value is not None else None


def require_season() -> int:
    """Temporada escolhida ou, sem lake, o aviso e o fim da página."""
    value = season()
    if value is None:
        callout(
            "offline",
            st.session_state.get(LAKE_ERROR)
            or "Nenhuma temporada disponível no lake. Execute o pipeline.",
            title="Lake indisponível",
        )
        st.page_link(
            "views/dados.py", label="Ver o estado do lake", icon=":material/database:"
        )
        st.stop()
    return value
