"""Arquivos públicos do jogo (catálogos JSON e ícones), com cache em data/cache.

Só lê o que o próprio site serve para qualquer visitante (/assets/...). Baixa uma vez
e reaproveita; se o site não responder, quem chamou usa os valores de reserva.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from core import paths

log = logging.getLogger(__name__)

GAME_ORIGIN = "https://pokeidle.io"
_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
_TIMEOUT = 15


def asset_path(rel: str | None) -> str | None:
    """Caminho no site como o cliente do jogo monta (`srcIcone`): relativo vira /assets/<rel>."""
    if not rel:
        return None
    rel = str(rel)
    return rel if rel.startswith("/") else f"/assets/{rel}"


class AssetCache:
    def __init__(self, folder: Path | None = None, origin: str = GAME_ORIGIN) -> None:
        self.folder = folder or (paths.CACHE_DIR / "assets")
        self.origin = origin
        self._lock = threading.Lock()

    def _local(self, site_path: str) -> Path:
        safe = site_path.lstrip("/").replace("..", "_")
        return self.folder / safe

    def _download(self, site_path: str) -> bytes | None:
        url = self.origin + site_path
        try:
            req = urllib.request.Request(url, headers=_HEADERS)
            with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
                return resp.read()
        except Exception as exc:  # rede fora, site mudou, etc.
            log.warning("não baixou %s: %s", url, exc)
            return None

    def file(self, site_path: str | None, max_age_s: float | None = None) -> Path | None:
        """Arquivo local para `site_path` (ex.: /assets/items.json), baixando se faltar ou estiver velho."""
        if not site_path:
            return None
        local = self._local(site_path)
        with self._lock:
            fresh = local.exists() and (max_age_s is None or time.time() - local.stat().st_mtime < max_age_s)
        if fresh:
            return local
        data = self._download(site_path)
        if data is None:
            return local if local.exists() else None  # cópia velha é melhor que nada
        with self._lock:
            local.parent.mkdir(parents=True, exist_ok=True)
            tmp = local.with_suffix(local.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(local)
        return local

    def text(self, site_path: str, max_age_s: float = 24 * 3600) -> str | None:
        local = self.file(site_path, max_age_s=max_age_s)
        if local is None:
            return None
        try:
            return local.read_text(encoding="utf-8")
        except OSError as exc:
            log.warning("cache ilegível %s: %s", local, exc)
            return None

    def json(self, site_path: str, max_age_s: float = 24 * 3600) -> Any | None:
        local = self.file(site_path, max_age_s=max_age_s)
        if local is None:
            return None
        try:
            return json.loads(local.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("cache inválido %s: %s", local, exc)
            return None

    def cached(self, site_path: str | None) -> Path | None:
        """Só o que já está no disco (para a interface não esperar a rede)."""
        if not site_path:
            return None
        local = self._local(site_path)
        return local if local.exists() else None
