"""Captura, o que veio da branch igor por cima da CaptureTask (bot/capture.py):
espécies escolhidas, regras de campo do ball.throw, lista de espécies na tela e a aba Captura.
O resto da captura está em tests/test_phase4.py.
"""
import os

import pytest

from core.actions import ActionRejected, check_allowed
from core.config import AppConfig, CaptureConfig, InstanceConfig
from tests import test_fixes as fx
from tests import test_phase2 as p2
from tests import test_phase4 as p4


# ================================================================= espécies escolhidas
def species_setup(**cc):
    return p4.setup(CaptureConfig(**{"enabled": True, "ball_ids": [1, 4], "targets": "species", **cc}))


def test_species_mode_throws_only_at_chosen_species():
    engine, host, clock, task = species_setup(species_ids=[90])
    engine.on_battle_events([p4.spawn(1, 46, "Paras"), p4.spawn(2, 90, "Shellder"),
                             p4.death(1, "Paras"), p4.death(2, "Shellder")])
    p4.tick(engine, clock)
    assert p4.throws(host) == [(4, 2)]        # Shellder escolhido, mesmo já tendo 3 na Pokédex
    assert 1 not in task.corpses              # Paras não foi escolhido


def test_species_mode_can_stop_at_the_limit():
    engine, host, clock, task = species_setup(species_ids=[46, 90], species_until_count=True, until_count=3)
    engine.on_battle_events([p4.spawn(1, 46, "Paras"), p4.spawn(2, 90, "Shellder"),
                             p4.death(1, "Paras"), p4.death(2, "Shellder")])
    p4.tick(engine, clock)
    p4.tick(engine, clock)
    assert [slot for _ball, slot in p4.throws(host)] == [1]   # Shellder já tem 3: para; Paras tem 0


def test_species_mode_with_nothing_chosen_throws_nothing():
    engine, host, clock, task = species_setup(species_ids=[])
    engine.on_battle_events([p4.spawn(1, 46, "Paras"), p4.death(1, "Paras")])
    p4.tick(engine, clock)
    assert p4.throws(host) == []


def test_capture_is_off_by_default():
    assert AppConfig().instances[0].capture.enabled is False


# ================================================================= regras do ball.throw
@pytest.mark.parametrize("msg", [
    {"t": "ball.throw", "ballId": 0, "slot": 1},
    {"t": "ball.throw", "ballId": True, "slot": 1},
    {"t": "ball.throw", "ballId": 1, "slot": -1},
    {"t": "ball.throw", "ballId": "1", "slot": 1},
    {"t": "ball.throw", "slot": 1},
])
def test_ball_throw_fields_are_checked(msg):
    with pytest.raises(ActionRejected):
        check_allowed(msg)


def test_valid_ball_throw_passes():
    check_allowed({"t": "ball.throw", "ballId": 5, "slot": 0})


# ================================================================= instância
make_instance = fx.make_instance


def test_instance_lists_species_with_pokedex_state(make_instance):
    inst = make_instance()
    inst._handle(p2.welcome(pokedex={"46": {"c": 1}}))
    snap = inst.snapshot()
    assert {"id": 46, "nome": "Paras", "caught": True} in snap["species"]
    assert {"id": 95, "nome": "Onix", "caught": False} in snap["species"]


# ================================================================= aba Captura
@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "minimal")   # sem janela; "offscreen" quebra em alguns Windows
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class NoIcons:
    def __init__(self):
        from PySide6.QtCore import QObject, Signal

        class _Sig(QObject):
            ready = Signal(str)
        self._sig = _Sig()
        self.ready = self._sig.ready

    def pixmap(self, path, px):
        return None


SNAP = {
    "species": [{"id": 46, "nome": "Paras", "caught": True}, {"id": 95, "nome": "Onix", "caught": False}],
    "inventory": {"ball:1": 35, "ball:4": 484, "ball:5": 2},
}


def capture_dialog(cfg: InstanceConfig, snap: dict | None = None, shop=None):
    from ui.views.instance_settings import InstanceSettingsDialog
    return InstanceSettingsDialog(cfg, p2.SHOP if shop is None else shop, SNAP if snap is None else snap, NoIcons())


def check_species(d, species_id):
    from PySide6.QtCore import Qt
    for i in range(d.species_list.count()):
        item = d.species_list.item(i)
        if item.data(Qt.UserRole) == species_id:
            item.setCheckState(Qt.Checked)


def test_capture_tab_saves_species_choice(qapp, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or QMessageBox.Yes)
    d = capture_dialog(InstanceConfig(id="c", name="C"))
    assert set(d.capture_ball_checks) == {1, 2, 3, 4, 5}     # Market + Beast Ball que a conta tem
    d.capture_on.setChecked(True)
    d.capture_species.setChecked(True)
    check_species(d, 95)
    d.species_until.setChecked(True)
    assert d.capture_until.isEnabled()
    d.capture_until.setValue(2)
    d.capture_ball_checks[5].setChecked(True)
    d.capture_prefer.setCurrentIndex(1)                     # a mais barata
    d._save()
    assert asked, "ligar a captura pede confirmação do risco"
    cc = d.result_cfg.capture
    assert cc.enabled and cc.targets == "species" and cc.species_ids == [95]
    assert cc.species_until_count and cc.until_count == 2
    assert cc.ball_ids == [1, 5] and cc.prefer == "cheap"


def test_capture_tab_refuses_to_enable_without_confirmation(qapp, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)
    d = capture_dialog(InstanceConfig(id="c", name="C"))
    d.capture_on.setChecked(True)
    d._save()
    assert d.result_cfg is None


def test_capture_tab_needs_a_ball_and_a_species(qapp, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    cfg = InstanceConfig(id="c", name="C", capture=CaptureConfig(enabled=True, ball_ids=[1]))
    d = capture_dialog(cfg)
    d.capture_ball_checks[1].setChecked(False)
    d._save()
    assert d.result_cfg is None and "bola" in warned[-1]
    d.capture_ball_checks[1].setChecked(True)
    d.capture_species.setChecked(True)
    d._save()
    assert d.result_cfg is None and "espécie" in warned[-1]


def test_capture_tab_keeps_choices_it_cannot_show(qapp):
    cfg = InstanceConfig(id="c", name="C", capture=CaptureConfig(
        targets="species", species_ids=[95, 999], ball_ids=[4, 7]))
    d = capture_dialog(cfg)
    d._save()
    cc = d.result_cfg.capture
    assert cc.species_ids == [95, 999]                      # 999 não está na lista agora, mas continua
    assert cc.ball_ids == [4, 7]                            # bola 7 não aparece, mas continua escolhida


def test_capture_tab_offline_keeps_balls(qapp):
    cfg = InstanceConfig(id="c", name="C", capture=CaptureConfig(ball_ids=[2, 4], prefer="cheap"))
    d = capture_dialog(cfg, snap={}, shop=[])
    assert d.species_list.count() == 0 and d.capture_ball_checks == {}
    d._save()
    assert d.result_cfg.capture.ball_ids == [2, 4] and d.result_cfg.capture.prefer == "cheap"
