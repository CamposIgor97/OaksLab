"""Deck 2×2 de navegadores; cada painel mostra uma conta isolada."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer, QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QStyle,
    QVBoxLayout, QWidget,
)

from core.config import AppConfig
from core import paths
from core.runtime import BotRuntime
from browser.session import find_browser_exe, open_normal_browser
from ui.bridge import QtInstanceListener
from ui.views.instance_settings import InstanceSettingsDialog
from ui.widgets.deck_pane import DeckPane
from ui.widgets.instance_card import is_running
from ui.icons import IconProvider


class DeckView(QWidget):
    def __init__(self, cfg: AppConfig, runtime: BotRuntime, listener: QtInstanceListener,
                 icons: IconProvider) -> None:
        super().__init__()
        self.setObjectName("deckView")
        self.cfg, self.runtime, self.listener, self.icons = cfg, runtime, listener, icons
        self.panes: dict[str, DeckPane] = {}
        self._status: dict[str, str] = {}
        self._snapshots: dict[str, dict] = {}
        self._focus_id: str | None = None
        self._selected_id: str | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(5, 5, 5, 5)
        root.setSpacing(0)
        body = QHBoxLayout()
        body.setSpacing(5)
        sidebar = QFrame()
        sidebar.setObjectName("deckSidebar")
        sidebar.setFixedWidth(205)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(7, 7, 7, 7)
        side.setSpacing(5)
        brand = QLabel("Oak's Lab")
        brand.setObjectName("deckSideBrand")
        side.addWidget(brand)
        heading = QLabel("CONTAS  ·  4 TELAS")
        heading.setObjectName("deckSideTitle")
        side.addWidget(heading)
        gengar_banner = QFrame()
        gengar_banner.setObjectName("gengarBanner")
        banner_layout = QHBoxLayout(gengar_banner)
        banner_layout.setContentsMargins(4, 2, 4, 2)
        banner_layout.setSpacing(8)
        image_dir = Path(__file__).resolve().parents[1] / "resources" / "images"
        for filename in ("gengar.png", "gengar-shiny.png"):
            art = QLabel()
            art.setObjectName("gengarArt")
            art.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pixmap = QPixmap(str(image_dir / filename))
            if not pixmap.isNull():
                art.setPixmap(pixmap.scaled(
                    54, 54, Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                ))
            banner_layout.addWidget(art, 1)
        side.addWidget(gengar_banner)
        self.account_buttons: dict[str, QPushButton] = {}
        self.account_controls: dict[str, QPushButton] = {}
        for account in cfg.instances:
            row = QFrame()
            row.setObjectName("accountRow")
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(3, 2, 3, 2)
            row_layout.setSpacing(4)
            button = QPushButton(f"●  {account.name}\n    parada")
            button.setObjectName("accountNav")
            button.setCheckable(True)
            button.setMinimumHeight(42)
            button.clicked.connect(lambda checked=False, iid=account.id: self.select_account(iid))
            self.account_buttons[account.id] = button
            control = QPushButton()
            control.setObjectName("accountControl")
            control.setFixedSize(30, 30)
            control.setIconSize(QSize(16, 16))
            control.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
            control.setToolTip("Abrir conta" if account.enabled else "Ativar e abrir esta conta")
            control.clicked.connect(lambda checked=False, iid=account.id: self.toggle_account(iid))
            self.account_controls[account.id] = control
            row_layout.addWidget(button, 1)
            row_layout.addWidget(control)
            side.addWidget(row)

        side.addStretch(1)
        self.btn_grid = QPushButton("Grade 2×2")
        self.btn_grid.setVisible(False)
        self.btn_grid.clicked.connect(self.restore_grid)
        self.btn_grid.setMinimumHeight(32)
        side.addWidget(self.btn_grid)
        body.addWidget(sidebar)

        grid_box = QWidget()
        grid_box.setObjectName("deckGrid")
        self.grid = QGridLayout(grid_box)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(4)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        self.grid.setRowStretch(0, 1)
        self.grid.setRowStretch(1, 1)
        for index, account in enumerate(cfg.instances):
            pane = DeckPane(account.id, account.name, account.color, account.enabled,
                            account.actions_enabled)
            pane.manual_login_clicked.connect(self.manual_login)
            pane.settings_clicked.connect(self.open_settings)
            pane.actions_toggled.connect(self.set_actions_enabled)
            pane.focus_clicked.connect(self.focus_instance)
            self.panes[account.id] = pane
            self.grid.addWidget(pane, index // 2, index % 2)
        body.addWidget(grid_box, 1)
        root.addLayout(body, 1)

        listener.status_changed.connect(self._on_status)
        listener.snapshot_changed.connect(self._on_snapshot)
        listener.browser_window.connect(self._on_browser_window)

    def browser_host_handle(self, instance_id: str) -> int:
        return int(self.panes[instance_id].browser.winId())

    def start_instance(self, instance_id: str) -> None:
        self.runtime.start_instance(instance_id, self.browser_host_handle(instance_id))

    def stop_instance(self, instance_id: str) -> None:
        self.runtime.stop_instance(instance_id)

    def _running(self, instance_id: str) -> bool:
        """Navegador aberto (também em "erro" e "aberta em outro lugar"): o botão vira Fechar."""
        return is_running(self._snapshots.get(instance_id))

    def select_account(self, instance_id: str) -> None:
        self._selected_id = instance_id
        for account_id, button in self.account_buttons.items():
            button.setChecked(account_id == instance_id)

    def toggle_account(self, instance_id: str) -> None:
        account = self.cfg.instance(instance_id)
        running = self._running(instance_id)
        if not account.enabled:
            account.enabled = True
            self.panes[instance_id].set_enabled_config(True)
            self.cfg.save()
            self._refresh_account_control(instance_id)
            self.start_instance(instance_id)
        elif running:
            self.stop_instance(instance_id)
        else:
            self.start_instance(instance_id)

    def _refresh_account_control(self, instance_id: str) -> None:
        account = self.cfg.instance(instance_id)
        running = self._running(instance_id)
        button = self.account_controls[instance_id]
        icon = (QStyle.StandardPixmap.SP_MediaStop if running
                else QStyle.StandardPixmap.SP_MediaPlay if account.enabled
                else QStyle.StandardPixmap.SP_FileDialogNewFolder)
        button.setIcon(self.style().standardIcon(icon))
        button.setToolTip("Fechar esta conta" if running else
                          "Abrir esta conta" if account.enabled else "Ativar e abrir esta conta")
        button.setEnabled(account.enabled or not running)

    def manual_login(self, instance_id: str) -> None:
        if self._running(instance_id):
            future = self.runtime.stop_instance(instance_id)
            self._wait_for_stop_then_login(instance_id, future)
            return
        self._open_normal_login(instance_id)

    def _wait_for_stop_then_login(self, instance_id: str, future) -> None:
        if not future.done():
            QTimer.singleShot(100, lambda: self._wait_for_stop_then_login(instance_id, future))
            return
        try:
            future.result()
        except Exception as exc:
            QMessageBox.warning(self, "Login normal", f"Não consegui fechar a sessão do Deck: {exc}")
            return
        # Give Chromium a moment to release the profile lock after Playwright closes it.
        QTimer.singleShot(1200, lambda: self._open_normal_login(instance_id))

    def _open_normal_login(self, instance_id: str) -> None:
        exe = find_browser_exe(self.cfg.browser_channel)
        if exe is None:
            exe = find_browser_exe("chrome") or find_browser_exe("msedge")
        if exe is None:
            QMessageBox.warning(self, "Login normal", "Não encontrei Chrome ou Edge instalado.")
            return
        try:
            open_normal_browser(exe, paths.profile_dir(instance_id), self.cfg.game_url)
        except OSError as exc:
            QMessageBox.warning(self, "Login normal", f"Não consegui abrir o Chrome/Edge: {exc}")
            return
        QMessageBox.information(
            self, "Login normal",
            "Entre no jogo nesta janela normal do Chrome/Edge. Depois feche essa janela e clique em Abrir "
            "nesta conta no Deck. O perfil é exclusivo desta conta; o Deck fechou a sessão automatizada antes do login.",
        )

    def set_actions_enabled(self, instance_id: str, on: bool) -> None:
        config = self.cfg.instance(instance_id).model_copy(update={"actions_enabled": on})
        self.cfg.replace_instance(config)
        self.cfg.save()
        self.runtime.update_instance_config(config)

    def open_settings(self, instance_id: str) -> None:
        current = self.cfg.instance(instance_id)
        shop = self.runtime.instances[instance_id].shop()
        dialog = InstanceSettingsDialog(current, shop, self._snapshots.get(instance_id), self.icons, self)
        if dialog.exec() != QDialog.Accepted or dialog.result_cfg is None:
            return
        self.cfg.replace_instance(dialog.result_cfg)
        self.cfg.save()
        self.runtime.update_instance_config(dialog.result_cfg)

    def focus_instance(self, instance_id: str) -> None:
        if self._focus_id == instance_id:
            self.restore_grid()
            return
        self._focus_id = instance_id
        self.btn_grid.setVisible(True)
        for account_id, pane in self.panes.items():
            self.grid.removeWidget(pane)
            pane.setVisible(account_id == instance_id)
        selected = self.panes[instance_id]
        self.grid.addWidget(selected, 0, 0, 2, 2)
        self.runtime.set_instance_zoom(instance_id, 175)
        selected.btn_focus.setText("▢")
        selected.btn_focus.setToolTip("Voltar à grade 2×2")

    def restore_grid(self) -> None:
        self._focus_id = None
        for index, account in enumerate(self.cfg.instances):
            pane = self.panes[account.id]
            self.grid.removeWidget(pane)
            pane.show()
            self.grid.addWidget(pane, index // 2, index % 2)
            self.runtime.set_instance_zoom(account.id, 100)
            pane.btn_focus.setText("⛶")
            pane.btn_focus.setToolTip("Maximizar esta tela")
        self.btn_grid.setVisible(False)

    def _on_status(self, instance_id: str, status: str, detail: str) -> None:
        self._status[instance_id] = status
        self.panes[instance_id].set_status(status, detail)
        self.account_buttons[instance_id].setText(f"●  {self.cfg.instance(instance_id).name}\n     {status}")
        self._refresh_account_control(instance_id)

    def _on_snapshot(self, instance_id: str, snapshot: dict) -> None:
        self._snapshots[instance_id] = snapshot
        self.panes[instance_id].set_snapshot(snapshot)
        self._refresh_account_control(instance_id)

    def _on_browser_window(self, instance_id: str, hwnd) -> None:
        self.panes[instance_id].set_browser_window(hwnd)
        if hwnd and self._focus_id == instance_id:
            self.runtime.set_instance_zoom(instance_id, 175)

