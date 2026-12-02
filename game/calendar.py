"""Viradas de dia do jogo, portadas dos módulos do próprio jogo.

- Passe de Batalha (/shared/passe-batalha.mjs): dia = floor((ms − 3h) / 24h), vira às 00:00 de Brasília.
- Prey e dia sazonal (/shared/dia-sazonal.mjs): chave = data de (ms + 3h), vira às 18:00 de Brasília.
Todas as funções recebem a hora do servidor em ms (GameState.server_now_ms).
"""
from __future__ import annotations

from datetime import datetime, timezone

HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
PASSE_FUSO_MS = 3 * HOUR_MS
PASSE_DIAS = 30
PASSE_NIVEL_MIN = 10
# DESLOCAMENTO_MS do jogo = FUSO_BRASILIA (3h) − ANTECIPACAO_SAZONAL (6h) = −3h
SAZONAL_DESLOCAMENTO_MS = 3 * HOUR_MS - 6 * HOUR_MS


def passe_day(ms: float) -> int:
    return int((ms - PASSE_FUSO_MS) // DAY_MS)


def passe_day_start(day: int) -> float:
    return day * DAY_MS + PASSE_FUSO_MS


def passe_status(passe: dict | None, now_ms: float) -> dict:
    """Porta de degrauDeHoje + a parte VIP de estadoDoPasse."""
    p = passe or {}
    hoje = passe_day(now_ms)
    ultimo = p.get("ultimo")
    degrau = int(p.get("degrau") or 0)
    if not isinstance(ultimo, (int, float)) or degrau < 1:
        st = {"degrau": 1, "claimed_today": False, "broke": False}
    elif int(ultimo) == hoje:
        st = {"degrau": degrau, "claimed_today": True, "broke": False}
    elif int(ultimo) == hoje - 1:
        st = {"degrau": 1 if degrau >= PASSE_DIAS else degrau + 1, "claimed_today": False, "broke": False}
    else:
        st = {"degrau": 1, "claimed_today": False, "broke": True}
    vip_ativo = (p.get("vipAte") or 0) > now_ms
    st["vip_pending"] = bool(vip_ativo and st["claimed_today"] and p.get("ultimoVip") != hoje)
    st["next_reset_ms"] = passe_day_start(hoje + 1)
    return st


def prey_day_key(ms: float) -> str:
    """chaveDoDiaSazonal: o 'dia' que o Prey usa (vira às 18:00 de Brasília)."""
    return datetime.fromtimestamp((ms - SAZONAL_DESLOCAMENTO_MS) / 1000, tz=timezone.utc).date().isoformat()


def prey_next_reset_ms(ms: float) -> float:
    inicio = ((ms - SAZONAL_DESLOCAMENTO_MS) // DAY_MS) * DAY_MS + SAZONAL_DESLOCAMENTO_MS
    return inicio + DAY_MS
