"""Números da sessão (XP/h, ouro/h, abates/h...), no geral e por hunt.

Os valores saem dos eventos de batalha do servidor (`batalha.ev[]`):
- `morte` com quem == "selvagem": xpTreinador, xpPokemon, ouro (já com o bônus de loot)
- `capturado`: pokemon (com .shiny)
- `morte` com quem == "jogador": um pokemon nosso desmaiou
- `morte` com quem == "treinador": nocaute do treinador (ex.: desistir do combate), com `xpPerdido`

A medição por hunt é o que a fase 3 vai usar para escolher a melhor hunt na prática.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class Counters:
    seconds: float = 0.0
    kills: int = 0
    xp_trainer: int = 0
    xp_pokemon: int = 0
    gold: int = 0
    captures: int = 0
    shinies: int = 0
    faints: int = 0
    knockouts: int = 0
    xp_lost: int = 0

    def per_hour(self, value: float) -> float:
        return value * 3600.0 / self.seconds if self.seconds >= 1 else 0.0

    def rates(self) -> dict[str, float]:
        return {
            "kills_h": self.per_hour(self.kills),
            "xp_trainer_h": self.per_hour(self.xp_trainer),
            "xp_pokemon_h": self.per_hour(self.xp_pokemon),
            "gold_h": self.per_hour(self.gold),
            "captures_h": self.per_hour(self.captures),
        }


@dataclass
class SessionStats:
    clock: callable = time.monotonic
    total: Counters = field(default_factory=Counters)
    by_hunt: dict[str, Counters] = field(default_factory=dict)
    _hunt: str | None = None
    _hunting: bool = False
    _last_tick: float | None = None

    def reset(self) -> None:
        self.total = Counters()
        self.by_hunt.clear()
        self._last_tick = self.clock()

    # ---- tempo ----
    def set_location(self, hunt_slug: str | None, in_center: bool) -> None:
        """Chamado a cada atualização de estado. Só conta tempo enquanto está numa hunt."""
        self.tick()
        self._hunt = hunt_slug
        self._hunting = bool(hunt_slug) and not in_center

    def pause(self) -> None:
        """Conta fora do ar: o intervalo até o próximo tique não entra no tempo de hunt."""
        self._last_tick = None

    def tick(self) -> None:
        now = self.clock()
        if self._last_tick is not None and self._hunting:
            dt = now - self._last_tick
            self.total.seconds += dt
            self._current().seconds += dt
        self._last_tick = now

    # ---- eventos ----
    def on_battle_events(self, events: list[dict]) -> None:
        for e in events or []:
            k = e.get("k")
            if k == "morte":
                if e.get("quem") == "selvagem":
                    if e.get("safari"):
                        continue  # safari não dá XP nem ouro
                    self._add(
                        kills=1,
                        xp_trainer=_num(e.get("xpTreinador", e.get("xp"))),
                        xp_pokemon=_num(e.get("xpPokemon", e.get("xp"))),
                        gold=_num(e.get("ouro")),
                    )
                elif e.get("quem") == "treinador":
                    self._add(knockouts=1)
                else:
                    self._add(faints=1)
            elif k == "xpPerdido":
                self._add(xp_lost=_num(e.get("qtd")))
            elif k == "capturado":
                shiny = bool((e.get("pokemon") or {}).get("shiny"))
                self._add(captures=1, shinies=int(shiny))

    def _add(self, **values: int) -> None:
        for c in (self.total, self._current()):
            for name, v in values.items():
                setattr(c, name, getattr(c, name) + v)

    def _current(self) -> Counters:
        key = self._hunt or "(sem hunt)"
        if key not in self.by_hunt:
            self.by_hunt[key] = Counters()
        return self.by_hunt[key]


def _num(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0
