"""Captura: pokebola nos corpos caídos, com o mesmo `ball.throw` do botão manual do jogo.

No jogo, arremessar sozinho ("Lançar até Capturar / sem Parar") é benefício VIP; sem VIP,
automatizar isto pode ir contra as regras do jogo e levar a banimento. O bot não tenta se
esconder: só fica dentro dos limites do próprio jogo:
- um arremesso por corpo (o jogo só aceita um; errou, o corpo some);
- nunca mais rápido que a automação VIP do jogo (1,2 s entre arremessos), além do limite
  de ações da conta (core/actions.py RateLimiter);
- se o jogo recusar ou não responder, para e espera cada vez mais (1, 2, 4… até 30 min).

Quais corpos: `CatchConfig.targets` — só espécies que faltam na Pokédex, todos, ou as escolhidas.
"""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from bot.modes import busy_elsewhere
from bot.tasks import Ctx, Task
from core.config import CatchConfig, InstanceConfig
from core.field import Corpse
from core.state import GameState

THROW_GAP_S = 1.2        # o mesmo intervalo da automação VIP do jogo; nunca menos
MIN_LEFT_S = 1.5         # corpo prestes a sumir: a bola pode chegar tarde
ACK_TIMEOUT_S = 6.0      # sem o evento `bola` nesse tempo, o arremesso não valeu
MAX_UNANSWERED = 3       # tantos arremessos seguidos sem resposta → para e espera
MAX_THROWS_PER_TICK = 2  # o motor tica a cada 3 s: 2 arremessos com 1,2 s entre eles cabem


def is_target(name: str, cc: CatchConfig, state: GameState) -> bool:
    if cc.targets == "all":
        return True
    sid = state.species_id(name)
    if sid is None:
        return False  # espécie desconhecida: não dá para olhar a Pokédex, então não gasta bola
    caught = state.caught(sid) > 0
    if cc.targets == "uncaught":
        return not caught
    if sid not in cc.species_ids:
        return False
    return not (cc.species_until_caught and caught)


def pick_ball(ball_ids: list[int], balls: dict[int, int], in_flight: dict[int, int] | None = None) -> int | None:
    """A primeira bola permitida que ainda tem na mochila (descontando as que já estão no ar)."""
    in_flight = in_flight or {}
    for bid in ball_ids:
        if balls.get(int(bid), 0) - in_flight.get(int(bid), 0) > 0:
            return int(bid)
    return None


def pick_corpse(corpses: list[Corpse], cc: CatchConfig, state: GameState, skip: set[int]) -> Corpse | None:
    """O alvo que vai sumir primeiro e ainda dá tempo de acertar."""
    for c in corpses:  # já vem do que some antes para o que some depois
        if c.slot in skip or c.left_s < MIN_LEFT_S:
            continue
        if is_target(c.name, cc, state):
            return c
    return None


class CatchTask(Task):
    key = "catch"
    label = "Captura"

    def __init__(self, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        super().__init__()
        self._sleep = sleep
        self._thrown: dict[int, float] = {}               # slot -> até quando o corpo existe (não repetir)
        self._awaiting: dict[int, tuple[float, int]] = {}  # slot -> (prazo da resposta, bola)
        self._unanswered = 0
        self._last_throw = -1e9
        self.throws = 0
        self.catches = 0

    def enabled(self, cfg: InstanceConfig) -> bool:
        return cfg.catch.enabled

    def disabled_text(self, cfg: InstanceConfig) -> str:
        return "desligado"

    # ---- respostas do jogo ----
    def on_events(self, events: list[dict], ctx_log: Callable[[str], None]) -> None:
        for e in events or []:
            if not isinstance(e, dict):
                continue
            k = e.get("k")
            if k == "bola":
                self._awaiting.pop(e.get("slot"), None)
                self._unanswered = 0
            elif k == "capturado":
                self.catches += 1

    def on_error(self, chave: str, texto: str, now: float) -> None:
        self._awaiting.clear()
        super().on_error(chave, texto, now)

    # ---- decisão ----
    def _next(self, cc: CatchConfig, state: GameState, field) -> tuple[int | None, Corpse | None]:
        in_flight: dict[int, int] = {}
        for _deadline, ball in self._awaiting.values():
            in_flight[ball] = in_flight.get(ball, 0) + 1
        ball = pick_ball(cc.ball_ids, state.balls, in_flight)
        if ball is None:
            return None, None
        return ball, pick_corpse(field.corpses(), cc, state, set(self._thrown) | set(self._awaiting))

    async def run(self, ctx: Ctx) -> None:
        now = ctx.now
        for slot, (deadline, _ball) in list(self._awaiting.items()):
            if now >= deadline:
                del self._awaiting[slot]
                self._unanswered += 1
        if self._unanswered >= MAX_UNANSWERED:
            self._unanswered = 0
            self.fail(now, "o jogo não respondeu aos arremessos; tento de novo mais tarde")
            return
        self._thrown = {s: t for s, t in self._thrown.items() if t > now}

        state, cc, field = ctx.state, ctx.cfg.catch, ctx.field
        busy = busy_elsewhere(state)
        in_safari = busy == "no Safari"    # no Safari a bola é a de sempre; Boss, Arena Mística e Casa não
        if busy and not in_safari:
            self.status = f"pausado: conta {busy}"
            return
        if field is None or state.in_center or field.center or (not state.hunt_slug and not in_safari):
            self.status = "fora de hunt"
            return
        if not cc.ball_ids:
            self.status = "nenhuma bola escolhida em Configurar → Captura"
            return

        sent = 0
        while sent < MAX_THROWS_PER_TICK:
            if not sent and now - self._last_throw < THROW_GAP_S:
                break
            ball, corpse = self._next(cc, state, field)
            if ball is None:
                self.status = "sem bolas escolhidas na mochila"
                return
            if corpse is None:
                break
            if sent:  # só espera se tem mesmo outro corpo; depois olha de novo (a cena pode ter mudado)
                await self._sleep(THROW_GAP_S)
                now += THROW_GAP_S
                ball, corpse = self._next(cc, state, field)
                if ball is None or corpse is None:
                    break
            if not await ctx.api.throw_ball(ball, corpse.slot):
                self.fail(now, "não consegui arremessar; tento de novo mais tarde")
                return
            self._thrown[corpse.slot] = now + corpse.left_s
            self._awaiting[corpse.slot] = (now + ACK_TIMEOUT_S, ball)
            self._last_throw = now
            self.throws += 1
            sent += 1
        self.status = f"{self.throws} arremessos · {self.catches} capturas" + ("" if sent else " · esperando corpo")
