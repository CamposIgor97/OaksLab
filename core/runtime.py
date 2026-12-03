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
        self._shutdown_future: Future | None = None
        self._pw_cm = None
        self._pw: Playwright | None = None
        self._pw_lock = asyncio.Lock()  # "Iniciar contas ativas" abre várias ao mesmo tempo
        self.instances: dict[str, Instance] = {
            ic.id: Instance(cfg, ic, listener, headless=headless) for ic in cfg.instances
        }

    # ---- thread ----
    def start(self) -> None:
        self._thread.start()
        self.submit(self._publish_initial_diagnostics(), "publicar diagnóstico inicial")

    async def _publish_initial_diagnostics(self) -> None:
        for instance in self.instances.values():
            instance._save_observation(force=True)

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coro, what: str = "comando do motor") -> Future:
        """Agenda no loop do motor. Um erro que escapar vai para o log (nunca some calado)."""
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        fut.add_done_callback(lambda f: _log_failure(f, what))
        return fut

    # ---- comandos (chamados pela interface) ----
    def start_instance(self, instance_id: str, host_hwnd: int | None = None) -> Future:
        return self.submit(self._start_instance(instance_id, host_hwnd), f"iniciar {instance_id}")

    def stop_instance(self, instance_id: str) -> Future:
        return self.submit(self.instances[instance_id].stop(), f"parar {instance_id}")

    def set_instance_zoom(self, instance_id: str, percent: int) -> Future:
        return self.submit(self.instances[instance_id].set_zoom(percent))

    def update_instance_config(self, cfg) -> Future:
        async def apply() -> None:
            self.instances[cfg.id].update_config(cfg)
        return self.submit(apply(), f"configurar {cfg.id}")

    def request_shutdown(self) -> Future:
        """Begin closing without blocking the GUI thread hosting Chromium."""
        if self._shutdown_future is None:
            self._shutdown_future = self.submit(self._shutdown(), "encerrar o motor")
        return self._shutdown_future

    def shutdown(self, timeout: float = 15.0) -> None:
        try:
            self.request_shutdown().result(timeout=timeout)
        except Exception:
            log.exception("erro ao encerrar o motor")
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=5)

    # ---- implementação ----
    async def _playwright(self) -> Playwright:
        async with self._pw_lock:
            if self._pw is None:
                cm = async_playwright()
                self._pw = await cm.start()
                self._pw_cm = cm
            return self._pw

    async def _start_instance(self, instance_id: str, host_hwnd: int | None = None) -> None:
        inst = self.instances[instance_id]
        try:
            pw = await self._playwright()
        except Exception as exc:
            log.exception("Playwright não iniciou")
            inst.report_error(f"não iniciou o Playwright: {exc}")
            return
        await inst.start(pw, host_hwnd)

    async def _shutdown(self) -> None:
        await asyncio.gather(*(i.stop() for i in self.instances.values()), return_exceptions=True)
        if self._pw_cm is not None:
            await self._pw_cm.__aexit__(None, None, None)
            self._pw = self._pw_cm = None


def _log_failure(fut: Future, what: str) -> None:
    if fut.cancelled():
        return
    exc = fut.exception()
    if exc is not None:
        log.error("%s falhou", what, exc_info=exc)
