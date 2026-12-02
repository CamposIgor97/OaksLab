"""Ponto de entrada: python -m app.main"""
from __future__ import annotations

import logging
import sys
import threading

from PySide6.QtWidgets import QApplication, QMessageBox

from core import paths
from core.config import AppConfig
from core.runtime import BotRuntime
from game.catalog import ITEM_DB
from ui.bridge import QtInstanceListener
from ui.main_window import MainWindow, load_stylesheet


def setup_logging() -> None:
    paths.ensure_dirs()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(paths.LOGS_DIR / "bot.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def main() -> int:
    setup_logging()
    cfg = AppConfig.load()
    cfg.save()  # cria data/config.json na primeira vez

    # nomes, preços e ícones dos itens (do site do jogo, com cache); não segura a abertura
    threading.Thread(target=ITEM_DB.ensure_loaded, name="item-db", daemon=True).start()

    app = QApplication(sys.argv)
    app.setApplicationName("Oak's Lab")
    app.setStyleSheet(load_stylesheet())

    listener = QtInstanceListener()
    runtime = BotRuntime(cfg, listener)
    runtime.start()

    window = MainWindow(cfg, runtime, listener)
    # Use all desktop space so every 2x2 tile has enough width for the game's
    # desktop layout (the normal reference is roughly 16:9 per account).
    window.showMaximized()
    if cfg.load_problem:
        QMessageBox.warning(window, "Configuração", cfg.load_problem)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
