"""Configuração de uma conta: Modo · Estoque · Automações do jogo · Bônus.

Edita uma cópia da configuração; só vale quando o usuário clica em Salvar.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from core.config import InstanceConfig, StockRule
from game.catalog import CATEGORY_TITLES, MAX_PER_ORDER, ShopEntry
from ui.formatting import num
from ui.icons import IconProvider
from ui.views.mode_tab import ModeTab

ICON_PX = 32


def _spin(value: int, maximum: int, suffix: str = "", step: int = 1) -> QSpinBox:
    s = QSpinBox()
    s.setRange(0, maximum)
    s.setSingleStep(step)
    s.setGroupSeparatorShown(True)
    s.setValue(int(value))
    if suffix:
        s.setSuffix(suffix)
    s.setMinimumWidth(110)
    return s


def _note(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("note")
    lab.setWordWrap(True)
    return lab


class _StockRow:
    def __init__(self, entry: ShopEntry, rule: StockRule | None, have: int) -> None:
        self.entry = entry
        self.have = have
        self.icon = QLabel()
        self.icon.setFixedSize(ICON_PX + 8, ICON_PX + 8)
        self.icon.setAlignment(Qt.AlignCenter)
        self.icon.setObjectName("itemIcon")
        self.name = QLabel(f"<b>{entry.name}</b><br><span style='color:#9ca3af'>"
                           f"{num(entry.price)} ouro/un · tenho {num(have)}</span>")
        self.active = QCheckBox("Ativa")
        self.active.setChecked(bool(rule and rule.enabled))
        self.below = _spin(rule.below if rule else 0, 999_999, step=50)
        self.target = _spin(rule.target if rule else 0, 999_999, step=100)
        self.cost = QLabel()
        self.cost.setObjectName("note")
        self.cost.setMinimumWidth(170)
        self.below.valueChanged.connect(self._below_changed)
        self.target.valueChanged.connect(self._refresh)
        self.active.toggled.connect(self._refresh)
        self._refresh()

    def _below_changed(self, v: int) -> None:
        if self.target.value() < v:
            self.target.setValue(v)
        self._refresh()

    def _refresh(self, *_):
        on = self.active.isChecked()
        for w in (self.below, self.target):
            w.setEnabled(on)
        target = max(self.target.value(), self.below.value())
        if not on:
            self.cost.setText("")
        elif self.have < self.below.value() and target > self.have:
            falta = target - self.have
            pedidos = -(-falta // MAX_PER_ORDER)
            extra = f" em {pedidos} compras" if pedidos > 1 else ""
            self.cost.setText(f"compra agora: {num(falta)} · ≈ {num(falta * self.entry.price)} ouro{extra}")
        else:
            self.cost.setText("estoque ok")

    def rule(self) -> StockRule | None:
        below, target = self.below.value(), max(self.target.value(), self.below.value())
        if not self.active.isChecked() and below == 0 and target == 0:
            return None
        return StockRule(kind=self.entry.kind, id=self.entry.id, enabled=self.active.isChecked(),
                         below=below, target=target)


class InstanceSettingsDialog(QDialog):
    def __init__(self, cfg: InstanceConfig, shop: list[ShopEntry], snapshot: dict | None,
                 icons: IconProvider, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Configurar · {cfg.name}")
        self.resize(1180, 780)
        self.cfg = cfg.model_copy(deep=True)
        self.result_cfg: InstanceConfig | None = None
        self.shop = shop
        self.snap = snapshot or {}
        self.icons = icons
        self._icon_slots: list[tuple[QLabel, str | None, str]] = []

        root = QVBoxLayout(self)
        tabs = QTabWidget()
        self.mode_tab = ModeTab(self.cfg.mode, self.snap)
        tabs.addTab(self.mode_tab, "Modo")
        tabs.addTab(self._stock_tab(), "Estoque")
        tabs.addTab(self._capture_tab(), "Captura")
        tabs.addTab(self._automation_tab(), "Automações do jogo")
        tabs.addTab(self._bonus_tab(), "Bônus")
        root.addWidget(tabs, 1)

        buttons = QDialogButtonBox()
        save = buttons.addButton("Salvar", QDialogButtonBox.AcceptRole)
        save.setObjectName("primary")
        buttons.addButton("Cancelar", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        icons.ready.connect(self._icon_ready)
        self._paint_icons()

    # ------------------------------------------------------------------ ícones
    def _icon_label(self, entry: ShopEntry, px: int = ICON_PX, label: QLabel | None = None) -> QLabel:
        lab = label or QLabel()
        if label is None:
            lab.setFixedSize(px + 8, px + 8)
            lab.setAlignment(Qt.AlignCenter)
            lab.setObjectName("itemIcon")
        self._icon_slots.append((lab, entry.icon, entry.name[:1]))
        return lab

    def _paint_icons(self, only: str | None = None) -> None:
        for lab, path, letter in self._icon_slots:
            if only is not None and path != only:
                continue
            pm = self.icons.pixmap(path, ICON_PX)
            if pm is not None:
                lab.setPixmap(pm)
            elif not lab.text():
                lab.setText(letter)

    def _icon_ready(self, path: str) -> None:
        self._paint_icons(only=path)

    def _have(self, entry: ShopEntry) -> int:
        return int((self.snap.get("inventory") or {}).get(entry.key, 0) or 0)

    # ------------------------------------------------------------------ Estoque
    def _stock_tab(self) -> QWidget:
        st = self.cfg.stock
        w = QWidget()
        lay = QVBoxLayout(w)
        self.stock_on = QCheckBox("Repor estoque automaticamente")
        self.stock_on.setChecked(st.enabled)
        lay.addWidget(self.stock_on)
        lay.addWidget(_note(
            "Quando a quantidade de um item fica abaixo do mínimo, o bot compra no Market do NPC "
            "até chegar no alvo. Cada compra tem no máximo 9.999 unidades; se faltar mais, ele faz outra."
        ))

        limits = QHBoxLayout()
        self.gold_reserve = _spin(st.gold_reserve, 2_000_000_000, " ouro", step=10_000)
        self.max_hour = _spin(st.max_spend_per_hour, 2_000_000_000, " ouro", step=10_000)
        limits.addWidget(QLabel("Nunca gastar abaixo de"))
        limits.addWidget(self.gold_reserve)
        limits.addSpacing(18)
        limits.addWidget(QLabel("Teto de gasto por hora"))
        limits.addWidget(self.max_hour)
        limits.addWidget(_note("(0 = sem teto)"))
        limits.addStretch(1)
        gold = self.snap.get("gold")
        if gold is not None:
            limits.addWidget(QLabel(f"Ouro agora: <b>{num(gold)}</b>"))
        lay.addLayout(limits)

        box = QWidget()
        grid = QGridLayout(box)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        self.stock_rows: list[_StockRow] = []
        row = 0
        for category in ("ball", "heal", "revive"):
            entries = [e for e in self.shop if e.category == category]
            if not entries:
                continue
            head = QLabel(CATEGORY_TITLES.get(category, category))
            head.setObjectName("sectionTitle")
            grid.addWidget(head, row, 0, 1, 8)
            row += 1
            for e in entries:
                r = _StockRow(e, st.rule(e.kind, e.id), self._have(e))
                self._icon_label(e, label=r.icon)
                self.stock_rows.append(r)
                grid.addWidget(r.icon, row, 0)
                grid.addWidget(r.name, row, 1)
                grid.addWidget(r.active, row, 2)
                grid.addWidget(QLabel("se tiver menos de"), row, 3)
                grid.addWidget(r.below, row, 4)
                grid.addWidget(QLabel("completar até"), row, 5)
                grid.addWidget(r.target, row, 6)
                grid.addWidget(r.cost, row, 7)
                row += 1
        grid.setColumnStretch(1, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(box)
        lay.addWidget(scroll, 1)
        if not self.snap.get("inventory"):
            lay.addWidget(_note("As quantidades aparecem quando a conta estiver online."))
        return w

    # ------------------------------------------------------------------ Automações
    def _capture_tab(self) -> QWidget:
        capture = self.cfg.capture
        w = QWidget()
        lay = QVBoxLayout(w)
        self.capture_on = QCheckBox("Capturar automaticamente todo Pokémon selvagem derrotado")
        self.capture_on.setObjectName("bigCheck")
        self.capture_on.setChecked(capture.enabled)
        lay.addWidget(self.capture_on)
        lay.addWidget(_note(
            "O bot tenta uma bola por corpo, como o jogo permite. Só usa bolas já disponíveis na mochila; "
            "não compra bolas automaticamente. Configure a reposição na aba Estoque se quiser."
        ))
        lay.addWidget(QLabel("Bolas permitidas, na ordem de preferência (marca as bolas que o bot pode usar):"))
        self.capture_ball_checks: dict[int, QCheckBox] = {}
        balls = [entry for entry in self.shop if entry.category == "ball"]
        if not balls:
            lay.addWidget(_note("O catálogo de bolas aparece quando a conta estiver online."))
        for entry in balls:
            cb = QCheckBox(f"{entry.name} · {num(entry.price)} ouro na loja")
            cb.setChecked(entry.id in capture.ball_ids)
            self.capture_ball_checks[entry.id] = cb
            lay.addWidget(cb)
        lay.addWidget(_note("Se mais de uma estiver marcada, o bot usa a primeira disponível na ordem acima."))
        lay.addStretch(1)
        self.capture_on.toggled.connect(lambda on: [cb.setEnabled(on) for cb in self.capture_ball_checks.values()])
        for cb in self.capture_ball_checks.values():
            cb.setEnabled(capture.enabled)
        return w

    # ------------------------------------------------------------------ Automações
    def _automation_tab(self) -> QWidget:
        a = self.cfg.automation
        w = QWidget()
        lay = QVBoxLayout(w)
        self.auto_manage = QCheckBox("O bot mantém estas automações no jogo")
        self.auto_manage.setChecked(a.manage)
        lay.addWidget(self.auto_manage)
        lay.addWidget(_note(
            "As automações rodam no servidor do jogo (o mesmo menu de automações do jogo). "
            "Com esta opção desligada o bot não mexe nelas. Ligada, ele só envia quando o jogo estiver diferente do que está aqui."
        ))
        game_now = QHBoxLayout()
        self.game_auto_label = QLabel(self._game_automation_text())
        self.game_auto_label.setObjectName("note")
        self.game_auto_label.setWordWrap(True)
        copy_btn = QPushButton("Copiar o que está no jogo")
        copy_btn.setEnabled(bool(self.snap.get("automation")))
        copy_btn.clicked.connect(self._copy_game_automation)
        game_now.addWidget(self.game_auto_label, 1)
        game_now.addWidget(copy_btn)
        lay.addLayout(game_now)

        self.auto_box = QWidget()
        box = QVBoxLayout(self.auto_box)
        box.setContentsMargins(0, 8, 0, 0)

        hp_row = QHBoxLayout()
        self.auto_potion = QCheckBox("Usar poção quando o HP do pokemon ficar abaixo de")
        self.auto_potion.setChecked(a.auto_potion)
        self.hp = _spin(round(a.hp_threshold * 100), 95, " %", step=5)
        self.hp.setMinimum(5)
        hp_row.addWidget(self.auto_potion)
        hp_row.addWidget(self.hp)
        hp_row.addStretch(1)
        box.addLayout(hp_row)
        self.potion_checks = self._id_checks(box, "heal", a.potion_ids)

        self.auto_revive = QCheckBox("Usar revive quando um pokemon desmaiar")
        self.auto_revive.setChecked(a.auto_revive)
        box.addSpacing(10)
        box.addWidget(self.auto_revive)
        self.revive_checks = self._id_checks(box, "revive", a.revive_ids)

        self.auto_return = QCheckBox("Voltar para a hunt sozinho depois do Centro")
        self.auto_return.setChecked(a.auto_return_hunt)
        box.addSpacing(10)
        box.addWidget(self.auto_return)
        lay.addWidget(self.auto_box)
        lay.addStretch(1)

        self.auto_manage.toggled.connect(self.auto_box.setEnabled)
        self.auto_box.setEnabled(a.manage)
        return w

    def _id_checks(self, parent_layout: QVBoxLayout, category: str, selected: list[int]) -> dict[int, QCheckBox]:
        grid = QGridLayout()
        grid.setContentsMargins(24, 2, 0, 0)
        checks: dict[int, QCheckBox] = {}
        for i, e in enumerate(x for x in self.shop if x.category == category):
            icon = self._icon_label(e, 24)
            cb = QCheckBox(e.name)
            cb.setChecked(e.id in selected)
            checks[e.id] = cb
            cell = QHBoxLayout()
            cell.addWidget(icon)
            cell.addWidget(cb)
            cell.addStretch(1)
            grid.addLayout(cell, i // 3, i % 3)
        parent_layout.addLayout(grid)
        return checks

    def _game_automation_text(self) -> str:
        g = self.snap.get("automation")
        if not g:
            return "No jogo agora: aparece quando a conta estiver online."
        names = {e.id: e.name for e in self.shop}
        names.update({int(k): v for k, v in (g.get("nomes") or {}).items()})
        pots = ", ".join(names.get(i, f"#{i}") for i in g.get("potionIds") or []) or "nenhuma"
        revs = ", ".join(names.get(i, f"#{i}") for i in g.get("reviveIds") or []) or "nenhum"
        hp = round((g.get("hpLimiar") or 0) * 100)
        return (
            f"No jogo agora: poção {'ligada' if g.get('autoPotion') else 'desligada'} abaixo de {hp}% ({pots}) · "
            f"revive {'ligado' if g.get('autoRevive') else 'desligado'} ({revs}) · "
            f"volta para a hunt: {'sim' if g.get('autoVoltarHunt') else 'não'}"
        )

    def _copy_game_automation(self) -> None:
        g = self.snap.get("automation") or {}
        self.auto_potion.setChecked(bool(g.get("autoPotion")))
        self.hp.setValue(max(5, round((g.get("hpLimiar") or 0.3) * 100)))
        for i, cb in self.potion_checks.items():
            cb.setChecked(i in (g.get("potionIds") or []))
        self.auto_revive.setChecked(bool(g.get("autoRevive")))
        for i, cb in self.revive_checks.items():
            cb.setChecked(i in (g.get("reviveIds") or []))
        self.auto_return.setChecked(bool(g.get("autoVoltarHunt")))

    # ------------------------------------------------------------------ Bônus
    def _bonus_tab(self) -> QWidget:
        b = self.cfg.bonuses
        status = {t["key"]: t["status"] for t in self.snap.get("tasks") or []}
        w = QWidget()
        lay = QVBoxLayout(w)

        def option(title: str, text: str, checked: bool, key: str) -> QCheckBox:
            cb = QCheckBox(title)
            cb.setObjectName("bigCheck")
            cb.setChecked(checked)
            lay.addWidget(cb)
            lay.addWidget(_note(text))
            if key in status:
                s = QLabel(f"Agora: {status[key]}")
                s.setObjectName("statusLine")
                lay.addWidget(s)
            lay.addSpacing(10)
            return cb

        self.b_passe = option(
            "Passe de Batalha", "Resgata o prêmio do dia (a partir do Nv 10). O dia vira às 00:00 de Brasília.",
            b.passe, "passe")
        self.b_prey = option(
            "Prey (roletada grátis)",
            "Faz a roletada grátis do dia e escolhe a espécie: primeiro uma da hunt atual; senão a da hunt de "
            "nível mais alto que o seu time já aguenta. O Prey vira às 18:00 de Brasília. Roletadas pagas: nunca.",
            b.prey_free, "prey")
        self.b_incubator = option(
            "Chocadeira", "Coloca os ovos da mochila nas chocadeiras livres (Shiny Egg primeiro, depois P4, P3, P2). "
                          "O ovo choca sozinho.",
            b.incubator, "incubator")
        lay.addWidget(_note(
            "Fora do bot de propósito: tudo que usa diamante ou Gemas, bônus de Twitch/Kick, Discord e votos em sites "
            "externos, e as roletadas pagas do Prey."
        ))
        lay.addStretch(1)
        return w

    # ------------------------------------------------------------------ salvar
    def _save(self) -> None:
        c = self.cfg
        problem = self.mode_tab.validation_error()
        if problem:
            QMessageBox.warning(self, "Modo", problem)
            return
        self.mode_tab.apply(c.mode)
        c.stock.enabled = self.stock_on.isChecked()
        c.stock.gold_reserve = self.gold_reserve.value()
        c.stock.max_spend_per_hour = self.max_hour.value()
        c.stock.rules = [r for r in (row.rule() for row in self.stock_rows) if r is not None]

        c.capture.enabled = self.capture_on.isChecked()
        c.capture.ball_ids = [i for i, cb in self.capture_ball_checks.items() if cb.isChecked()]

        a = c.automation
        a.manage = self.auto_manage.isChecked()
        a.auto_potion = self.auto_potion.isChecked()
        a.hp_threshold = self.hp.value() / 100
        a.potion_ids = [i for i, cb in self.potion_checks.items() if cb.isChecked()]
        a.auto_revive = self.auto_revive.isChecked()
        a.revive_ids = [i for i, cb in self.revive_checks.items() if cb.isChecked()]
        a.auto_return_hunt = self.auto_return.isChecked()

        c.bonuses.passe = self.b_passe.isChecked()
        c.bonuses.prey_free = self.b_prey.isChecked()
        c.bonuses.incubator = self.b_incubator.isChecked()

        self.result_cfg = InstanceConfig.model_validate(c.model_dump())
        self.accept()
