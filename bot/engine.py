"""Motor de tarefas de uma conta: a cada tique roda as tarefas ligadas, na ordem.

Só age com a conta online, o jogo já carregado (welcome) e a chave geral
`actions_enabled` ligada. Um erro do jogo que chega logo depois de uma ação é
atribuído à tarefa que a enviou, que então espera mais antes de tentar de novo.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable, Protocol

from bot.api import GameApi
from bot.tasks import Ctx, Task, default_tasks
from core.config import InstanceConfig
from core.state import GameState
from game.catalog import ShopEntry

log = logging.getLogger(__name__)


class EngineHost(Protocol):
    state: GameState
    cfg: InstanceConfig

    def is_online(self) -> bool: ...
    async def send(self, msg: dict) -> bool: ...
    def shop(self) -> list[ShopEntry]: ...
    def _log(self, text: str) -> None: ...


class BotEngine:
    TICK_S = 3.0
    ERROR_WINDOW_S = 5.0

    def __init__(self, host: EngineHost, tasks: list[Task] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.host = host
        self.tasks = tasks if tasks is not None else default_tasks()
        self.clock = clock
        self.api = GameApi(self._send)
        self._current: Task | None = None
        self._last_sender: tuple[Task, float] | None = None

    async def run(self) -> None:
        while True:
            await asyncio.sleep(self.TICK_S)
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("erro no motor de tarefas")

    def active(self) -> bool:
        h = self.host
        return h.is_online() and h.cfg.actions_enabled and h.state.welcomed

    async def tick(self) -> None:
        cfg = self.host.cfg
        for task in self.tasks:
            if not task.enabled(cfg):
                task.status = task.disabled_text(cfg)
        if not self.active():
            return
        now = self.clock()
        ctx = Ctx(
            state=self.host.state, cfg=cfg, api=self.api, shop=self.host.shop(),
            now=now, server_ms=self.host.state.server_now_ms(), log=self.host._log,
            ranking=list(getattr(self.host, "ranking", None) or []),
            ranking_age_s=self.host.ranking_age_s() if hasattr(self.host, "ranking_age_s") else 0.0,
        )
        for task in self.tasks:
            if not task.enabled(cfg) or now < task.retry_at:
                continue
            self._current = task
            try:
                await task.run(ctx)
            except Exception:
                log.exception("tarefa %s falhou", task.key)
                task.fail(now, "erro interno (detalhes em data/logs/bot.log)")
            finally:
                self._current = None

    async def _send(self, msg: dict) -> bool:
        ok = await self.host.send(msg)
        if ok and self._current is not None:
            self._last_sender = (self._current, self.clock())
        return ok

    # ---- respostas do jogo (chamadas pela instância) ----
    def on_server_error(self, chave: str, texto: str) -> None:
        if not self._last_sender:
            return
        task, sent_at = self._last_sender
        now = self.clock()
        if now - sent_at <= self.ERROR_WINDOW_S:
            task.on_error(chave, texto, now)
            self._last_sender = None

    def on_battle_events(self, events: list[dict]) -> None:
        for task in self.tasks:
            task.on_events(events, self.host._log)

    def on_message(self, msg: dict) -> None:
        for task in self.tasks:
            task.on_message(msg, self.host._log)

    def statuses(self) -> list[dict]:
        cfg = self.host.cfg
        return [
            {"key": t.key, "label": t.label, "status": t.status, "enabled": t.enabled(cfg)}
            for t in self.tasks
        ]
