"""Cartão de uma conta no painel: status, números da conta e da sessão, botões."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
)

from ui.formatting import duration, num, short
from ui.economy import economy_text, economy_detail
from ui.hunt_profit import HuntSummary

STATUS_COLORS = {
    "parada": "#6b7280",
    "abrindo": "#f5a524",
    "aguardando login": "#f5a524",
    "online": "#17c964",
    "reconectando": "#f5a524",
    "aberta em outro lugar": "#f31260",
    "erro": "#f31260",
}


def is_running(snapshot: dict | None) -> bool:
    """A conta tem navegador aberto? (vale também em "erro" e "aberta em outro lugar")."""
    return bool((snapshot or {}).get("browser_open"))


class _Stat(QFrame):
    """Um número com legenda embaixo."""

    def __init__(self, caption: str) -> None:
        super().__init__()
        self.setObjectName("stat")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(0)
        self.value = QLabel("—")
        self.value.setObjectName("statValue")
        cap = QLabel(caption)
        cap.setObjectName("statCaption")
        lay.addWidget(self.value)
        lay.addWidget(cap)

    def set(self, text: str) -> None:
        self.value.setText(text)


class InstanceCard(QFrame):
    start_clicked = Signal(str)
    stop_clicked = Signal(str)
    manual_login_clicked = Signal(str)
    open_recordings_clicked = Signal(str)
    enable_clicked = Signal(str)
    settings_clicked = Signal(str)
    actions_toggled = Signal(str, bool)

    def __init__(self, instance_id: str, name: str, color: str, enabled: bool) -> None:
        super().__init__()
        self.instance_id = instance_id
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._status = "parada"
        self._browser_open = False

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # cabeçalho: faixa de cor, nome, status
        head = QHBoxLayout()
        stripe = QFrame()
        stripe.setFixedSize(6, 34)
        stripe.setStyleSheet(f"background:{color}; border-radius:3px;")
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title = QLabel(name)
        self.title.setObjectName("cardTitle")
        self.subtitle = QLabel("sem login")
        self.subtitle.setObjectName("cardSubtitle")
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        self.status_pill = QLabel("parada")
        self.status_pill.setObjectName("pill")
        self.status_pill.setAlignment(Qt.AlignCenter)
        head.addWidget(stripe)
        head.addSpacing(8)
        head.addLayout(titles, 1)
        head.addWidget(self.status_pill)
        root.addLayout(head)

        self.detail = QLabel("")
        self.detail.setObjectName("detail")
        self.detail.setWordWrap(True)
        root.addWidget(self.detail)

        # onde está e com quem
        self.where = QLabel("—")
        self.where.setObjectName("where")
        self.where.setWordWrap(True)
        root.addWidget(self.where)

        # números
        grid = QGridLayout()
        grid.setSpacing(8)
        self.s_level = _Stat("Nv treinador")
        self.s_gold = _Stat("Ouro")
        self.s_xp = _Stat("XP treinador/h")
        self.s_xpp = _Stat("XP pokemon/h")
        self.s_goldh = _Stat("Ouro bruto/h")
        self.s_kills = _Stat("Abates/h")
        self.s_caps = _Stat("Capturas · shiny")
        self.s_time = _Stat("Tempo caçando")
        for i, w in enumerate((self.s_level, self.s_gold, self.s_xp, self.s_xpp,
                               self.s_goldh, self.s_kills, self.s_caps, self.s_time)):
            grid.addWidget(w, i // 4, i % 4)
        root.addLayout(grid)
        self.economy = QLabel("Economia: aguardando o saldo da conta")
        self.economy.setWordWrap(True)
        root.addWidget(self.economy)
        self.hunt_summary = HuntSummary(self)
        root.addWidget(self.hunt_summary)

        # tarefas do bot (estoque, automações, bônus)
        self.tasks = QLabel("")
        self.tasks.setObjectName("tasks")
        self.tasks.setWordWrap(True)
        self.tasks.setTextFormat(Qt.RichText)
        root.addWidget(self.tasks)
        root.addStretch(1)

        # botões
        buttons = QHBoxLayout()
        self.btn_start = QPushButton("Iniciar")
        self.btn_start.setObjectName("primary")
        self.btn_stop = QPushButton("Parar")
        self.btn_login = QPushButton("Login em janela normal")
        self.btn_login.setToolTip(
            "Abre o Chrome sem automação, no perfil desta conta, só para fazer o login.\n"
            "Use se o captcha do login não passar na janela do bot. Feche-a antes de iniciar."
        )
        self.btn_rec = QPushButton("Gravações")
        self.btn_enable = QPushButton("Ativar esta conta")
        self.btn_settings = QPushButton("Configurar")
        self.btn_actions = QPushButton("Bot agindo")
        self.btn_actions.setObjectName("toggle")
        self.btn_actions.setCheckable(True)
        self.btn_actions.setChecked(True)
        self.btn_actions.setToolTip("Desligado, o bot só observa: não compra, não resgata, não mexe em nada.")
        self.btn_start.clicked.connect(lambda: self.start_clicked.emit(self.instance_id))
        self.btn_stop.clicked.connect(lambda: self.stop_clicked.emit(self.instance_id))
        self.btn_login.clicked.connect(lambda: self.manual_login_clicked.emit(self.instance_id))
        self.btn_rec.clicked.connect(lambda: self.open_recordings_clicked.emit(self.instance_id))
        self.btn_enable.clicked.connect(lambda: self.enable_clicked.emit(self.instance_id))
        self.btn_settings.clicked.connect(lambda: self.settings_clicked.emit(self.instance_id))
        self.btn_actions.toggled.connect(self._actions_toggled)
        for b in (self.btn_start, self.btn_stop, self.btn_login, self.btn_settings, self.btn_rec, self.btn_enable):
            buttons.addWidget(b)
        buttons.addStretch(1)
        buttons.addWidget(self.btn_actions)
        root.addLayout(buttons)

        self.set_enabled_config(enabled)
        self.set_status("parada", "")

    # ---- atualizações ----
    def set_enabled_config(self, enabled: bool) -> None:
        self._config_enabled = enabled
        self.setProperty("disabled", not enabled)
        self.style().unpolish(self)
        self.style().polish(self)
        if not enabled:
            self.detail.setText("Conta desativada. Use ‘Ativar 4 contas’ no topo para abrir as quatro sessões.")
        self._refresh_buttons()

    def set_status(self, status: str, detail: str) -> None:
        self._status = status
        self.status_pill.setText(status)
        color = STATUS_COLORS.get(status, "#6b7280")
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        self.status_pill.setStyleSheet(
            f"background: rgba({r},{g},{b},0.14); color:{color}; border:1px solid {color};")
        if self._config_enabled:
            self.detail.setText(detail)
        self._refresh_buttons()

    def set_snapshot(self, s: dict) -> None:
        self.hunt_summary.set_snapshot(s)
        self.economy.setText(economy_text(s))
        self.economy.setToolTip(economy_detail(s))
        if "browser_open" in s and is_running(s) != self._browser_open:
            self._browser_open = is_running(s)
            self._refresh_buttons()
        if s.get("nick"):
            self.subtitle.setText(s["nick"])
        self.s_level.set(num(s.get("level")))
        self.s_gold.set(short(s.get("gold")))
        self.s_xp.set(short(s.get("xp_trainer_h")))
        self.s_xpp.set(short(s.get("xp_pokemon_h")))
        self.s_goldh.set(short(s.get("gold_h")))
        self.s_kills.set(num(s.get("kills_h")))
        self.s_caps.set(f"{num(s.get('captures'))} · {num(s.get('shinies'))}")
        self.s_time.set(duration(s.get("hunting_seconds")))
        self.where.setText(self._where_text(s))
        if "actions_enabled" in s:
            self.set_actions_enabled(bool(s["actions_enabled"]))
        self.tasks.setText(self._tasks_html(s.get("tasks") or []))

    def set_actions_enabled(self, on: bool) -> None:
        if self.btn_actions.isChecked() != on:
            self.btn_actions.blockSignals(True)
            self.btn_actions.setChecked(on)
            self.btn_actions.blockSignals(False)
        self.btn_actions.setText("Bot agindo" if on else "Bot pausado (só observa)")

    def _actions_toggled(self, on: bool) -> None:
        self.btn_actions.setText("Bot agindo" if on else "Bot pausado (só observa)")
        self.actions_toggled.emit(self.instance_id, on)

    @staticmethod
    def _tasks_html(tasks: list[dict]) -> str:
        parts = []
        for t in tasks:
            if not t.get("enabled"):
                continue
            parts.append(f"<b>{t['label']}</b>: <span style='color:#9ca3af'>{t['status']}</span>")
        return " &nbsp;·&nbsp; ".join(parts)

    @staticmethod
    def _where_text(s: dict) -> str:
        if s.get("level") is None:
            return "—"
        if s.get("in_center"):
            place = "No Centro Pokemon"
        elif s.get("hunt"):
            lvl = f" (Nv {num(s['hunt_level'])})" if s.get("hunt_level") is not None else ""
            place = f"Caçando em {s['hunt']}{lvl}"
        else:
            place = "Fora de hunt"
        a = s.get("active")
        if a and a.get("nome"):
            star = "✨ " if a.get("shiny") else ""
            hp = f" · HP {num(a.get('hp'))}/{num(a.get('maxHp'))}" if a.get("maxHp") else ""
            place += f"  ·  Ativo: {star}{a['nome']} Nv {num(a.get('level'))}{hp}"
        return place

    def _refresh_buttons(self) -> None:
        running = self._browser_open
        enabled = self._config_enabled
        self.btn_start.setVisible(enabled and not running)
        self.btn_stop.setVisible(enabled and running)
        self.btn_login.setVisible(enabled and not running)
        self.btn_rec.setVisible(enabled)
        self.btn_settings.setVisible(enabled)
        self.btn_actions.setVisible(enabled)
        self.btn_enable.setVisible(not enabled)
