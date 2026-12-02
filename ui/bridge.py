"""Ponte entre o motor (thread própria) e a interface (thread do Qt).

O motor chama os métodos do InstanceListener na thread dele; aqui eles viram
sinais Qt, que o Qt entrega na thread da interface.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from core.instance import Status


class QtInstanceListener(QObject):
    status_changed = Signal(str, str, str)   # instance_id, status, detalhe
    snapshot_changed = Signal(str, object)   # instance_id, dict
    log_line = Signal(str, str)              # instance_id, texto
    browser_window = Signal(str, object)     # instance_id, HWND nativo do Chromium

    def on_status(self, instance_id: str, status: Status, detail: str) -> None:
        self.status_changed.emit(instance_id, status.value, detail)

    def on_snapshot(self, instance_id: str, snapshot: dict) -> None:
        self.snapshot_changed.emit(instance_id, snapshot)

    def on_log(self, instance_id: str, text: str) -> None:
        self.log_line.emit(instance_id, text)

    def on_browser_window(self, instance_id: str, hwnd: int | None) -> None:
        self.browser_window.emit(instance_id, hwnd)
