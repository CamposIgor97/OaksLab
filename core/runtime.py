"""Motor do bot rodando numa thread própria, com o seu loop asyncio.

A interface (Qt) vive na thread principal e só conversa com o motor por aqui:
`start_instance`, `stop_instance`, `shutdown`. O Playwright é aberto uma vez e
compartilhado pelas instâncias.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import Future

from playwright.async_api import Playwright, async_playwright

from core.config import AppConfig
from core.instance import Instance, InstanceListener

log = logging.getLogger(__name__)


class BotRuntime:
    def __init__(self, cfg: AppConfig, listener: InstanceListener, headless: bool = False) -> None:
        self.cfg = cfg
        self.listener = listener
        self.headless = headless
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="bot-runtime", daemon=True)
        self._pw_cm = None
        self._pw: Playwright | None = None
        self.instances: dict[str, Instance] = {
            ic.id: Instance(cfg, ic, listener, headless=headless) for ic in cfg.instances
        }

    # ---- thread ----
    def start(self) -> None:
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coro) -> Future:
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    # ---- comandos (chamados pela interface) ----
    def start_instance(self, instance_id: str, host_hwnd: int | None = None) -> Future:
        return self.submit(self._start_instance(instance_id, host_hwnd))

    def stop_instance(self, instance_id: str) -> Future:
        return self.submit(self.instances[instance_id].stop())

    def set_instance_zoom(self, instance_id: str, percent: int) -> Future:
        return self.submit(self.instances[instance_id].set_zoom(percent))

    def update_instance_config(self, cfg) -> Future:
        async def apply() -> None:
            self.instances[cfg.id].update_config(cfg)
        return self.submit(apply())

    def shutdown(self, timeout: float = 15.0) -> None:
        try:
            self.submit(self._shutdown()).result(timeout=timeout)
        except Exception:
            log.exception("erro ao encerrar o motor")
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=5)

    # ---- implementação ----
    async def _playwright(self) -> Playwright:
        if self._pw is None:
            self._pw_cm = async_playwright()
            self._pw = await self._pw_cm.start()
        return self._pw

    async def _start_instance(self, instance_id: str, host_hwnd: int | None = None) -> None:
        pw = await self._playwright()
        await self.instances[instance_id].start(pw, host_hwnd)

    async def _shutdown(self) -> None:
        await asyncio.gather(*(i.stop() for i in self.instances.values()), return_exceptions=True)
        if self._pw_cm is not None:
            await self._pw_cm.__aexit__(None, None, None)
            self._pw = self._pw_cm = None
