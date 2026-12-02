"""Cena da hunt (`campo.init` e `campo`): só o que o bot precisa, os corpos caídos.

Mesmo formato que o cliente do jogo lê (/campo.mjs, Campo.aplicar e Campo.corpos):
- `campo.init` troca a cena inteira; `campo` traz mudanças (`mobs` novos ou alterados, `fora` = slots que saíram);
- cada mob vem com `s` (slot), `n` (nome), `nv` (nível), `x` (caído), `xr` (ms até o corpo sumir)
  e `ch` (chefe da Torre: não aceita bola);
- uma mudança só vale para a cena atual: o campo `sl` dela tem de bater com o do `campo.init`.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Corpse:
    slot: int
    name: str
    level: int
    left_s: float   # segundos até sumir


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


class Field:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.reset()

    def reset(self) -> None:
        self.slug: str | None = None
        self.center = False
        self.tag = None
        self.mobs: dict[int, dict] = {}

    def init(self, msg: dict) -> None:
        self.reset()
        self.slug = msg.get("slug") if isinstance(msg.get("slug"), str) else None
        self.center = bool(msg.get("centro"))
        self.tag = msg.get("sl")
        self._apply(msg)

    def apply(self, msg: dict) -> None:
        if msg.get("sl") != self.tag:
            return  # mudança de outra cena (ex.: sala da praça que já ficou para trás)
        self._apply(msg)

    def _apply(self, msg: dict) -> None:
        now = self.clock()
        for raw in msg.get("mobs") or []:
            if not isinstance(raw, dict) or not _is_int(raw.get("s")):
                continue
            e = self.mobs.setdefault(raw["s"], {"slot": raw["s"]})
            if isinstance(raw.get("n"), str):
                e["name"] = raw["n"]
            if _is_int(raw.get("nv")):
                e["level"] = raw["nv"]
            if "x" in raw:
                e["dead"] = bool(raw["x"])
            if isinstance(raw.get("xr"), (int, float)) and not isinstance(raw.get("xr"), bool):
                e["expires"] = now + raw["xr"] / 1000
            if "ch" in raw:
                e["boss"] = bool(raw["ch"])
        for slot in msg.get("fora") or []:
            self.mobs.pop(slot, None)

    def corpses(self) -> list[Corpse]:
        """Corpos que ainda aceitam bola, do que vai sumir primeiro para o último."""
        now = self.clock()
        out = []
        for e in self.mobs.values():
            if not e.get("dead") or e.get("boss") or "expires" not in e:
                continue
            left = e["expires"] - now
            if left > 0:
                out.append(Corpse(e["slot"], e.get("name") or "?", int(e.get("level") or 0), left))
        return sorted(out, key=lambda c: c.left_s)
