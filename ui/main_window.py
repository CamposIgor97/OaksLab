"""Janela principal do app."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QMainWindow

from core.config import AppConfig
from core.runtime import BotRuntime
from ui.bridge import QtInstanceListener
from ui.icons import IconProvider
from ui.views.dashboard import DashboardView

STYLE_FILE = Path(__file__).parent / "resources" / "style.qss"


class MainWindow(QMainWindow):
    def __init__(self, cfg: AppConfig, runtime: BotRuntime, listener: QtInstanceListener) -> None:
        super().__init__()
        self.runtime = runtime
        self.setWindowTitle("Oak's Lab")
        self.resize(1280, 820)
        self.icons = IconProvider()
        self.dashboard = DashboardView(cfg, runtime, listener, self.icons)
        self.setCentralWidget(self.dashboard)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (nome do Qt)
        self.statusBar().showMessage("Fechando as contas…")
        self.runtime.shutdown()
        event.accept()


def load_stylesheet() -> str:
    return STYLE_FILE.read_text(encoding="utf-8") if STYLE_FILE.exists() else ""
