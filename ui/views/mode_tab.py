"""Aba "Modo" do Configurar: objetivo da conta (XP, Ouro, Hunt), regras e o ranking de hunts."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QRadioButton, QSpinBox, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from core.config import ModeConfig
from ui.formatting import num

MODES = (("off", "Desligado"), ("xp", "Farm XP"), ("gold", "Farm Ouro"), ("hunt", "Hunt"))
AREAS = (("kanto", "Kanto"), ("orre", "Orre (regiões novas)"), ("outland", "Outland"))
METRIC_TITLES = {"xp": "XP do treinador", "xp_pokemon": "XP do pokemon", "gold": "ouro líquido"}
COLUMNS = ("#", "Hunt", "Nv", "Tipos", "Melhor pokemon", "Abates/h", "XP/h", "Ouro/h", "Poções/h",
           "Ouro após poções/h", "Fonte", "Situação")

OK_COLOR = QColor("#17c964")
BAD_COLOR = QColor("#f31260")


def _note(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("note")
    lab.setWordWrap(True)
    return lab


def _spin(value: int, lo: int, hi: int, suffix: str = "") -> QSpinBox:
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setValue(int(value))
    s.setGroupSeparatorShown(True)
    if suffix:
        s.setSuffix(suffix)
    s.setMinimumWidth(90)
    return s


class _SortItem(QTableWidgetItem):
    """Ordena pelo número guardado em UserRole quando houver."""

    def __lt__(self, other: QTableWidgetItem) -> bool:
        a, b = self.data(Qt.UserRole), other.data(Qt.UserRole)
        if a is not None and b is not None:
            return float(a) < float(b)
        return self.text().lower() < other.text().lower()


def _num_item(value: float | int, text: str | None = None) -> QTableWidgetItem:
    it = _SortItem(text if text is not None else num(value))
    it.setData(Qt.UserRole, float(value))
    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return it


class ModeTab(QWidget):
    def __init__(self, mode: ModeConfig, snapshot: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.mode = mode
        info = (snapshot or {}).get("mode") or {}
        self.team = info.get("team") or []
        self.hunts = info.get("hunts") or []
        self.ranking = info.get("ranking") or []
        self.metric_key = info.get("metric") or "xp"
        self.summary = info.get("summary") or {}

        lay = QVBoxLayout(self)
        lay.addWidget(self._mode_row())
        lay.addWidget(_note(
            "O bot escolhe a hunt e o pokemon ativo sozinho, sempre levando em conta o tipo do pokemon contra o "
            "selvagem e o nível: um pokemon Nv 18 não vai para uma hunt Nv 19 (a não ser que você libere abaixo). "
            "Troca de hunt só fora de luta e nunca pelo \"desistir\" (que custa XP)."
        ))
        lay.addWidget(_note("Este ranking estima combate e poções. Para o custo completo, incluindo bolas e revives, "
                            "use Analisar hunt no Deck ou no cartão da conta."))
        top = QHBoxLayout()
        top.addWidget(self._goal_box(), 1)
        top.addWidget(self._rules_box(), 1)
        lay.addLayout(top)
        lay.addWidget(self._table_box(), 1)
        self._mode_changed()

    # ------------------------------------------------------------------ modo
    def _mode_row(self) -> QWidget:
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        title = QLabel("Objetivo da conta:")
        title.setObjectName("sectionTitle")
        row.addWidget(title)
        self.mode_group = QButtonGroup(self)
        self.mode_buttons: dict[str, QRadioButton] = {}
        for key, label in MODES:
            rb = QRadioButton(label)
            rb.setChecked(self.mode.mode == key)
            self.mode_group.addButton(rb)
            self.mode_buttons[key] = rb
            rb.toggled.connect(self._mode_changed)
            rb.setMinimumWidth(rb.fontMetrics().horizontalAdvance(label) + 36)
            row.addWidget(rb)
        row.addStretch(1)
        if self.summary.get("hunt"):
            s = self.summary
            now = QLabel(f"Alvo do bot: <b>{s['hunt']}</b> (Nv {s.get('level')}) com <b>{s.get('pokemon')}</b>")
            now.setObjectName("statusLine")
            row.addWidget(now)
        return w

    def _selected_mode(self) -> str:
        return next((k for k, rb in self.mode_buttons.items() if rb.isChecked()), "off")

    # ------------------------------------------------------------------ objetivo
    def _goal_box(self) -> QGroupBox:
        m = self.mode
        box = QGroupBox("Objetivo")
        lay = QVBoxLayout(box)

        # XP
        self.xp_panel = QWidget()
        xp = QVBoxLayout(self.xp_panel)
        xp.setContentsMargins(0, 0, 0, 0)
        self.xp_trainer = QRadioButton("XP do treinador: o bot escolhe a melhor hunt e o melhor pokemon")
        self.xp_pokemon = QRadioButton("Upar um pokemon (ele fica de ativo):")
        grp = QButtonGroup(self)
        grp.addButton(self.xp_trainer)
        grp.addButton(self.xp_pokemon)
        self.xp_trainer.setChecked(m.xp_target == "trainer")
        self.xp_pokemon.setChecked(m.xp_target == "pokemon")
        self.level_combo = QComboBox()
        for p in self.team:
            self.level_combo.addItem(f"{p.get('nome')} Nv {p.get('level')}", p.get("id"))
        if m.level_pokemon_id is not None:
            i = self.level_combo.findData(m.level_pokemon_id)
            if i < 0:
                self.level_combo.addItem(f"pokemon #{m.level_pokemon_id} (fora do time)", m.level_pokemon_id)
                i = self.level_combo.count() - 1
            self.level_combo.setCurrentIndex(i)
        if not self.team:
            self.level_combo.addItem("(o time aparece com a conta online)", None)
        xp.addWidget(self.xp_trainer)
        prow = QHBoxLayout()
        prow.addWidget(self.xp_pokemon)
        prow.addWidget(self.level_combo, 1)
        xp.addLayout(prow)
        self.xp_trainer.toggled.connect(self._mode_changed)
        lay.addWidget(self.xp_panel)

        # Ouro
        self.gold_panel = _note(
            "Ouro líquido por hora = ouro dos abates − custo estimado das poções gastas. "
            "Depois de ~10 min numa hunt vale o número medido de verdade.")
        lay.addWidget(self.gold_panel)

        # Hunt
        self.hunt_panel = QWidget()
        hp = QVBoxLayout(self.hunt_panel)
        hp.setContentsMargins(0, 0, 0, 0)
        self.hunt_fixed = QRadioButton("Hunt fixa:")
        self.hunt_random = QRadioButton("Sortear hunts com espécie ainda não capturada")
        g2 = QButtonGroup(self)
        g2.addButton(self.hunt_fixed)
        g2.addButton(self.hunt_random)
        self.hunt_combo = QComboBox()
        self.hunt_combo.setMaxVisibleItems(25)
        for h in sorted(self.hunts, key=lambda h: (int(h.get("nivel") or 0), h.get("nome") or "")):
            self.hunt_combo.addItem(f"Nv {h.get('nivel')} · {h.get('nome')}", h.get("slug"))
        if m.hunt_slug:
            i = self.hunt_combo.findData(m.hunt_slug)
            if i < 0:
                self.hunt_combo.addItem(m.hunt_slug, m.hunt_slug)
                i = self.hunt_combo.count() - 1
            self.hunt_combo.setCurrentIndex(i)
        if not self.hunts and not m.hunt_slug:
            self.hunt_combo.addItem("(as hunts aparecem com a conta online)", None)
        use_random = m.random_uncaught and not m.hunt_slug
        self.hunt_random.setChecked(use_random)
        self.hunt_fixed.setChecked(not use_random)
        frow = QHBoxLayout()
        frow.addWidget(self.hunt_fixed)
        frow.addWidget(self.hunt_combo, 1)
        hp.addLayout(frow)
        rrow = QHBoxLayout()
        rrow.addWidget(self.hunt_random)
        rrow.addStretch(1)
        rrow.addWidget(QLabel("concluir com"))
        self.captures = _spin(m.captures_to_finish, 1, 100, " captura(s)")
        rrow.addWidget(self.captures)
        hp.addLayout(rrow)
        hp.addWidget(_note(
            "A hunt conta como concluída quando a espécie dela tem as capturas na Pokédex. "
            "Hoje a captura é a do próprio jogo (\"bola até capturar\", só com VIP) ou a sua; "
            "o arremesso de bolas pelo bot entra na fase 4."))
        self.hunt_fixed.toggled.connect(self._mode_changed)
        lay.addWidget(self.hunt_panel)

        self.off_panel = _note("Com o modo desligado o bot não mexe na hunt nem no pokemon ativo. "
                               "A tabela abaixo mostra mesmo assim o que ele faria.")
        lay.addWidget(self.off_panel)
        lay.addStretch(1)
        return box

    # ------------------------------------------------------------------ regras
    def _rules_box(self) -> QGroupBox:
        m = self.mode
        box = QGroupBox("Regras")
        grid = QGridLayout(box)
        r = 0
        self.choose_pk = QCheckBox("Escolher o melhor pokemon ativo para cada hunt (tipo × nível)")
        self.choose_pk.setChecked(m.choose_pokemon)
        grid.addWidget(self.choose_pk, r, 0, 1, 4)
        r += 1
        grid.addWidget(QLabel("Margem de sobrevivência"), r, 0)
        self.margin = QDoubleSpinBox()
        self.margin.setRange(1.0, 10.0)
        self.margin.setSingleStep(0.5)
        self.margin.setDecimals(1)
        self.margin.setSuffix(" ×")
        self.margin.setValue(m.survival_margin)
        grid.addWidget(self.margin, r, 1)
        grid.addWidget(_note("golpe/luta do selvagem tira no máx. 1/margem do HP"), r, 2, 1, 2)
        r += 1
        grid.addWidget(QLabel("Hunt acima do pokemon até"), r, 0)
        self.level_margin = _spin(m.level_margin, 0, 1000, " Nv")
        grid.addWidget(self.level_margin, r, 1)
        grid.addWidget(QLabel("+ com vantagem ×2,5"), r, 2)
        self.strong_bonus = _spin(m.strong_type_bonus, 0, 1000, " Nv")
        grid.addWidget(self.strong_bonus, r, 3)
        r += 1
        grid.addWidget(QLabel("Nível da hunt"), r, 0)
        self.min_level = _spin(m.min_level, 0, 1_000_000)
        self.min_level.setSpecialValueText("sem mínimo")
        self.max_level = _spin(m.max_level, 0, 1_000_000)
        self.max_level.setSpecialValueText("sem máximo")
        grid.addWidget(self.min_level, r, 1)
        grid.addWidget(QLabel("até"), r, 2)
        grid.addWidget(self.max_level, r, 3)
        r += 1
        grid.addWidget(QLabel("Regiões"), r, 0)
        areas = QHBoxLayout()
        self.area_checks: dict[str, QCheckBox] = {}
        for key, label in AREAS:
            cb = QCheckBox(label)
            cb.setChecked(key in m.areas)
            self.area_checks[key] = cb
            areas.addWidget(cb)
        areas.addStretch(1)
        grid.addLayout(areas, r, 1, 1, 3)
        r += 1
        grid.addWidget(QLabel("Ficar no mínimo"), r, 0)
        self.min_stay = _spin(m.min_stay_min, 1, 240, " min")
        grid.addWidget(self.min_stay, r, 1)
        grid.addWidget(QLabel("trocar se render"), r, 2)
        self.gain = _spin(m.switch_gain_pct, 0, 500, " % a mais")
        grid.addWidget(self.gain, r, 3)
        r += 1
        self.explore = QCheckBox("De hora em hora, medir a 2ª melhor por alguns minutos")
        self.explore.setChecked(m.explore)
        grid.addWidget(self.explore, r, 0, 1, 4)
        r += 1
        grid.addWidget(QLabel("Desmaios tolerados"), r, 0)
        self.faints = QDoubleSpinBox()
        self.faints.setRange(0, 100)
        self.faints.setDecimals(1)
        self.faints.setSuffix(" /h")
        self.faints.setValue(m.max_faints_h)
        grid.addWidget(self.faints, r, 1)
        grid.addWidget(_note("0 = desmaiou uma vez, a hunt sai da lista para aquele pokemon"), r, 2, 1, 2)
        grid.setColumnStretch(3, 1)
        return box

    # ------------------------------------------------------------------ tabela
    def _table_box(self) -> QGroupBox:
        title = METRIC_TITLES.get(self.metric_key, self.metric_key)
        box = QGroupBox(f"Hunts para o time agora (ordenadas por {title}/h)")
        lay = QVBoxLayout(box)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(len(COLUMNS) - 1, QHeaderView.Stretch)
        self._fill_table()
        self.table.setSortingEnabled(True)
        self.table.sortItems(0, Qt.AscendingOrder)  # ordem do ranking
        lay.addWidget(self.table)
        if not self.ranking:
            lay.addWidget(_note("O ranking aparece com a conta online (leva alguns segundos para calcular)."))
        else:
            lay.addWidget(_note(
                "Estimativa do simulador de combate do bot (fórmulas do jogo conferidas com batalhas reais). "
                "\"Fonte\" mostra quanto já foi medido de verdade naquela hunt com aquele pokemon. "
                "Depois de mudar o modo, salve: o ranking é refeito em seguida."))
        return box

    def _fill_table(self) -> None:
        rows = self.ranking
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            self.table.setItem(i, 0, _num_item(i + 1))
            name = _SortItem(r.get("name") or r.get("slug"))
            name.setToolTip(r.get("slug") or "")
            self.table.setItem(i, 1, name)
            self.table.setItem(i, 2, _num_item(r.get("level") or 0))
            self.table.setItem(i, 3, _SortItem(" / ".join(t.title() for t in r.get("types") or [])))
            self.table.setItem(i, 4, _SortItem(f"{r.get('pokemon')} Nv {r.get('pokemon_level')}"))
            self.table.setItem(i, 5, _num_item(r.get("kills_h") or 0))
            self.table.setItem(i, 6, _num_item(r.get("xp_h") or 0))
            self.table.setItem(i, 7, _num_item(r.get("gold_h") or 0))
            self.table.setItem(i, 8, _num_item(r.get("potion_h") or 0))
            self.table.setItem(i, 9, _num_item(r.get("net_gold_h") or 0))
            trust = float(r.get("trust") or 0)
            src = f"medido {trust:.0%} ({r.get('measured_min', 0):.0f} min)" if trust > 0 else "estimado"
            src_item = _SortItem(src)
            src_item.setData(Qt.UserRole, trust)
            self.table.setItem(i, 10, src_item)
            ok = bool(r.get("viable"))
            status = _SortItem("ok" if ok else (r.get("reason") or "arriscada"))
            status.setData(Qt.UserRole, 1.0 if ok else 0.0)
            status.setForeground(OK_COLOR if ok else BAD_COLOR)
            hit = float(r.get("hit_frac") or 0)
            fight = float(r.get("fight_frac") or 0)
            status.setToolTip(f"golpe mais forte do selvagem: {hit:.0%} do HP · pior luta: {fight:.0%} do HP")
            self.table.setItem(i, 11, status)

    # ------------------------------------------------------------------ estado
    def _mode_changed(self, *_) -> None:
        mode = self._selected_mode()
        self.xp_panel.setVisible(mode == "xp")
        self.gold_panel.setVisible(mode == "gold")
        self.hunt_panel.setVisible(mode == "hunt")
        self.off_panel.setVisible(mode == "off")
        self.level_combo.setEnabled(self.xp_pokemon.isChecked())
        self.hunt_combo.setEnabled(self.hunt_fixed.isChecked())
        self.captures.setEnabled(self.hunt_random.isChecked())

    def apply(self, m: ModeConfig) -> None:
        """Copia o que está na tela para `m`."""
        m.mode = self._selected_mode()
        m.xp_target = "pokemon" if self.xp_pokemon.isChecked() else "trainer"
        pid = self.level_combo.currentData()
        m.level_pokemon_id = int(pid) if pid is not None else None
        if self.hunt_fixed.isChecked():
            m.hunt_slug = self.hunt_combo.currentData()
            m.random_uncaught = False
        else:
            m.hunt_slug = None
            m.random_uncaught = True
        m.captures_to_finish = self.captures.value()
        m.choose_pokemon = self.choose_pk.isChecked()
        m.survival_margin = self.margin.value()
        m.level_margin = self.level_margin.value()
        m.strong_type_bonus = self.strong_bonus.value()
        m.min_level = self.min_level.value()
        m.max_level = self.max_level.value()
        m.areas = [k for k, cb in self.area_checks.items() if cb.isChecked()]
        m.min_stay_min = self.min_stay.value()
        m.switch_gain_pct = self.gain.value()
        m.explore = self.explore.isChecked()
        m.max_faints_h = self.faints.value()

    def validation_error(self) -> str | None:
        mode = self._selected_mode()
        if mode == "xp" and self.xp_pokemon.isChecked() and self.level_combo.currentData() is None:
            return "Escolha o pokemon para upar."
        if mode == "hunt" and self.hunt_fixed.isChecked() and not self.hunt_combo.currentData():
            return "Escolha a hunt fixa (ou a opção de sortear)."
        if not any(cb.isChecked() for cb in self.area_checks.values()):
            return "Marque pelo menos uma região."
        return None
