"""Uma tela de jogo independente dentro do deck de quatro contas."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ui.widgets.browser_host import BrowserHost
from ui.economy import economy_text, economy_detail
from ui.hunt_profit import HuntSummary


class DeckPane(QFrame):
    manual_login_clicked = Signal(str)
    settings_clicked = Signal(str)
    actions_toggled = Signal(str, bool)
    focus_clicked = Signal(str)

    def __init__(self, instance_id: str, name: str, color: str, enabled: bool,
                 actions_enabled: bool = True) -> None:
        super().__init__()
        self.instance_id = instance_id
        self._enabled = enabled
        self._status = "parada"
        self.setObjectName("deckPane")

        root = QVBoxLayout(self)
        root.setContentsMargins(3, 3, 3, 3)
        root.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(4)
        stripe = QFrame()
        stripe.setFixedSize(5, 28)
        stripe.setStyleSheet(f"background:{color}; border-radius:2px;")
        self.title = QLabel(name)
        self.title.setObjectName("deckTitle")
        self.status = QLabel("parada")
        self.status.setObjectName("deckStatus")
        self.detail = QLabel("")
        self.detail.setObjectName("deckDetail")
        self.detail.setMinimumWidth(0)
        self.btn_settings = QPushButton("⚙")
        self.btn_settings.setToolTip("Configurar esta conta")
        self.btn_login = QPushButton("Login normal")
        self.btn_login.setToolTip("Entrar com Google no Chrome/Edge normal desta conta")
        self.btn_focus = QPushButton("⛶")
        self.btn_focus.setToolTip("Maximizar esta tela")
        self.actions = QCheckBox("Bot")
        self.actions.setChecked(actions_enabled)
        self.actions.toggled.connect(lambda checked: self.actions_toggled.emit(self.instance_id, checked))
        for button in (self.btn_settings, self.btn_login, self.btn_focus):
            button.setObjectName("deckAction")
            button.setFixedSize(28, 25)
        self.btn_login.setFixedSize(90, 25)
        self.btn_login.clicked.connect(lambda: self.manual_login_clicked.emit(self.instance_id))
        self.btn_settings.clicked.connect(lambda: self.settings_clicked.emit(self.instance_id))
        self.btn_focus.clicked.connect(lambda: self.focus_clicked.emit(self.instance_id))
        head.addWidget(stripe)
        head.addWidget(self.title)
        head.addWidget(self.status)
        head.addWidget(self.detail, 1)
        head.addStretch(1)
        head.addWidget(self.actions)
        head.addWidget(self.btn_settings)
        head.addWidget(self.btn_login)
        head.addWidget(self.btn_focus)
        root.addLayout(head)
        self.browser = BrowserHost()
        root.addWidget(self.browser, 1)
        self.economy = QLabel("Economia: aguardando o saldo da conta")
        self.economy.setObjectName("deckEconomy")
        self.economy.setWordWrap(True)
        root.addWidget(self.economy)
        self.hunt_summary = HuntSummary(self)
        root.addWidget(self.hunt_summary)
        self.set_enabled_config(enabled)
        self.set_status("parada", "")

    def set_enabled_config(self, enabled: bool) -> None:
        self._enabled = enabled
        self.setProperty("disabled", not enabled)
        self.style().unpolish(self)
        self.style().polish(self)
        self._refresh_buttons()

    def set_status(self, status: str, detail: str) -> None:
        self._status = status
        self.status.setText(status)
        if detail:
            self.detail.setText(detail)
        self._refresh_buttons()

    def set_actions_enabled(self, on: bool) -> None:
        if self.actions.isChecked() != on:
            self.actions.blockSignals(True)
            self.actions.setChecked(on)
            self.actions.blockSignals(False)
        self.actions.setText("Bot" if on else "Pausado")

    def set_snapshot(self, snapshot: dict) -> None:
        self.hunt_summary.set_snapshot(snapshot)
        self.economy.setText(economy_text(snapshot))
        self.economy.setToolTip(economy_detail(snapshot))
        nick = snapshot.get("nick")
        hunt = snapshot.get("hunt")
        if nick or hunt:
            self.detail.setText(" · ".join(x for x in (nick, hunt) if x))
        if "actions_enabled" in snapshot:
            self.set_actions_enabled(bool(snapshot["actions_enabled"]))

    def set_browser_window(self, hwnd: int | None) -> None:
        self.browser.set_browser_window(hwnd)

    def _refresh_buttons(self) -> None:
        self.btn_login.setVisible(self._enabled)
        self.actions.setVisible(self._enabled)
        self.btn_settings.setVisible(self._enabled)
