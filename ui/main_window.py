"""Janela principal do app."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QMainWindow, QTabWidget

from core.config import AppConfig
from core.runtime import BotRuntime
from ui.bridge import QtInstanceListener
from ui.icons import IconProvider
from ui.views.dashboard import DashboardView
from ui.views.deck_view import DeckView

STYLE_FILE = Path(__file__).parent / "resources" / "style.qss"


class MainWindow(QMainWindow):
    def __init__(self, cfg: AppConfig, runtime: BotRuntime, listener: QtInstanceListener) -> None:
        super().__init__()
        self.runtime = runtime
        self._shutdown_future = None
        self._shutdown_ready = False
        self._shutdown_timer = QTimer(self)
        self._shutdown_timer.setInterval(50)
        self._shutdown_timer.timeout.connect(self._finish_close)
        self.setWindowTitle("Oak's Lab")
        # Start with a landscape baseline while allowing maximized geometry to
        # follow the actual screen size (including smaller laptop displays).
        screen = QApplication.primaryScreen()
        available = screen.availableGeometry() if screen else None
        width, height = 1920, 1080
        if available:
            width = min(width, max(1100, int(available.width() * 0.92)))
            height = min(height, max(650, int(available.height() * 0.90)))
        # Avoid a minimum larger than the available screen: that prevents Qt
        # from laying out the maximized window at the screen's real dimensions.
        self.setMinimumSize(1000, 620)
        self.resize(width, height)
        self.icons = IconProvider()
        self.tabs = QTabWidget()
        self.deck = DeckView(cfg, runtime, listener, self.icons)
        self.dashboard = DashboardView(
            cfg, runtime, listener, self.icons,
            browser_host_handle=self.deck.browser_host_handle,
        )
        self.tabs.addTab(self.deck, "Deck")
        self.tabs.addTab(self.dashboard, "Bot")
        self.setCentralWidget(self.tabs)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (nome do Qt)
        if self._shutdown_ready:
            self.runtime.shutdown()
            event.accept()
            return
        event.ignore()
        if self._shutdown_future is None:
            self.statusBar().showMessage("Fechando as contas…")
            self.setEnabled(False)
            self._shutdown_future = self.runtime.request_shutdown()
            self._shutdown_timer.start()

    def _finish_close(self) -> None:
        # Chromium is parented to a Qt window. Keep processing its Windows
        # messages until context.close() has finished, then join the runtime.
        if self._shutdown_future is not None and self._shutdown_future.done():
            self._shutdown_timer.stop()
            self._shutdown_ready = True
            self.close()


def load_stylesheet() -> str:
    return STYLE_FILE.read_text(encoding="utf-8") if STYLE_FILE.exists() else ""
