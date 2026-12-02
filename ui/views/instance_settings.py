"""Configuração de uma conta: Modo · Estoque · Automações do jogo · Captura · Bônus.

Edita uma cópia da configuração; só vale quando o usuário clica em Salvar.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QRadioButton,
    QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from core.config import CatchConfig, InstanceConfig, StockRule
from game.catalog import CATEGORY_TITLES, DEFAULT_BALLS, MAX_PER_ORDER, ShopEntry

CATCH_RISK = (
    "<b>Atenção:</b> no jogo, arremessar pokebola sozinho é benefício VIP. Sem VIP, deixar o bot "
    "arremessar pode ir contra as regras do jogo e <b>a conta pode ser banida</b>. O bot não se esconde: "
    "só joga dentro dos limites do próprio jogo (uma bola por corpo, no mínimo 1,2 s entre arremessos, "
    "e para quando o jogo recusa). Ligar é por sua conta e risco."
)
BALL_ORDERS = [("cheap", "Mais barata primeiro"), ("best", "Melhor primeiro")]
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


def order_balls(ids: list[int], prices: dict[int, int], order: str) -> list[int]:
    """Ordem de uso das bolas: pelo preço do Market; as que não estão à venda contam como as melhores."""
    ranked = sorted({int(i) for i in ids}, key=lambda i: (prices.get(i) is None, prices.get(i) or 0, i))
    return ranked if order == "cheap" else ranked[::-1]


def guess_ball_order(ids: list[int], prices: dict[int, int]) -> str:
    ids = [int(i) for i in ids]
    if len(ids) > 1 and ids == order_balls(ids, prices, "best") and ids != order_balls(ids, prices, "cheap"):
        return "best"
    return "cheap"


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
        tabs.addTab(self._automation_tab(), "Automações do jogo")
        tabs.addTab(self._catch_tab(), "Captura")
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

    # ------------------------------------------------------------------ Captura
    def _catch_balls(self) -> list[tuple[int, str, int | None, ShopEntry | None]]:
        """(id, nome, preço, entrada do Market): as bolas do Market e as outras que a conta tem."""
        out = [(e.id, e.name, e.price, e) for e in self.shop if e.category == "ball"]
        known = {b[0] for b in out}
        names = {int(b["id"]): b["nome"] for b in DEFAULT_BALLS}
        names[5] = "Beast Ball"
        extra = set(self.cfg.catch.ball_ids)
        for key, qty in (self.snap.get("inventory") or {}).items():
            if key.startswith("ball:") and key[5:].isdigit() and qty:
                extra.add(int(key[5:]))
        for bid in sorted(extra - known):
            out.append((bid, names.get(bid, f"Bola #{bid}"), None, None))
        return out

    def _catch_tab(self) -> QWidget:
        cc = self.cfg.catch
        status = {t["key"]: t["status"] for t in self.snap.get("tasks") or []}
        w = QWidget()
        lay = QVBoxLayout(w)
        self.catch_on = QCheckBox("Arremessar pokebola nos pokemons derrotados")
        self.catch_on.setObjectName("bigCheck")
        self.catch_on.setChecked(cc.enabled)
        lay.addWidget(self.catch_on)
        risk = _note(CATCH_RISK)
        risk.setTextFormat(Qt.RichText)
        lay.addWidget(risk)
        if "catch" in status:
            s = QLabel(f"Agora: {status['catch']}")
            s.setObjectName("statusLine")
            lay.addWidget(s)

        self.catch_box = QWidget()
        box = QVBoxLayout(self.catch_box)
        box.setContentsMargins(0, 8, 0, 0)

        head = QLabel("Em quais pokemons")
        head.setObjectName("sectionTitle")
        box.addWidget(head)
        self.catch_targets = QButtonGroup(self)
        self.catch_radios: dict[str, QRadioButton] = {}
        for key, text in (("uncaught", "Só espécies que ainda faltam na minha Pokédex"),
                          ("all", "Todos os corpos"),
                          ("species", "Só as espécies que eu escolher")):
            rb = QRadioButton(text)
            rb.setChecked(cc.targets == key)
            self.catch_targets.addButton(rb)
            self.catch_radios[key] = rb
            box.addWidget(rb)

        self.species_box = QWidget()
        sp = QVBoxLayout(self.species_box)
        sp.setContentsMargins(24, 2, 0, 0)
        species = self.snap.get("species") or []
        listed = {int(s["id"]) for s in species}
        self._catch_hidden_species = [i for i in cc.species_ids if i not in listed]
        self.species_filter = QLineEdit()
        self.species_filter.setPlaceholderText("Filtrar espécies…")
        self.species_filter.setClearButtonEnabled(True)
        self.species_list = QListWidget()
        self.species_list.setMinimumHeight(180)
        for s in sorted(species, key=lambda s: str(s.get("nome") or "").casefold()):
            text = str(s.get("nome") or f"#{s['id']}") + ("   · já capturado" if s.get("caught") else "")
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, int(s["id"]))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if int(s["id"]) in cc.species_ids else Qt.Unchecked)
            self.species_list.addItem(item)
        self.species_filter.textChanged.connect(self._filter_species)
        sp.addWidget(self.species_filter)
        sp.addWidget(self.species_list, 1)
        if not species:
            sp.addWidget(_note("A lista de espécies aparece quando a conta estiver online."))
        if self._catch_hidden_species:
            sp.addWidget(_note(f"Mais {len(self._catch_hidden_species)} espécie(s) escolhida(s) antes "
                               "que não estão na lista agora continuam valendo."))
        self.species_until = QCheckBox("Parar de arremessar numa espécie depois de capturá-la")
        self.species_until.setChecked(cc.species_until_caught)
        sp.addWidget(self.species_until)
        box.addWidget(self.species_box, 1)

        box.addSpacing(10)
        head = QLabel("Quais bolas")
        head.setObjectName("sectionTitle")
        box.addWidget(head)
        balls = self._catch_balls()
        self._catch_prices = {bid: price for bid, _n, price, _e in balls if price is not None}
        grid = QGridLayout()
        grid.setContentsMargins(24, 2, 0, 0)
        self.catch_ball_checks: dict[int, QCheckBox] = {}
        inv = self.snap.get("inventory") or {}
        for i, (bid, name, _price, entry) in enumerate(balls):
            have = inv.get(f"ball:{bid}")
            cb = QCheckBox(name + (f" (tenho {num(have)})" if have is not None else ""))
            cb.setChecked(bid in cc.ball_ids)
            self.catch_ball_checks[bid] = cb
            cell = QHBoxLayout()
            if entry is not None:
                cell.addWidget(self._icon_label(entry, 24))
            cell.addWidget(cb)
            cell.addStretch(1)
            grid.addLayout(cell, i // 3, i % 3)
        box.addLayout(grid)
        order_row = QHBoxLayout()
        order_row.setContentsMargins(24, 4, 0, 0)
        order_row.addWidget(QLabel("Usar"))
        self.catch_order = QComboBox()
        for key, text in BALL_ORDERS:
            self.catch_order.addItem(text, key)
        self.catch_order.setCurrentIndex(
            [k for k, _t in BALL_ORDERS].index(guess_ball_order(cc.ball_ids, self._catch_prices)))
        order_row.addWidget(self.catch_order)
        order_row.addWidget(_note("(quando acabar uma, passa para a próxima marcada)"))
        order_row.addStretch(1)
        box.addLayout(order_row)
        lay.addWidget(self.catch_box, 1)

        def refresh(*_):
            self.catch_box.setEnabled(self.catch_on.isChecked())
            self.species_box.setEnabled(self.catch_radios["species"].isChecked())
        self.catch_on.toggled.connect(refresh)
        for rb in self.catch_radios.values():
            rb.toggled.connect(refresh)
        refresh()
        return w

    def _filter_species(self, text: str) -> None:
        needle = text.strip().casefold()
        for i in range(self.species_list.count()):
            item = self.species_list.item(i)
            item.setHidden(bool(needle) and needle not in item.text().casefold())

    def _catch_values(self) -> dict:
        targets = next((k for k, rb in self.catch_radios.items() if rb.isChecked()), "uncaught")
        species = [self.species_list.item(i).data(Qt.UserRole) for i in range(self.species_list.count())
                   if self.species_list.item(i).checkState() == Qt.Checked]
        chosen = [bid for bid, cb in self.catch_ball_checks.items() if cb.isChecked()]
        return {
            "enabled": self.catch_on.isChecked(),
            "targets": targets,
            "species_ids": sorted({int(i) for i in species} | set(self._catch_hidden_species)),
            "species_until_caught": self.species_until.isChecked(),
            "ball_ids": order_balls(chosen, self._catch_prices, self.catch_order.currentData() or "cheap"),
        }

    def _catch_problem(self, v: dict) -> str | None:
        if not v["enabled"]:
            return None
        if not v["ball_ids"]:
            return "Marque pelo menos uma bola para a captura."
        if v["targets"] == "species" and not v["species_ids"]:
            return "Escolha pelo menos uma espécie (ou mude para outra opção)."
        return None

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
        catch = self._catch_values()
        problem = self._catch_problem(catch)
        if problem:
            QMessageBox.warning(self, "Captura", problem)
            return
        if catch["enabled"] and not c.catch.enabled:
            answer = QMessageBox.question(
                self, "Captura",
                "Sem VIP, arremessar sozinho pode ir contra as regras do jogo e a conta pode ser banida.\n\n"
                "Ligar a captura nesta conta mesmo assim?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
        self.mode_tab.apply(c.mode)
        c.stock.enabled = self.stock_on.isChecked()
        c.stock.gold_reserve = self.gold_reserve.value()
        c.stock.max_spend_per_hour = self.max_hour.value()
        c.stock.rules = [r for r in (row.rule() for row in self.stock_rows) if r is not None]

        a = c.automation
        a.manage = self.auto_manage.isChecked()
        a.auto_potion = self.auto_potion.isChecked()
        a.hp_threshold = self.hp.value() / 100
        a.potion_ids = [i for i, cb in self.potion_checks.items() if cb.isChecked()]
        a.auto_revive = self.auto_revive.isChecked()
        a.revive_ids = [i for i, cb in self.revive_checks.items() if cb.isChecked()]
        a.auto_return_hunt = self.auto_return.isChecked()

        c.catch = CatchConfig.model_validate(catch)

        c.bonuses.passe = self.b_passe.isChecked()
        c.bonuses.prey_free = self.b_prey.isChecked()
        c.bonuses.incubator = self.b_incubator.isChecked()

        self.result_cfg = InstanceConfig.model_validate(c.model_dump())
        self.accept()
