"""Painel nativo que hospeda a janela Chromium de uma conta no deck."""
from __future__ import annotations

import ctypes

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QFrame


class BrowserHost(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("browserHost")
        self.setFrameShape(QFrame.StyledPanel)
        self.setAttribute(Qt.WA_NativeWindow, True)
        # Keep each game viewport in desktop landscape proportions when the
        # deck is resized; the grid must not collapse an account into portrait.
        self.setMinimumSize(360, 240)
        self.browser_hwnd: int | None = None

    def set_browser_window(self, hwnd: int | None) -> None:
        self.browser_hwnd = int(hwnd) if hwnd else None
        self._resize_browser()
        # The layout may still be settling when Chromium is first embedded.
        QTimer.singleShot(0, self._resize_browser)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._resize_browser()
        # Focus/restore changes the grid asynchronously through Qt's layout
        # system, so apply the final host size once that layout pass completes.
        QTimer.singleShot(0, self._resize_browser)

    def _resize_browser(self) -> None:
        if not self.browser_hwnd:
            return
        try:
            user32 = ctypes.windll.user32
            set_pos = user32.SetWindowPos
            set_pos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]
            set_pos.restype = ctypes.c_bool
            set_pos(
                ctypes.c_void_p(self.browser_hwnd), None, 0, 0,
                max(1, self.width()), max(1, self.height()), 0x0004 | 0x0020 | 0x0040,
            )
        except (AttributeError, OSError):
            self.browser_hwnd = None
