"""Formatação pt-BR usada em KPIs, tabelas, textos e gráficos."""

from __future__ import annotations

import pandas as pd

MINUS = "−"


def _missing(value) -> bool:
    return value is None or (not isinstance(value, str) and pd.isna(value))


def number(value, decimals: int = 0) -> str:
    if _missing(value):
        return "—"
    value = round(float(value), decimals) or 0.0  # sem "−0,0"
    text = f"{value:,.{decimals}f}"
    return (
        text.replace(",", "X").replace(".", ",").replace("X", ".").replace("-", MINUS)
    )


def count(value, singular: str, plural: str) -> str:
    """Quantidade com a palavra concordando: 1 → "1 corrida", 3 → "3 corridas"."""
    value = int(value)
    return f"{number(value)} {singular if value == 1 else plural}"


def compact(value) -> str:
    """Sem casas decimais quando inteiro, senão uma: 4.0 → "4", 2.5 → "2,5"."""
    if _missing(value):
        return "—"
    return number(value, 0 if float(value).is_integer() else 1)


def points(value) -> str:
    return compact(value)


def percent(value, decimals: int = 1) -> str:
    return "—" if _missing(value) else number(float(value) * 100, decimals) + "%"


def pp(value, decimals: int = 1) -> str:
    """Variação já em pontos percentuais: 6.24 → "+6,2 pp"."""
    if _missing(value):
        return "—"
    rounded = round(float(value), decimals)
    sign = "+" if rounded > 0 else ""
    return f"{sign}{number(rounded, decimals)} pp"


def signed_number(value, decimals: int = 3) -> str:
    """Decimal com sinal: 0.437 → "+0,437", -0.015 → "−0,015", 0 → "0,000"."""
    if _missing(value):
        return "—"
    rounded = round(float(value), decimals) or 0.0
    return ("+" if rounded > 0 else "") + number(rounded, decimals)


def signed(value) -> str:
    """Inteiro com sinal: 2 → "+2", -1 → "−1", 0 → "0"."""
    if _missing(value):
        return "—"
    value = int(value)
    return f"+{value}" if value > 0 else number(value)


def rank_change(value) -> str:
    """Δ de posição (positivo = subiu): 2 → "▲ 2", −1 → "▼ 1", 0 → "–"."""
    if _missing(value):
        return ""
    value = int(value)
    if value > 0:
        return f"▲ {value}"
    return f"▼ {-value}" if value < 0 else "–"


def seconds(value) -> str:
    """Intervalo em segundos: 13.773 → "13,8 s"; 75.3 → "1:15,3"."""
    if _missing(value):
        return "—"
    value = float(value)
    if value < 60:
        return f"{number(value, 1)} s"
    minutes, rest = divmod(value, 60)
    return f"{int(minutes)}:{number(rest, 1).zfill(4)}"


def duration(value) -> str:
    """Tempo total de prova: 6052.554 → "1:40:52"."""
    if _missing(value):
        return "—"
    total = round(float(value))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}"


def day(value) -> str:
    return "—" if _missing(value) else pd.Timestamp(value).strftime("%d/%m/%Y")


def day_month(value) -> str:
    return "—" if _missing(value) else pd.Timestamp(value).strftime("%d/%m")


def ordinal(value) -> str:
    return "—" if _missing(value) else f"{int(value)}º"


_PARTICLES = {
    "de",
    "da",
    "di",
    "do",
    "dos",
    "del",
    "der",
    "van",
    "von",
    "la",
    "le",
    "du",
}
_SUFFIXES = {"jr", "jr.", "sr", "sr."}


def short_name(full_name) -> str:
    """Inicial do primeiro nome + sobrenome: "Andrea Kimi Antonelli" → "A. Antonelli",
    "Pedro de la Rosa" → "P. de la Rosa", "Nelson Piquet Jr." → "N. Piquet Jr."."""
    parts = str(full_name).split()
    if len(parts) < 2:
        return str(full_name)
    start = len(parts) - 1
    if parts[start].lower() in _SUFFIXES and start > 1:
        start -= 1
    while start > 1 and parts[start - 1].lower() in _PARTICLES:
        start -= 1
    return f"{parts[0][0]}. {' '.join(parts[start:])}"


def event_short(name) -> str:
    """ "Miami Grand Prix" → "Miami"."""
    text = str(name or "").strip()
    for suffix in (" Grand Prix", " GP"):
        if text.endswith(suffix) and len(text) > len(suffix):
            return text[: -len(suffix)]
    return text


def round_label(round_number, event) -> str:
    """ "R05 · Miami": rótulo curto e estável de uma etapa (também usado na URL)."""
    return f"R{int(round_number):02d} · {event_short(event)}"
