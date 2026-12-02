"""Ícones do jogo para a interface: lê do cache e baixa em segundo plano o que faltar."""
from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QPixmap

from game.assets import AssetCache


class _Download(QRunnable):
    def __init__(self, provider: "IconProvider", site_path: str) -> None:
        super().__init__()
        self.provider = provider
        self.site_path = site_path

    def run(self) -> None:
        ok = self.provider.cache.file(self.site_path) is not None
        self.provider._finished.emit(self.site_path, ok)


class IconProvider(QObject):
    """`pixmap(caminho, px)` devolve o ícone já em cache ou None (e pede o download).
    Quando um download termina, emite `ready(caminho)` para a tela trocar o ícone."""

    ready = Signal(str)
    _finished = Signal(str, bool)

    def __init__(self, cache: AssetCache | None = None) -> None:
        super().__init__()
        self.cache = cache or AssetCache()
        self._pool = QThreadPool.globalInstance()
        self._inflight: set[str] = set()
        self._failed: set[str] = set()
        self._pixmaps: dict[tuple[str, int], QPixmap] = {}
        self._finished.connect(self._on_finished)

    def pixmap(self, site_path: str | None, px: int = 32) -> QPixmap | None:
        if not site_path:
            return None
        key = (site_path, px)
        if key in self._pixmaps:
            return self._pixmaps[key]
        local = self.cache.cached(site_path)
        if local is None:
            self.request(site_path)
            return None
        pm = QPixmap(str(local))
        if pm.isNull():
            return None
        # arte em pixel: escala sem suavizar para não borrar
        pm = pm.scaled(px, px, Qt.KeepAspectRatio, Qt.FastTransformation)
        self._pixmaps[key] = pm
        return pm

    def request(self, site_path: str) -> None:
        if site_path in self._inflight or site_path in self._failed:
            return
        self._inflight.add(site_path)
        self._pool.start(_Download(self, site_path))

    def _on_finished(self, site_path: str, ok: bool) -> None:
        self._inflight.discard(site_path)
        if ok:
            self.ready.emit(site_path)
        else:
            self._failed.add(site_path)
