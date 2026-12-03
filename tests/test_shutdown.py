"""Closing embedded Chromium must leave the host Qt event loop responsive."""
from concurrent.futures import Future

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QWidget

from core.config import AppConfig
import ui.main_window as main_window


def test_close_keeps_processing_gui_until_browser_shutdown_finishes(monkeypatch):
    app = QApplication.instance() or QApplication([])
    class View(QWidget):
        def __init__(self, *_args, **_kwargs):
            super().__init__()
        def browser_host_handle(self, *_args):
            return None
    monkeypatch.setattr(main_window, 'DeckView', View)
    monkeypatch.setattr(main_window, 'DashboardView', View)
    monkeypatch.setattr(main_window, 'IconProvider', lambda: None)
    class Runtime:
        future = Future()
        requests = 0
        joined = False
        def request_shutdown(self):
            self.requests += 1
            # Simulate Chromium requiring a host-window message before closing.
            QTimer.singleShot(1, lambda: self.future.set_result(None))
            return self.future
        def shutdown(self):
            assert self.future.done()
            self.joined = True
    runtime = Runtime()
    window = main_window.MainWindow(AppConfig(), runtime, None)
    window.show()
    window.close()
    assert not runtime.future.done() and not runtime.joined
    assert window.isVisible() and not window.isEnabled()
    window.close()  # repeated close requests must not start another shutdown
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(10)
    timer.timeout.connect(lambda: loop.quit() if runtime.joined else None)
    timer.start()
    QTimer.singleShot(2000, loop.quit)
    loop.exec()
    timer.stop()
    assert runtime.requests == 1 and runtime.joined and not window.isVisible()
    window.deleteLater()
    app.processEvents()
