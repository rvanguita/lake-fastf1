"""Blocos de interface compartilhados pelas páginas."""

from __future__ import annotations

from collections.abc import Sequence

import streamlit as st

import charts

TAB_LABELS = {
    "Temporada": ":material/leaderboard: Temporada",
    "Pilotos": ":material/person: Pilotos",
    "Previsões": ":material/insights: Previsões",
    "Dados": ":material/database: Dados",
}


def season() -> int:
    """Temporada escolhida na barra lateral (sincronizada com `?ano=`)."""
    return int(st.session_state["ano"])


def header(title: str, eyebrow: str, meta: str | None = None, badge=None) -> None:
    st.caption(eyebrow.upper())
    st.title(title, anchor=False)
    if meta or badge:
        row = st.container(horizontal=True, vertical_alignment="center")
        if badge:
            label, color = badge
            row.badge(label, color=color)
        if meta:
            row.caption(meta)


def kpis(items: Sequence[tuple[str, str, str | None]]) -> None:
    group_size = 3 if len(items) == 5 else 4
    for offset in range(0, len(items), group_size):
        group = items[offset : offset + group_size]
        with st.container(horizontal=True, gap="small"):
            for label, value, note in group:
                with st.container(width=220):
                    st.metric(
                        label,
                        value,
                        delta=note,
                        delta_color="off",
                        delta_arrow="off",
                        border=True,
                    )


def table_height(rows: int) -> int:
    return min(38 + 35 * rows, 388)


def section(title: str, caption: str | None = None) -> None:
    st.subheader(title, anchor=False)
    if caption:
        st.caption(caption)


def plot(figure, key: str | None = None) -> None:
    st.plotly_chart(figure, theme=None, config=charts.CONFIG, key=key)


def unavailable(message: str, *, title: str = "Dados indisponíveis") -> None:
    st.warning(f"**{title}.** {message}", icon=":material/cloud_off:")


def styles() -> None:
    st.html("""<style>
    .st-key-main_navigation [role="tablist"] {
        gap: .5rem; border-bottom: 1px solid #2c2c2a;
    }
    .st-key-main_navigation [role="tab"] {
        padding: .65rem 1rem; border-radius: .5rem .5rem 0 0;
    }
    .st-key-main_navigation [role="tab"][aria-selected="true"] {
        background: #182332; color: #81b7ff;
    }
    [data-testid="stMetricValue"], [data-testid="stMetricValue"] > div {
        font-size: 1.75rem; white-space: normal !important; overflow-wrap: anywhere;
        text-overflow: clip !important;
    }
    [data-testid="stMetricLabel"] p { white-space: normal; }
    [data-testid="stIconMaterial"], .material-symbols-rounded,
    span[role="img"][style*="Material Symbols"] {
        font-variation-settings: "FILL" 1, "wght" 500, "GRAD" 0, "opsz" 24 !important;
    }
    </style>""")
