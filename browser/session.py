"""Uma janela de navegador por conta, com perfil próprio e persistente.

- Perfil em %LOCALAPPDATA%/OaksLab/profiles/<conta> (fora do projeto, longe do OneDrive): cookies e localStorage ficam guardados, então o
  login (manual, por causa do captcha) é feito uma vez só.
- Flags que impedem o Chromium de desacelerar a aba quando ela está em 2º plano
  ou minimizada (o jogo só caça com a aba aberta).
- Lê todas as mensagens do WebSocket do jogo pelos eventos do Playwright e envia
  ações pelo hook.js.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Awaitable, Callable

from playwright.async_api import BrowserContext, Page, Playwright, WebSocket

from core.actions import ALLOWED_TYPES, FIELD_RULES

HOOK_FILE = Path(__file__).with_name("hook.js")

KEEP_AWAKE_ARGS = [
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling",
]

FrameHandler = Callable[[str, "str | bytes"], None]
EventHandler = Callable[[str, dict], None]


def build_hook_script() -> str:
    source = HOOK_FILE.read_text(encoding="utf-8")
    return (source
            .replace("__ALLOWED_TYPES__", json.dumps(sorted(ALLOWED_TYPES)))
            .replace("__FIELD_RULES__", json.dumps(FIELD_RULES)))


class BrowserSession:
    def __init__(
        self,
        profile_dir: Path,
        url: str,
        channel: str,
        on_frame: FrameHandler,
        on_event: EventHandler,
        headless: bool = False,
    ) -> None:
        self.profile_dir = profile_dir
        self.url = url
        self.channel = channel
        self.on_frame = on_frame
        self.on_event = on_event
        self.headless = headless
        self.context: BrowserContext | None = None
        self.page: Page | None = None
        self._game_host = _host(url)

    async def start(self, pw: Playwright, on_closed: Callable[[], Awaitable[None] | None]) -> None:
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        kwargs = dict(
            user_data_dir=str(self.profile_dir),
            headless=self.headless,
            no_viewport=True,
            args=KEEP_AWAKE_ARGS,
        )
        if self.channel != "chromium":
            kwargs["channel"] = self.channel
        self.context = await pw.chromium.launch_persistent_context(**kwargs)
        self.context.on("close", lambda _ctx: on_closed())
        await self.context.expose_binding("__pokebotEmit", self._on_hook_event)
        await self.context.add_init_script(script=build_hook_script())

        self.page = self.context.pages[0] if self.context.pages else await self.context.new_page()
        self.page.on("websocket", self._on_websocket)
        # A aba do jogo é a conta: fechada (mesmo com outras abas abertas) vale como janela fechada.
        self.page.on("close", lambda _page: on_closed())
        self.page.on("crash", lambda _page: self.on_event("page-crash", {}))
        await self.page.goto(self.url, wait_until="domcontentloaded")

    async def stop(self) -> None:
        if self.context is not None:
            ctx, self.context = self.context, None
            await ctx.close()

    async def send(self, msg: dict) -> dict:
        if self.page is None:
            return {"ok": False, "erro": "navegador fechado"}
        return await self.page.evaluate(
            "m => window.__pokebot ? window.__pokebot.send(m) : {ok: false, erro: 'hook ausente'}", msg
        )

    async def hook_ready(self) -> bool:
        if self.page is None:
            return False
        return bool(await self.page.evaluate("() => !!window.__pokebot && window.__pokebot.ready()"))

    # ---- eventos ----
    def _on_websocket(self, ws: WebSocket) -> None:
        if _host(ws.url) != self._game_host:
            return
        ws.on("framereceived", lambda payload: self.on_frame("in", payload))
        ws.on("framesent", lambda payload: self.on_frame("out", payload))

    def _on_hook_event(self, _source, kind: str, data: dict | None) -> None:
        self.on_event(kind, data or {})


def open_normal_browser(channel_exe: Path, profile_dir: Path, url: str) -> subprocess.Popen:
    """Abre o navegador SEM automação, no mesmo perfil, para fazer o login à mão.

    Útil se o captcha do login não passar na janela controlada pelo bot.
    Feche essa janela antes de iniciar o bot nesta conta.
    """
    profile_dir.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen([str(channel_exe), f"--user-data-dir={profile_dir}", "--no-first-run", url])


def find_browser_exe(channel: str) -> Path | None:
    import os

    candidates = {
        "chrome": [r"Google\Chrome\Application\chrome.exe"],
        "msedge": [r"Microsoft\Edge\Application\msedge.exe"],
    }.get(channel, [])
    roots = [os.environ.get(k) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    for root in filter(None, roots):
        for rel in candidates:
            p = Path(root) / rel
            if p.exists():
                return p
    return None


def _host(url: str) -> str:
    from urllib.parse import urlparse

    return urlparse(url.replace("wss://", "https://").replace("ws://", "http://")).netloc
