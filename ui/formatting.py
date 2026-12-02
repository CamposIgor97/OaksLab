"""Formatação de números para a interface (padrão brasileiro)."""
from __future__ import annotations


def num(v) -> str:
    if v is None:
        return "—"
    try:
        return f"{int(v):,}".replace(",", ".")
    except (TypeError, ValueError):
        return str(v)


def short(v) -> str:
    """1.234 → 1,2 mil · 2.500.000 → 2,5 mi · 3.100.000.000 → 3,1 bi"""
    if v is None:
        return "—"
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    for limit, suffix in ((1e9, " bi"), (1e6, " mi"), (1e3, " mil")):
        if abs(v) >= limit:
            return f"{v / limit:.1f}".replace(".", ",") + suffix
    return f"{v:.0f}"


def duration(seconds: float | None) -> str:
    if not seconds:
        return "0 min"
    s = int(seconds)
    h, m = divmod(s // 60, 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"
