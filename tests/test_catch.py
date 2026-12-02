"""Captura: leitura do campo, escolha de alvos e bolas, ritmo dos arremessos e a aba de configuração."""
import asyncio
import os

import pytest

from bot.catch import ACK_TIMEOUT_S, MAX_UNANSWERED, THROW_GAP_S, CatchTask, is_target, pick_ball
from bot.engine import BotEngine
from core.actions import ActionRejected, check_allowed
from core.config import AppConfig, CatchConfig, InstanceConfig
from core.field import Field
from tests import test_fixes as fx
from tests import test_phase2 as p2

SL = 7  # marca da cena atual (campo `sl`)


def mob(slot, name="Paras", dead=True, left_ms=30_000, **extra) -> dict:
    m = {"s": slot, "n": name, "nv": 5, "x": dead}
    if dead:
        m["xr"] = left_ms
    m.update(extra)
    return m


class FakeTime:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


# ================================================================= campo
def test_field_lists_only_bodies_that_still_take_a_ball():
    t = FakeTime()
    f = Field(clock=t)
    f.init({"t": "campo.init", "slug": "paras", "sl": SL, "mobs": [
        mob(0, left_ms=20_000), mob(1, dead=False), mob(2, left_ms=5_000), mob(3, ch=True),
    ]})
    assert [c.slot for c in f.corpses()] == [2, 0]          # o que some primeiro vem antes
    t.t += 6
    assert [c.slot for c in f.corpses()] == [0]             # o slot 2 sumiu
    assert f.corpses()[0].left_s == pytest.approx(14)


def test_field_updates_merge_and_ignore_other_scenes():
    f = Field(clock=FakeTime())
    f.init({"t": "campo.init", "slug": "paras", "sl": SL, "mobs": [mob(0, dead=False)]})
    f.apply({"t": "campo", "sl": SL + 1, "mobs": [{"s": 0, "x": True, "xr": 30_000}]})
    assert f.corpses() == []                                # mudança de outra cena
    f.apply({"t": "campo", "sl": SL, "mobs": [{"s": 0, "x": True, "xr": 30_000}]})
    assert [(c.slot, c.name) for c in f.corpses()] == [(0, "Paras")]  # nome guardado do init
    f.apply({"t": "campo", "sl": SL, "fora": [0]})
    assert f.corpses() == []
    f.apply({"t": "campo", "sl": SL, "mobs": [{"s": True, "x": True, "xr": 1}, "lixo"]})
    assert f.mobs == {}                                     # slot inválido não entra


# ================================================================= alvos e bolas
def state_with_dex(dex: dict | None = None):
    return p2.game_state(pokedex=dex or {})


@pytest.mark.parametrize("targets, species, until, dex, name, expected", [
    ("all", [], False, {}, "Qualquer", True),
    ("uncaught", [], False, {}, "Paras", True),
    ("uncaught", [], False, {"46": {"c": 2}}, "Paras", False),
    ("uncaught", [], False, {}, "Desconhecido", False),     # sem id não dá para olhar a Pokédex
    ("species", [95], False, {}, "Paras", False),
    ("species", [46], False, {"46": {"c": 1}}, "paras", True),
    ("species", [46], True, {"46": {"c": 1}}, "Paras", False),
    ("species", [46], True, {}, "Paras", True),
])
def test_is_target(targets, species, until, dex, name, expected):
    cc = CatchConfig(targets=targets, species_ids=species, species_until_caught=until)
    assert is_target(name, cc, state_with_dex(dex)) is expected


def test_pick_ball_follows_the_order_and_counts_balls_in_the_air():
    assert pick_ball([4, 1], {1: 35, 4: 484}) == 4
    assert pick_ball([2, 1], {1: 35, 4: 484}) == 1          # sem Great Ball, passa para a próxima
    assert pick_ball([1], {1: 1}, in_flight={1: 1}) is None  # a única já está no ar
    assert pick_ball([], {1: 5}) is None


# ================================================================= tarefa
class CatchHost(p2.FakeHost):
    def __init__(self, state, cfg, field):
        super().__init__(state, cfg)
        self.field = field


def catch_engine(dex=None, **cc_over):
    cc = CatchConfig(**{"enabled": True, **cc_over})
    cfg = InstanceConfig(id="conta1", name="Conta 1", catch=cc)
    clock = p2.Clock()
    field = Field(clock=clock)
    field.init({"t": "campo.init", "slug": "paras", "sl": SL, "mobs": []})
    host = CatchHost(state_with_dex(dex), cfg, field)
    slept: list[float] = []

    async def fake_sleep(s):
        slept.append(s)
        clock.t += s

    task = CatchTask(sleep=fake_sleep)
    return BotEngine(host, tasks=[task], clock=clock), host, clock, task, slept


def drop(host, *mobs):
    host.field.apply({"t": "campo", "sl": SL, "mobs": list(mobs)})


def throws(host) -> list[dict]:
    return [m for m in host.sent if m["t"] == "ball.throw"]


def tick(engine):
    asyncio.run(engine.tick())


def test_catch_is_off_by_default():
    assert AppConfig().instances[0].catch.enabled is False
    engine, host, clock, task, _ = catch_engine(enabled=False)
    drop(host, mob(0))
    tick(engine)
    assert throws(host) == [] and task.status == "desligado"


def test_throws_once_per_body_with_the_game_gap():
    engine, host, clock, task, slept = catch_engine(ball_ids=[1])
    drop(host, mob(0, left_ms=20_000), mob(1, left_ms=10_000), mob(2, left_ms=25_000))
    tick(engine)
    assert throws(host) == [{"t": "ball.throw", "ballId": 1, "slot": 1},
                            {"t": "ball.throw", "ballId": 1, "slot": 0}]  # 2 por tique, o que some antes primeiro
    assert slept == [THROW_GAP_S]
    engine.on_battle_events([{"k": "bola", "slot": 1, "sucesso": False, "ballId": 1},
                             {"k": "bola", "slot": 0, "sucesso": True, "ballId": 1}])
    clock.t += 3
    tick(engine)
    assert [m["slot"] for m in throws(host)] == [1, 0, 2]
    clock.t += 3
    tick(engine)
    assert len(throws(host)) == 3                           # nunca duas bolas no mesmo corpo


def test_waits_the_gap_between_ticks_too():
    engine, host, clock, task, slept = catch_engine()
    drop(host, mob(0))
    tick(engine)
    drop(host, mob(1))
    clock.t += 0.5                                          # tique adiantado: ainda dentro do intervalo
    tick(engine)
    assert len(throws(host)) == 1
    clock.t += 1
    tick(engine)
    assert len(throws(host)) == 2


def test_skips_bodies_about_to_vanish_and_wrong_targets():
    engine, host, clock, task, _ = catch_engine(dex={"46": {"c": 1}})   # já tem Paras
    drop(host, mob(0, "Paras"), mob(1, "Onix", left_ms=1_000), mob(2, "Onix"))
    tick(engine)
    assert [m["slot"] for m in throws(host)] == [2]


def test_ball_in_the_air_is_not_counted_twice():
    engine, host, clock, task, _ = catch_engine(ball_ids=[1, 4], targets="all")
    host.state.apply({"t": "estado", "estado": {"balls": {"1": 1, "4": 10}}})
    drop(host, mob(0), mob(1))
    tick(engine)
    assert [m["ballId"] for m in throws(host)] == [1, 4]    # a única Poke Ball já foi; usa a próxima


def test_no_balls_left_stops_throwing():
    engine, host, clock, task, _ = catch_engine(ball_ids=[2])           # não tem Great Ball
    drop(host, mob(0))
    tick(engine)
    assert throws(host) == [] and "sem bolas" in task.status


@pytest.mark.parametrize("eu, expected", [
    ({"noCentro": True}, "fora de hunt"),
    ({"huntSlug": None}, "fora de hunt"),
    ({"mistico": {"id": 1}}, "pausado"),
    ({"boss": {"arena": True}}, "pausado"),
    ({"casa": {"dentro": True}}, "pausado"),
])
def test_pauses_outside_a_hunt(eu, expected):
    engine, host, clock, task, _ = catch_engine()
    host.state.apply({"t": "estado", "estado": eu})
    drop(host, mob(0))
    tick(engine)
    assert throws(host) == [] and task.status.startswith(expected)


def test_safari_still_throws():
    engine, host, clock, task, _ = catch_engine(targets="all")
    host.state.apply({"t": "estado", "estado": {"safari": {"dentro": True}, "huntSlug": None}})
    drop(host, mob(0))
    tick(engine)
    assert len(throws(host)) == 1


def test_center_scene_never_throws():
    engine, host, clock, task, _ = catch_engine()
    host.field.init({"t": "campo.init", "centro": True, "sl": SL, "mobs": [mob(0)]})
    tick(engine)
    assert throws(host) == []


def test_unanswered_throws_back_off():
    engine, host, clock, task, _ = catch_engine(targets="all")
    for slot in range(MAX_UNANSWERED):
        drop(host, mob(10 + slot))
    sent = 0
    while sent < MAX_UNANSWERED:
        tick(engine)
        sent = len(throws(host))
        clock.t += 3
    clock.t += ACK_TIMEOUT_S
    tick(engine)
    assert task.failures == 1 and task.retry_at > clock.t
    drop(host, mob(30))
    tick(engine)
    assert len(throws(host)) == MAX_UNANSWERED              # parado até o prazo


def test_game_refusal_backs_off():
    engine, host, clock, task, _ = catch_engine()
    drop(host, mob(0))
    tick(engine)
    engine.on_server_error("ball.semBola", "sem bola")
    assert task.failures == 1 and task._awaiting == {}
    drop(host, mob(1))
    clock.t += 3
    tick(engine)
    assert len(throws(host)) == 1


def test_capture_event_is_counted():
    engine, host, clock, task, _ = catch_engine()
    engine.on_battle_events([{"k": "capturado", "pokemon": {"nome": "Paras"}}])
    assert task.catches == 1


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
def test_instance_tracks_the_field_and_lists_species(make_instance):
    inst = make_instance()
    inst._handle(p2.welcome(pokedex={"46": {"c": 1}}))
    inst._handle({"t": "campo.init", "slug": "paras", "sl": SL, "mobs": [mob(0)]})
    inst._handle({"t": "campo", "sl": SL, "mobs": [mob(1)]})
    assert [c.slot for c in inst.field.corpses()] == [0, 1]
    snap = inst.snapshot()
    assert snap["corpses"] == 2
    assert {"id": 46, "nome": "Paras", "caught": True} in snap["species"]
    assert {"id": 95, "nome": "Onix", "caught": False} in snap["species"]


make_instance = fx.make_instance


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


def catch_dialog(cfg: InstanceConfig, snap: dict | None = None):
    from ui.views.instance_settings import InstanceSettingsDialog
    snap = snap if snap is not None else {
        "species": [{"id": 46, "nome": "Paras", "caught": True}, {"id": 95, "nome": "Onix", "caught": False}],
        "inventory": {"ball:1": 35, "ball:4": 484, "ball:5": 2},
    }
    return InstanceSettingsDialog(cfg, p2.SHOP, snap, NoIcons())


def test_ball_order_helpers():
    from ui.views.instance_settings import guess_ball_order, order_balls
    prices = {1: 5, 2: 20, 4: 130}
    assert order_balls([4, 1, 5], prices, "cheap") == [1, 4, 5]
    assert order_balls([4, 1, 5], prices, "best") == [5, 4, 1]
    assert guess_ball_order([5, 4, 1], prices) == "best"
    assert guess_ball_order([1], prices) == "cheap"


def test_catch_tab_saves_choices(qapp, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or QMessageBox.Yes)
    d = catch_dialog(InstanceConfig(id="c", name="C"))
    assert set(d.catch_ball_checks) == {1, 2, 3, 4, 5}      # Market + Beast Ball que a conta tem
    d.catch_on.setChecked(True)
    d.catch_radios["species"].setChecked(True)
    for i in range(d.species_list.count()):
        item = d.species_list.item(i)
        if item.data(Qt.UserRole) == 95:
            item.setCheckState(Qt.Checked)
    d.species_until.setChecked(True)
    d.catch_ball_checks[4].setChecked(True)
    d.catch_ball_checks[5].setChecked(True)
    d.catch_order.setCurrentIndex(1)                        # melhor primeiro
    d._save()
    assert asked, "ligar a captura pede confirmação do risco"
    cc = d.result_cfg.catch
    assert cc.enabled and cc.targets == "species" and cc.species_ids == [95] and cc.species_until_caught
    assert cc.ball_ids == [5, 4, 1]


def test_catch_tab_refuses_to_enable_without_confirmation(qapp, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)
    d = catch_dialog(InstanceConfig(id="c", name="C"))
    d.catch_on.setChecked(True)
    d._save()
    assert d.result_cfg is None


def test_catch_tab_needs_a_ball_and_keeps_unlisted_species(qapp, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    cfg = InstanceConfig(id="c", name="C", catch=CatchConfig(enabled=True, targets="species",
                                                             species_ids=[95, 999], ball_ids=[1]))
    d = catch_dialog(cfg)
    d.catch_ball_checks[1].setChecked(False)
    d._save()
    assert d.result_cfg is None and "bola" in warned[-1]
    d.catch_ball_checks[1].setChecked(True)
    d._save()
    assert d.result_cfg.catch.species_ids == [95, 999]       # 999 não está na lista agora, mas continua


def test_catch_tab_without_snapshot_still_opens(qapp):
    d = catch_dialog(InstanceConfig(id="c", name="C"), snap={})
    assert d.species_list.count() == 0 and set(d.catch_ball_checks) == {1, 2, 3, 4}
