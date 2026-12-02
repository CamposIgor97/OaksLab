import asyncio
import json

import pytest

from core.actions import ALLOWED_TYPES, BLOCKED_TYPES, ActionRejected, RateLimiter, check_allowed
from core.config import AppConfig
from core.recorder import TrafficRecorder, redact
from core.session_stats import SessionStats
from core.state import GameState, StateMerger


# ---------------- mesclagem de estado (porta do estado-delta.mjs do jogo) ----------------
def test_merger_full_then_deltas():
    m = StateMerger()
    full = m.merge({"cheio": True, "gold": 10, "level": 5,
                    "pokemons": [{"id": 1, "level": 5}, {"id": 2, "level": 3}],
                    "pokedex": {"4": 1}})
    assert full["gold"] == 10 and len(full["pokemons"]) == 2

    out = m.merge({"gold": 50, "pkMud": [{"id": 2, "level": 4}, {"id": 3, "level": 1}], "pkFora": [1],
                   "dexMud": {"7": 1}, "dexFora": ["4"]})
    assert out["gold"] == 50 and out["level"] == 5
    assert sorted((p["id"], p["level"]) for p in out["pokemons"]) == [(2, 4), (3, 1)]
    assert out["pokedex"] == {"7": 1}


def test_merger_lista_substitui_todos():
    m = StateMerger()
    m.merge({"cheio": True, "pokemons": [{"id": 1}, {"id": 2}]})
    out = m.merge({"pokemons": [{"id": 9}]})
    assert [p["id"] for p in out["pokemons"]] == [9]


def test_merger_primeiro_delta_sem_cheio_vira_base():
    m = StateMerger()
    out = m.merge({"gold": 1})
    assert out == {"gold": 1, "pokemons": []}
    assert StateMerger().merge(None) is None


def test_game_state_welcome_and_views():
    s = GameState()
    s.apply({"t": "welcome", "hunts": [{"slug": "pewter", "name": "Pewter", "level": 5}],
             "tabelaTipos": {"FIRE": {}},
             "estado": {"cheio": True, "nick": "ash", "level": 12, "gold": 900, "huntSlug": "pewter",
                        "activeId": 2, "pokemons": [{"id": 1, "slot": 1, "nome": "B"},
                                                    {"id": 2, "slot": 0, "nome": "A"},
                                                    {"id": 3, "slot": None, "nome": "Depot"}]}})
    assert s.welcomed and s.nick == "ash" and s.hunt_name("pewter") == "Pewter"
    assert s.active_pokemon["nome"] == "A"
    assert [p["nome"] for p in s.team] == ["A", "B"]
    assert "tabelaTipos" in s.catalogs
    assert s.apply({"t": "estado", "estado": {"gold": 1000}}) and s.gold == 1000
    assert not s.apply({"t": "pong"})


# ---------------- estatísticas ----------------
class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_stats_rates_per_hunt():
    clock = FakeClock()
    st = SessionStats(clock=clock)
    st.reset()
    st.set_location("pewter", in_center=False)
    clock.t = 1800  # meia hora caçando
    st.on_battle_events([
        {"k": "morte", "quem": "selvagem", "xpTreinador": 100, "xpPokemon": 150, "ouro": 40},
        {"k": "morte", "quem": "selvagem", "xp": 100, "ouro": 40},
        {"k": "morte", "quem": "meu"},
        {"k": "capturado", "pokemon": {"shiny": True}},
        {"k": "morte", "quem": "selvagem", "safari": True, "xp": 999},
    ])
    st.tick()
    r = st.total.rates()
    assert st.total.kills == 2 and st.total.faints == 1 and st.total.shinies == 1
    assert r["xp_trainer_h"] == pytest.approx(400)
    assert r["xp_pokemon_h"] == pytest.approx(500)
    assert r["gold_h"] == pytest.approx(160)
    assert st.by_hunt["pewter"].kills == 2


def test_stats_nao_conta_tempo_no_centro():
    clock = FakeClock()
    st = SessionStats(clock=clock)
    st.reset()
    st.set_location("pewter", in_center=True)
    clock.t = 600
    st.tick()
    assert st.total.seconds == 0


# ---------------- ações ----------------
def test_allowlist_blocks_money_and_chat():
    check_allowed({"t": "hunt.select", "slug": "x"})
    for t in ("loja.comprar", "chat.send", "orbs.sacar", "amigo.coins", "inventado.qualquer"):
        with pytest.raises(ActionRejected):
            check_allowed({"t": t})
    with pytest.raises(ActionRejected):
        check_allowed({"slug": "sem tipo"})
    assert not (ALLOWED_TYPES & BLOCKED_TYPES)


def test_allowlist_only_types_the_game_client_sends():
    from pathlib import Path

    ref = Path(__file__).resolve().parents[1] / "docs" / "ref" / "tipos-enviados.txt"
    known = {l.strip() for l in ref.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")}
    assert ALLOWED_TYPES <= known, ALLOWED_TYPES - known


def test_rate_limiter_burst_then_waits():
    clock = FakeClock()
    rl = RateLimiter(rate=1.0, burst=3, clock=clock)

    async def take(n):
        for _ in range(n):
            await rl.acquire()

    asyncio.run(take(3))
    assert rl.wait_time() == pytest.approx(1.0)
    clock.t += 1.0
    assert rl.wait_time() == 0
    rl.slow_down(5)
    assert rl.wait_time() == pytest.approx(5)


# ---------------- gravador ----------------
def test_redact_nested():
    out = redact({"t": "hello", "nick": "ash", "token": "abc", "x": [{"senha": 1, "ok": 2}]})
    assert out == {"t": "hello", "nick": "ash", "token": "***", "x": [{"senha": "***", "ok": 2}]}


def test_recorder_caps_incoming_and_keeps_outgoing(tmp_path):
    rec = TrafficRecorder(tmp_path, max_per_type=2)
    path = rec.open()
    for _ in range(5):
        rec.record("in", json.dumps({"t": "campo", "a": 1}))
    for _ in range(3):
        rec.record("out", json.dumps({"t": "hunt.select", "slug": "x", "token": "seg"}))
    rec.record("in", b"\x00\x01")
    rec.close()
    lines = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()]
    assert sum(1 for l in lines if l["t"] == "campo") == 2
    assert sum(1 for l in lines if l["t"] == "hunt.select") == 3
    assert all(l["data"].get("token") in (None, "***") for l in lines)
    summary = json.loads(path.with_suffix(".summary.json").read_text(encoding="utf-8"))
    assert summary["mensagens"]["in:campo"] == 5


# ---------------- configuração ----------------
def test_config_defaults_and_roundtrip(tmp_path):
    cfg = AppConfig()
    assert [i.id for i in cfg.instances] == ["conta1", "conta2", "conta3", "conta4"]
    assert [i.enabled for i in cfg.instances] == [True, False, False, False]
    f = tmp_path / "config.json"
    cfg.instance("conta2").enabled = True
    cfg.save(f)
    again = AppConfig.load(f)
    assert again.instance("conta2").enabled


def test_config_fills_missing_instances(tmp_path):
    f = tmp_path / "config.json"
    f.write_text('{"instances": [{"id": "conta1", "name": "Principal", "enabled": true}]}', encoding="utf-8")
    cfg = AppConfig.load(f)
    assert len(cfg.instances) == 4 and cfg.instance("conta1").name == "Principal"
