"""Tela principal: os cartões das 4 contas e o log."""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QSplitter,
    QVBoxLayout, QWidget,
)

from browser.session import find_browser_exe, open_normal_browser
from core import paths
from core.config import AppConfig
from core.runtime import BotRuntime
from ui.bridge import QtInstanceListener
from ui.icons import IconProvider
from ui.views.instance_settings import InstanceSettingsDialog
from ui.widgets.instance_card import InstanceCard, is_running

MAX_LOG_LINES = 2000


class DashboardView(QWidget):
    def __init__(self, cfg: AppConfig, runtime: BotRuntime, listener: QtInstanceListener,
                 icons: IconProvider | None = None,
                 browser_host_handle: Callable[[str], int] | None = None) -> None:
        super().__init__()
        self.cfg = cfg
        self.runtime = runtime
        self.icons = icons or IconProvider()
        self.browser_host_handle = browser_host_handle
        self.cards: dict[str, InstanceCard] = {}
        self._status: dict[str, str] = {}
        self._snapshots: dict[str, dict] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(12)

        # topo
        top = QHBoxLayout()
        title = QLabel("Oak's Lab")
        title.setObjectName("appTitle")
        phase = QLabel("Controles do bot · captura, modos XP, Ouro e Hunt por conta")
        phase.setObjectName("phase")
        self.btn_start_all = QPushButton("Iniciar contas ativas")
        self.btn_start_all.setObjectName("primary")
        self.btn_enable_all = QPushButton("Ativar 4 contas")
        self.btn_stop_all = QPushButton("Parar todas")
        self.btn_start_all.clicked.connect(self.start_all)
        self.btn_enable_all.clicked.connect(self.enable_all)
        self.btn_stop_all.clicked.connect(self.stop_all)
        top.addWidget(title)
        top.addSpacing(12)
        top.addWidget(phase)
        top.addStretch(1)
        top.addWidget(self.btn_start_all)
        top.addWidget(self.btn_enable_all)
        top.addWidget(self.btn_stop_all)
        root.addLayout(top)

        # cartões 2×2 + log embaixo
        split = QSplitter(Qt.Vertical)
        cards_box = QWidget()
        grid = QGridLayout(cards_box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)
        for i, ic in enumerate(cfg.instances):
            card = InstanceCard(ic.id, ic.name, ic.color, ic.enabled)
            card.start_clicked.connect(self.start_instance)
            card.stop_clicked.connect(self.stop_instance)
            card.manual_login_clicked.connect(self.manual_login)
            card.open_recordings_clicked.connect(self.open_recordings)
            card.enable_clicked.connect(self.enable_instance)
            card.settings_clicked.connect(self.open_settings)
            card.actions_toggled.connect(self.set_actions_enabled)
            card.set_actions_enabled(ic.actions_enabled)
            self.cards[ic.id] = card
            grid.addWidget(card, i // 2, i % 2)
        split.addWidget(cards_box)

        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(MAX_LOG_LINES)
        split.addWidget(self.log)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        root.addWidget(split, 1)

        listener.status_changed.connect(self._on_status)
        listener.snapshot_changed.connect(self._on_snapshot)
        listener.log_line.connect(self._on_log)

    # ---- comandos ----
    def start_instance(self, instance_id: str) -> None:
        self._append(instance_id, "iniciando…")
        host_hwnd = self.browser_host_handle(instance_id) if self.browser_host_handle else None
        self.runtime.start_instance(instance_id, host_hwnd)

    def stop_instance(self, instance_id: str) -> None:
        self.runtime.stop_instance(instance_id)

    def _running(self, instance_id: str) -> bool:
        return is_running(self._snapshots.get(instance_id))

    def start_all(self) -> None:
        for ic in self.cfg.instances:
            if ic.enabled and not self._running(ic.id):
                self.start_instance(ic.id)

    def enable_all(self) -> None:
        """Ativa os quatro cartões e inicia as sessões em seus perfis isolados."""
        for ic in self.cfg.instances:
            if not ic.enabled:
                ic.enabled = True
                self.cards[ic.id].set_enabled_config(True)
        self.cfg.save()
        self.start_all()

    def stop_all(self) -> None:
        for ic in self.cfg.instances:
            if self._running(ic.id):
                self.stop_instance(ic.id)

    def manual_login(self, instance_id: str) -> None:
        if self._running(instance_id):
            QMessageBox.information(self, "Login", "Pare a conta antes de abrir o login em janela normal.")
            return
        exe = find_browser_exe(self.cfg.browser_channel)
        if exe is None:
            QMessageBox.warning(self, "Login", "Não achei o Google Chrome/Edge instalado.")
            return
        open_normal_browser(exe, paths.profile_dir(instance_id), self.cfg.game_url)
        self._append(instance_id, "janela normal aberta: faça login, FECHE a janela e depois clique em Iniciar")

    def open_recordings(self, instance_id: str) -> None:
        folder = paths.recordings_dir(instance_id)
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def enable_instance(self, instance_id: str) -> None:
        self.cfg.instance(instance_id).enabled = True
        self.cfg.save()
        self.cards[instance_id].set_enabled_config(True)
        self.cards[instance_id].set_status(self._status.get(instance_id, "parada"), "")
        self._append(instance_id, "conta ativada")

    def open_settings(self, instance_id: str) -> None:
        current = self.cfg.instance(instance_id)
        shop = self.runtime.instances[instance_id].shop()
        dlg = InstanceSettingsDialog(current, shop, self._snapshots.get(instance_id), self.icons, self)
        if dlg.exec() != QDialog.Accepted or dlg.result_cfg is None:
            return
        self._apply_config(dlg.result_cfg)
        self._append(instance_id, "configuração salva")

    def set_actions_enabled(self, instance_id: str, on: bool) -> None:
        new = self.cfg.instance(instance_id).model_copy(update={"actions_enabled": on})
        self._apply_config(new)
        self._append(instance_id, "bot agindo" if on else "bot pausado: só observa")

    def _apply_config(self, new) -> None:
        self.cfg.replace_instance(new)
        self.cfg.save()
        self.runtime.update_instance_config(new)

    # ---- eventos do motor ----
    def _on_status(self, instance_id: str, status: str, detail: str) -> None:
        self._status[instance_id] = status
        self.cards[instance_id].set_status(status, detail)

    def _on_snapshot(self, instance_id: str, snapshot: dict) -> None:
        self._snapshots[instance_id] = snapshot
        self.cards[instance_id].set_snapshot(snapshot)

    def _on_log(self, instance_id: str, text: str) -> None:
        self._append(instance_id, text)

    def _append(self, instance_id: str, text: str) -> None:
        name = self.cfg.instance(instance_id).name
        self.log.appendPlainText(f"{datetime.now():%H:%M:%S}  [{name}]  {text}")
