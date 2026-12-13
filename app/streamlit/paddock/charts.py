"""Figuras Plotly sobre o template escuro "paddock" (renderizadas com `theme=None`).

Convenções: azul (ACCENT) = aumento/positivo, laranja (NEGATIVE) = queda/negativo; linhas
de pilotos usam a cor da equipe e companheiros diferem por traço **e** símbolo.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio

from paddock import fmt, theme
from paddock.theme import (
    ACCENT,
    AXIS,
    BRONZE,
    FONT,
    GOLD,
    GRID,
    INK,
    INK_2,
    MUTED,
    NEGATIVE,
    SERIES,
    SILVER,
    SURFACE,
    SURFACE_RAISED,
    WARNING,
)

pio.templates["paddock"] = go.layout.Template(
    layout={
        "font": {"family": FONT, "size": 12, "color": INK_2},
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
        "colorway": SERIES,
        "separators": ",.",
        "margin": {"l": 8, "r": 16, "t": 28, "b": 8},
        "hoverlabel": {
            "bgcolor": SURFACE_RAISED,
            "bordercolor": AXIS,
            "font": {"family": FONT, "color": INK},
        },
        "legend": {
            "orientation": "h",
            "x": 0,
            "y": 1.02,
            "yanchor": "bottom",
            "bgcolor": "rgba(0,0,0,0)",
            "font": {"color": INK_2},
        },
        "xaxis": {
            "showgrid": False,
            "zeroline": False,
            "linecolor": AXIS,
            "tickcolor": AXIS,
            "color": MUTED,
            "automargin": True,
            "title": {"font": {"size": 11, "color": MUTED}},
        },
        "yaxis": {
            "gridcolor": GRID,
            "zeroline": False,
            "color": MUTED,
            "automargin": True,
            "title": {"font": {"size": 11, "color": MUTED}},
        },
    }
)
CONFIG = {"displayModeBar": False, "responsive": True}
SYMBOLS = ("circle", "diamond", "square", "triangle-up")
LABEL_PX = 15  # altura de um rótulo de fim de linha, em pixels


def _figure(height: int) -> go.Figure:
    # Fundos explícitos: o Streamlit preenche os que vêm só do template.
    return go.Figure(
        layout={
            "template": "paddock",
            "height": height,
            "paper_bgcolor": "rgba(0,0,0,0)",
            "plot_bgcolor": "rgba(0,0,0,0)",
        }
    )


def spread(values: list[float], gap: float) -> list[float]:
    """Afasta rótulos para ficarem a pelo menos `gap` um do outro.

    Preserva a ordem e minimiza o deslocamento total (blocos de rótulos colados ficam
    centrados nas posições desejadas), como numa regressão isotônica.
    """
    numbers = [float(value) for value in values]
    if gap <= 0 or len(numbers) < 2:
        return numbers
    order = sorted(range(len(numbers)), key=lambda index: (numbers[index], index))
    blocks: list[list[float]] = []  # [quantidade, soma de (desejada − k·gap)]
    for index in order:
        blocks.append([1, numbers[index]])
        while len(blocks) > 1:
            count_prev, total_prev = blocks[-2]
            count, total = blocks[-1]
            if total_prev / count_prev + count_prev * gap <= total / count + 1e-12:
                break
            blocks[-2] = [
                count_prev + count,
                total_prev + total - count * count_prev * gap,
            ]
            blocks.pop()
    result = [0.0] * len(numbers)
    position = 0
    for count, total in blocks:
        start = total / count
        for offset in range(int(count)):
            result[order[position]] = start + offset * gap
            position += 1
    return result


def identity_styles(frame: pd.DataFrame) -> dict[str, tuple[str, str, str]]:
    """Cor, traço e símbolo por piloto.

    Com cores de equipe, companheiros dividem a cor e diferem por traço e símbolo; sem
    cores na fonte (temporadas antigas), cada piloto recebe um slot fixo da paleta.
    """
    drivers = frame.drop_duplicates("driver_id")
    if drivers["color"].eq(theme.FALLBACK_COLOR).all():
        return {
            driver: (
                SERIES[index % len(SERIES)],
                "solid",
                SYMBOLS[index // len(SERIES) % 4],
            )
            for index, driver in enumerate(drivers["driver_id"])
        }
    team = next(name for name in ("team_name", "team") if name in drivers)
    dashes = theme.line_dashes(
        list(drivers[["driver_id", team]].itertuples(index=False))
    )
    return {
        driver: (
            color,
            dashes[driver],
            "circle" if dashes[driver] == "solid" else "diamond",
        )
        for driver, color in zip(drivers["driver_id"], drivers["color"], strict=True)
    }


def _code(row) -> str:
    code = row.get("code") if "code" in row else row.get("abbreviation")
    if isinstance(code, str) and code.strip():
        return code
    name = row.get("driver") if "driver" in row else row.get("driver_name")
    return fmt.short_name(name)


def _end_labels(fig: go.Figure, ends: list[tuple], height: int, span: float) -> None:
    """Rótulos à direita do último ponto de cada linha, afastados sem se sobrepor."""
    usable = max(height - 90, 120)
    positions = spread([end[1] for end in ends], span * LABEL_PX / usable)
    for (x, _, text, color), y in zip(ends, positions, strict=True):
        fig.add_annotation(
            x=x,
            y=y,
            text=text,
            xanchor="left",
            xshift=10,
            showarrow=False,
            font={"color": color, "size": 11},
        )


def title_fight(frame: pd.DataFrame, mode: str) -> go.Figure:
    """Disputa pelo título: `mode` = gap (atrás do líder), points ou rank."""
    height = 440
    fig = _figure(height)
    styles = identity_styles(frame)
    ends = []
    for driver_id, data in frame.groupby("driver_id", sort=False):
        first = data.iloc[0]
        color, dash, symbol = styles[driver_id]
        events = [fmt.event_short(name) for name in data["event_name"]]
        fig.add_trace(
            go.Scatter(
                x=data["round_number"],
                y=data["value"],
                name=first["driver_name"],
                mode="lines+markers",
                line={"color": color, "width": 2, "dash": dash},
                marker={"size": 6, "symbol": symbol},
                customdata=list(zip(events, data["cumulative_points"], strict=True)),
                hovertemplate=(
                    "R%{x} · %{customdata[0]}<br>"
                    + {
                        "gap": "%{y:,.0f} pts atrás do líder",
                        "points": "%{y:,.0f} pts",
                        "rank": "P%{y} · %{customdata[1]:,.0f} pts",
                    }[mode]
                    + "<extra>%{fullData.name}</extra>"
                ),
            )
        )
        last = data.iloc[-1]
        ends.append((last["round_number"], float(last["value"]), _code(last), color))
    values = frame["value"].astype(float)
    _end_labels(fig, ends, height, float(values.max() - values.min()) or 1.0)
    fig.update_layout(showlegend=False, margin={"r": 56})
    last_round = int(frame["round_number"].max())
    fig.update_xaxes(
        title="Rodada",
        tickformat="d",
        tick0=1,
        dtick=1 if last_round <= 12 else 2,
        range=[0.6, last_round + 0.6],
    )
    if mode == "gap":
        fig.update_yaxes(
            title="Pontos atrás do líder", autorange="reversed", rangemode="tozero"
        )
    elif mode == "points":
        fig.update_yaxes(title="Pontos acumulados", rangemode="tozero")
    else:
        fig.update_yaxes(title="Posição no campeonato", autorange="reversed", dtick=1)
    return fig


def constructors(table: pd.DataFrame) -> go.Figure:
    data = table.iloc[::-1]
    fig = _figure(max(240, 28 * len(data) + 40))
    fig.add_trace(
        go.Bar(
            x=data["points"],
            y=data["team"],
            orientation="h",
            # Temporadas antigas não têm cor de equipe: barra única no acento.
            marker={
                "color": data["color"].replace(theme.FALLBACK_COLOR, ACCENT),
                "cornerradius": 3,
            },
            text=[fmt.points(value) for value in data["points"]],
            textposition="outside",
            textfont={"color": INK_2},
            cliponaxis=False,
            hovertemplate="%{y}: %{x:,.0f} pts<extra></extra>",
        )
    )
    fig.update_layout(bargap=0.35, margin={"t": 8, "r": 40})
    fig.update_xaxes(visible=False)
    fig.update_yaxes(showgrid=False, ticklabelstandoff=8)
    return fig


# Mapa de resultados: categoria → (rótulo, cor de fundo, cor do texto)
RESULT_CATEGORIES = {
    "p1": ("Vitória", GOLD, "#141414"),
    "p2": ("2º", SILVER, "#141414"),
    "p3": ("3º", BRONZE, "#141414"),
    "points": ("4º–10º", "#1f4f8a", INK),
    "rest": ("11º ou pior", SURFACE_RAISED, INK_2),
    "out": ("Não completou", "#4a3a30", "#f0c8b4"),
}


def _category(position, label: str) -> str | None:
    if position is not None and not pd.isna(position):
        position = int(position)
        if position <= 3:
            return f"p{position}"
        return "points" if position <= 10 else "rest"
    return "out" if label else None


def results_heatmap(matrix) -> go.Figure:
    """Pilotos (ordem do campeonato) × rodadas; a célula traz a posição ou o status."""
    height = max(260, 24 * len(matrix.drivers) + 70)
    fig = _figure(height)
    hover = [[event for event in matrix.events] for _ in matrix.drivers]
    cells = [
        [
            _category(position, label)
            for position, label in zip(row, labels, strict=True)
        ]
        for row, labels in zip(matrix.positions, matrix.labels, strict=True)
    ]
    for key, (name, color, text_color) in RESULT_CATEGORIES.items():
        z = [[1 if cell == key else None for cell in row] for row in cells]
        if not any(value for row in z for value in row):
            continue
        text = [
            [
                label if cell == key else ""
                for cell, label in zip(row, labels, strict=True)
            ]
            for row, labels in zip(cells, matrix.labels, strict=True)
        ]
        fig.add_trace(
            go.Heatmap(
                z=z,
                x=matrix.rounds,
                y=matrix.drivers,
                text=text,
                texttemplate="%{text}",
                textfont={"color": text_color, "size": 11},
                customdata=hover,
                colorscale=[[0, color], [1, color]],
                showscale=False,
                xgap=2,
                ygap=2,
                hoverongaps=False,
                name=name,
                hovertemplate="%{y} · %{customdata}<br>%{text}<extra></extra>",
            )
        )
    fig.update_layout(margin={"t": 8})
    fig.update_xaxes(side="top", type="category", showline=False, ticks="")
    fig.update_yaxes(
        autorange="reversed",
        type="category",
        showgrid=False,
        ticks="",
        ticklabelstandoff=6,
    )
    return fig


def race_by_race(frame: pd.DataFrame, color: str) -> go.Figure:
    """Haltere grid → chegada por corrida; quem não completou aparece no grid com ×."""
    fig = _figure(340)
    labels = [f"R{int(number):02d}" for number in frame["round_number"]]
    events = [fmt.event_short(name) for name in frame["event_name"]]
    for label, grid, finish in zip(
        labels, frame["official_grid"], frame["official_finish"], strict=True
    ):
        if pd.notna(grid) and pd.notna(finish):
            fig.add_trace(
                go.Scatter(
                    x=[label, label],
                    y=[grid, finish],
                    mode="lines",
                    line={"color": AXIS, "width": 3},
                    hoverinfo="skip",
                    showlegend=False,
                )
            )
    fig.add_trace(
        go.Scatter(
            x=labels,
            y=frame["official_grid"],
            mode="markers",
            name="Largada",
            marker={"size": 9, "color": SURFACE, "line": {"color": MUTED, "width": 2}},
            customdata=events,
            hovertemplate="%{x} · %{customdata}<br>Largou em %{y}º<extra></extra>",
        )
    )
    finished = frame["official_finish"].notna().to_numpy()
    fig.add_trace(
        go.Scatter(
            x=[label for label, ok in zip(labels, finished, strict=True) if ok],
            y=frame.loc[finished, "official_finish"],
            mode="markers",
            name="Chegada",
            marker={"size": 11, "color": color, "line": {"color": SURFACE, "width": 2}},
            customdata=list(
                zip(
                    [event for event, ok in zip(events, finished, strict=True) if ok],
                    frame.loc[finished, "points"],
                    strict=True,
                )
            ),
            hovertemplate="%{x} · %{customdata[0]}<br>Chegou em %{y}º · "
            "%{customdata[1]:,.0f} pts<extra></extra>",
        )
    )
    out = frame[~finished]
    if len(out):
        fig.add_trace(
            go.Scatter(
                x=[f"R{int(number):02d}" for number in out["round_number"]],
                y=out["official_grid"].fillna(1),
                mode="markers",
                name="Não completou",
                marker={
                    "size": 12,
                    "symbol": "x-thin",
                    "line": {"color": NEGATIVE, "width": 2},
                },
                customdata=list(
                    zip(
                        [fmt.event_short(name) for name in out["event_name"]],
                        out["result_status"],
                        strict=True,
                    )
                ),
                hovertemplate="%{x} · %{customdata[0]}<br>%{customdata[1]}<extra></extra>",
            )
        )
    worst = frame[["official_grid", "official_finish"]].max().max(skipna=True)
    worst = int(worst) if pd.notna(worst) else 1
    ticks = list(range(1, worst + 1)) if worst <= 10 else [1, *range(5, worst + 1, 5)]
    fig.update_yaxes(title="Posição", autorange="reversed", tickvals=ticks)
    # Ordem das etapas fixa: o primeiro traço pode não conter todas as categorias.
    fig.update_xaxes(type="category", categoryorder="array", categoryarray=labels)
    return fig


def positions_gained(detail: pd.DataFrame) -> go.Figure:
    """Posições ganhas (grid − chegada) de quem completou, na ordem de chegada."""
    data = detail.dropna(subset=["gained"]).iloc[::-1]
    fig = _figure(max(260, 22 * len(data) + 40))
    fig.add_trace(
        go.Bar(
            x=data["gained"],
            y=[
                f"{int(pos)}º {_code(row)}"
                for pos, (_, row) in zip(
                    data["official_finish"], data.iterrows(), strict=True
                )
            ],
            orientation="h",
            marker={
                "color": [
                    ACCENT if value >= 0 else NEGATIVE for value in data["gained"]
                ],
                "cornerradius": 2,
            },
            text=[fmt.signed(value) if value else "" for value in data["gained"]],
            textposition="outside",
            textfont={"color": INK_2, "size": 11},
            cliponaxis=False,
            customdata=data["official_grid"],
            hovertemplate="%{y}: largou em %{customdata}º<br>%{x:+d} posições<extra></extra>",
        )
    )
    fig.update_layout(bargap=0.3, margin={"t": 8, "r": 32})
    fig.update_xaxes(
        zeroline=True, zerolinecolor=AXIS, showgrid=True, gridcolor=GRID, dtick=5
    )
    fig.update_yaxes(showgrid=False, type="category", ticklabelstandoff=6)
    return fig


def horizontal_bars(
    labels: list[str],
    values: list[float],
    color: str,
    text: list[str],
    height_per: int = 26,
) -> go.Figure:
    """Barras horizontais simples (maior no topo) com rótulo de valor."""
    fig = _figure(max(200, height_per * len(labels) + 40))
    fig.add_trace(
        go.Bar(
            x=list(values)[::-1],
            y=list(labels)[::-1],
            orientation="h",
            marker={"color": color, "cornerradius": 3},
            text=list(text)[::-1],
            textposition="outside",
            textfont={"color": INK_2},
            cliponaxis=False,
            hovertemplate="%{y}: %{text}<extra></extra>",
        )
    )
    fig.update_layout(bargap=0.35, margin={"t": 8, "r": 48})
    fig.update_xaxes(visible=False)
    fig.update_yaxes(showgrid=False, ticklabelstandoff=8)
    return fig


def lines(frame: pd.DataFrame, *, y_title: str, percent: bool = False) -> go.Figure:
    """Linhas por piloto ao longo das rodadas (`value`), com rótulos no fim."""
    height = 340
    fig = _figure(height)
    styles = identity_styles(frame)
    ends = []
    value_format = "%{y:.1%}" if percent else "%{y:,.0f}"
    for driver_id, data in frame.groupby("driver_id", sort=False):
        color, dash, symbol = styles[driver_id]
        first = data.iloc[0]
        fig.add_trace(
            go.Scatter(
                x=data["round_number"],
                y=data["value"],
                name=first["driver_name"],
                mode="lines+markers",
                line={"color": color, "width": 2, "dash": dash},
                marker={"size": 6, "symbol": symbol},
                customdata=[fmt.event_short(name) for name in data["event_name"]],
                hovertemplate=f"R%{{x}} · %{{customdata}}<br>{value_format}"
                "<extra>%{fullData.name}</extra>",
            )
        )
        last = data.iloc[-1]
        ends.append((last["round_number"], float(last["value"]), _code(last), color))
    values = frame["value"].astype(float)
    _end_labels(fig, ends, height, float(values.max() - values.min()) or 1.0)
    fig.update_layout(showlegend=False, margin={"r": 56})
    fig.update_xaxes(title="Rodada", tickformat="d")
    fig.update_yaxes(
        title=y_title, rangemode="tozero", tickformat=".0%" if percent else None
    )
    return fig


def duel(
    rows: pd.DataFrame, names: tuple[str, str], colors: tuple[str, str]
) -> go.Figure:
    """Cabo de guerra: fração de cada piloto em cada métrica do confronto."""
    totals = (rows["mine"] + rows["other"]).replace(0, 1)
    fig = _figure(56 * len(rows) + 60)
    other_color = colors[1] if colors[1] != colors[0] else SERIES[1]
    for column, name, color in (
        ("mine", names[0], colors[0]),
        ("other", names[1], other_color),
    ):
        fig.add_trace(
            go.Bar(
                x=rows[column] / totals,
                y=rows["metric"],
                orientation="h",
                name=name,
                marker={"color": color, "line": {"color": SURFACE, "width": 1}},
                text=[fmt.points(value) for value in rows[column]],
                textposition="inside",
                insidetextanchor="middle",
                textfont={"color": INK, "size": 12},
                customdata=rows[column],
                hovertemplate=f"{name}: %{{customdata:,.0f}}<extra>%{{y}}</extra>",
            )
        )
    fig.add_vline(x=0.5, line={"color": INK_2, "width": 1, "dash": "dot"})
    fig.update_layout(barmode="stack", bargap=0.35, legend={"traceorder": "normal"})
    fig.update_xaxes(visible=False, range=[0, 1])
    fig.update_yaxes(autorange="reversed", showgrid=False, ticklabelstandoff=8)
    return fig


def forest(table: pd.DataFrame) -> go.Figure:
    """Chance de título (ponto) com faixa p10–p90 (linha), maior no topo."""
    data = table.iloc[::-1]
    fig = _figure(max(240, 32 * len(data) + 50))
    has_band = data["lower"].notna().any() if "lower" in data else False
    if has_band:
        fig.add_trace(
            go.Scatter(
                x=data["probability"],
                y=data["driver"],
                mode="markers",
                marker={"size": 0.1, "color": "rgba(0,0,0,0)"},
                error_x={
                    "type": "data",
                    "symmetric": False,
                    "array": (data["upper"] - data["probability"]).clip(lower=0),
                    "arrayminus": (data["probability"] - data["lower"]).clip(lower=0),
                    "color": MUTED,
                    "thickness": 2,
                    "width": 4,
                },
                hoverinfo="skip",
                showlegend=False,
            )
        )
    customdata = list(
        zip(
            data["lower"] if has_band else data["probability"],
            data["upper"] if has_band else data["probability"],
            strict=True,
        )
    )
    fig.add_trace(
        go.Scatter(
            x=data["probability"],
            y=data["driver"],
            mode="markers",
            marker={
                "size": 12,
                "color": data["color"].replace(theme.FALLBACK_COLOR, ACCENT),
                "line": {"color": SURFACE, "width": 2},
            },
            customdata=customdata,
            hovertemplate="%{y}: %{x:.1%}<br>faixa %{customdata[0]:.0%}–%{customdata[1]:.0%}"
            "<extra></extra>"
            if has_band
            else "%{y}: %{x:.1%}<extra></extra>",
            showlegend=False,
        )
    )
    right = data["upper"] if has_band else data["probability"]
    fig.add_trace(
        go.Scatter(
            x=right,
            y=data["driver"],
            mode="text",
            text=["\u2002" + fmt.percent(value) for value in data["probability"]],
            textposition="middle right",
            textfont={"color": INK, "size": 12},
            hoverinfo="skip",
            showlegend=False,
        )
    )
    limit = min(1.0, float(right.max()) * 1.18 + 0.02) if len(right) else 1.0
    fig.update_layout(margin={"t": 8, "r": 24})
    fig.update_xaxes(tickformat=".0%", showgrid=True, gridcolor=GRID, range=[0, limit])
    fig.update_yaxes(showgrid=False, ticklabelstandoff=8, type="category")
    return fig


def trajectory(frame: pd.DataFrame, ref, final: str | None = None) -> go.Figure:
    """Chance ao longo da temporada; linha vertical na data escolhida."""
    height = 380
    fig = _figure(height)
    styles = identity_styles(frame)
    ends = []
    for driver_id, data in frame.groupby("driver_id", sort=False):
        color, dash, symbol = styles[driver_id]
        first = data.iloc[0]
        band = list(zip(data["label"], data["lower"], data["upper"], strict=True))
        fig.add_trace(
            go.Scatter(
                x=data["dt_ref"],
                y=data["probability"],
                name=first["driver"],
                mode="lines+markers",
                line={
                    "color": color,
                    "width": 2.5 if driver_id == final else 2,
                    "dash": dash,
                },
                marker={"size": 6, "symbol": symbol},
                customdata=band,
                hovertemplate="%{customdata[0]}<br>%{y:.1%} (faixa %{customdata[1]:.0%}–"
                "%{customdata[2]:.0%})<extra>%{fullData.name}</extra>",
            )
        )
        last = data.iloc[-1]
        label = _code(last) + (" ★" if driver_id == final else "")
        ends.append((last["dt_ref"], float(last["probability"]), label, color))
    _end_labels(fig, ends, height, float(frame["probability"].max()) or 1.0)
    reference = pd.Timestamp(ref)
    fig.add_shape(
        type="line",
        x0=reference,
        x1=reference,
        y0=0,
        y1=1,
        yref="paper",
        line={"color": INK_2, "width": 1, "dash": "dot"},
    )
    fig.update_layout(showlegend=False, margin={"r": 64})
    fig.update_yaxes(title="Chance de título", tickformat=".0%", rangemode="tozero")
    fig.update_xaxes(tickformat="%d/%m", hoverformat="%d/%m/%Y")
    return fig


def diverging(
    labels: list[str], values: list[float], text: list[str], *, unit: str = ""
) -> go.Figure:
    """Barras divergentes: positivo em azul, negativo em laranja (maior alta no topo)."""
    fig = _figure(max(200, 30 * len(labels) + 40))
    fig.add_trace(
        go.Bar(
            x=values,
            y=labels,
            orientation="h",
            marker={
                "color": [ACCENT if value >= 0 else NEGATIVE for value in values],
                "cornerradius": 3,
            },
            text=text,
            textposition="outside",
            textfont={"color": INK_2},
            cliponaxis=False,
            hovertemplate="%{y}: %{text}<extra></extra>",
        )
    )
    fig.update_layout(bargap=0.35, margin={"t": 8, "l": 8, "r": 56})
    fig.update_xaxes(
        zeroline=True,
        zerolinecolor=AXIS,
        showgrid=True,
        gridcolor=GRID,
        ticksuffix=unit,
    )
    fig.update_yaxes(showgrid=False, ticklabelstandoff=8, type="category")
    return fig


def contributions(
    labels: list[str], values: list[float], hover: list[str], text: list[str]
) -> go.Figure:
    """SHAP: barras para a direita aumentam a chance; para a esquerda, reduzem."""
    values = [float(value) for value in values]
    fig = _figure(max(220, 28 * len(labels) + 50))
    fig.add_trace(
        go.Bar(
            x=values[::-1],
            y=list(labels)[::-1],
            orientation="h",
            marker={
                "color": [ACCENT if value >= 0 else NEGATIVE for value in values[::-1]],
                "cornerradius": 3,
            },
            text=list(text)[::-1],
            textposition="outside",
            textfont={"color": INK_2},
            cliponaxis=False,
            customdata=list(hover)[::-1],
            hovertemplate="%{y}<br>%{customdata}<extra></extra>",
        )
    )
    low, high = min(0.0, *values), max(0.0, *values)
    span = (high - low) or 1.0
    fig.update_layout(bargap=0.3, margin={"t": 8})
    fig.update_xaxes(
        range=[
            low - span * (0.22 if low < 0 else 0.02),
            high + span * (0.22 if high > 0 else 0.02),
        ],
        zeroline=True,
        zerolinecolor=INK_2,
        zerolinewidth=1,
        showgrid=True,
        gridcolor=GRID,
    )
    fig.update_yaxes(showgrid=False, ticklabelstandoff=8, type="category")
    return fig


def _share(value: float) -> str:
    """Fração da importância: vazio quando nula, "<1%" quando arredondaria para zero."""
    if not value or pd.isna(value):
        return ""
    return "<1%" if value < 0.005 else fmt.percent(value, 0)


def importance_matrix(matrix: pd.DataFrame) -> go.Figure:
    """Família × janela: fração da importância total."""
    fig = _figure(max(220, 34 * len(matrix) + 60))
    values = matrix.to_numpy(dtype=float)
    fig.add_trace(
        go.Heatmap(
            z=values,
            x=[f"{window} rodadas" for window in matrix.columns],
            y=list(matrix.index),
            text=[[_share(value) for value in row] for row in values],
            texttemplate="%{text}",
            textfont={"size": 11},
            colorscale=[[0, SURFACE_RAISED], [0.5, "#24578f"], [1, "#6aa7ee"]],
            zmin=0,
            showscale=False,
            xgap=2,
            ygap=2,
            hovertemplate="%{y} · %{x}: %{z:.1%}<extra></extra>",
        )
    )
    fig.update_layout(margin={"t": 8})
    fig.update_xaxes(side="top", showline=False, ticks="")
    fig.update_yaxes(
        autorange="reversed", showgrid=False, ticks="", ticklabelstandoff=6
    )
    return fig


def backtests(frame: pd.DataFrame, highlight: int | None = None) -> go.Figure:
    """Acerto do favorito do modelo × baseline por temporada de validação."""
    fig = _figure(320)
    for column, name, color in (
        ("top1_accuracy", "Modelo", ACCENT),
        ("baseline_accuracy", "Baseline: mais pontos em 20 rodadas", MUTED),
    ):
        if column in frame:
            fig.add_trace(
                go.Bar(
                    x=frame["season"],
                    y=frame[column],
                    name=name,
                    marker={"color": color, "cornerradius": 2},
                    hovertemplate="%{x}: %{y:.0%}<extra>" + name + "</extra>",
                )
            )
    if highlight is not None and frame["season"].eq(highlight).any():
        fig.add_vrect(
            x0=highlight - 0.5,
            x1=highlight + 0.5,
            fillcolor=INK,
            opacity=0.06,
            line_width=0,
            layer="below",
        )
    fig.update_layout(barmode="group", bargap=0.3, bargroupgap=0.08)
    fig.update_xaxes(tickformat="d", dtick=1)
    fig.update_yaxes(title="Acerto do favorito", tickformat=".0%", range=[0, 1.05])
    return fig


def calibration(points: pd.DataFrame) -> go.Figure:
    fig = _figure(320)
    fig.add_trace(
        go.Scatter(
            x=[0, 1],
            y=[0, 1],
            mode="lines",
            line={"color": AXIS, "width": 1, "dash": "dot"},
            hoverinfo="skip",
            showlegend=False,
        )
    )
    fig.add_trace(
        go.Scatter(
            x=points["predicted"],
            y=points["observed"],
            mode="lines+markers",
            line={"color": ACCENT, "width": 2},
            marker={"size": 7},
            hovertemplate="previsto %{x:.0%} · observado %{y:.0%}<extra></extra>",
            showlegend=False,
        )
    )
    fig.update_xaxes(title="Probabilidade prevista", tickformat=".0%", range=[0, 1])
    fig.update_yaxes(title="Frequência observada", tickformat=".0%", range=[0, 1])
    return fig


def career(frame: pd.DataFrame) -> go.Figure:
    fig = _figure(280)
    fig.add_trace(
        go.Scatter(
            x=frame["season"],
            y=frame["rank"],
            # Rótulos só em carreiras curtas; nas longas, o hover dá a posição.
            mode="lines+markers+text" if len(frame) <= 10 else "lines+markers",
            text=[fmt.ordinal(rank) for rank in frame["rank"]],
            textposition="top center",
            textfont={"color": INK_2, "size": 11},
            line={"color": ACCENT, "width": 2},
            marker={"size": 8},
            customdata=list(zip(frame["team"], frame["points"], strict=True)),
            hovertemplate="%{x} · %{customdata[0]}<br>%{y}º · %{customdata[1]:,.0f} pts"
            "<extra></extra>",
        )
    )
    fig.update_xaxes(
        title="Temporada", tickformat="d", dtick=1 if len(frame) < 14 else None
    )
    worst = int(frame["rank"].max())
    ticks = list(range(1, worst + 1)) if worst <= 6 else [1, *range(5, worst + 1, 5)]
    fig.update_yaxes(title="Posição final", range=[worst + 0.7, 0.4], tickvals=ticks)
    return fig


COVERAGE_COLORS = {"completa": ACCENT, "parcial": WARNING, "em andamento": "#199e70"}


def coverage(frame: pd.DataFrame) -> go.Figure:
    """Corridas por temporada (cor = situação) com as sprints empilhadas."""
    fig = _figure(300)
    for status, data in frame.groupby("status", sort=False):
        fig.add_trace(
            go.Bar(
                x=data["season"],
                y=data["races"],
                name=f"Corridas · {status}",
                marker={"color": COVERAGE_COLORS.get(status, MUTED), "cornerradius": 2},
                hovertemplate="%{x}: %{y} corridas<extra>" + status + "</extra>",
            )
        )
    sprints = frame[frame["sprints"].gt(0)]
    if len(sprints):
        fig.add_trace(
            go.Bar(
                x=sprints["season"],
                y=sprints["sprints"],
                name="Sprints",
                marker={"color": "#9085e9", "cornerradius": 2},
                hovertemplate="%{x}: %{y} sprints<extra></extra>",
            )
        )
    fig.update_layout(barmode="stack", bargap=0.25)
    fig.update_xaxes(tickformat="d")
    fig.update_yaxes(title="Sessões no Bronze")
    return fig
