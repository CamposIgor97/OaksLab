"""Fase 3: catálogo de espécies, simulador de combate, ranking de hunts, medição e os modos.

Os números de referência vêm da gravação de 02/12/2026 (danos e XP/ouro por abate reais).
Nada aqui acessa a rede: o catálogo é montado com textos no formato dos arquivos do jogo.
"""
import asyncio
import random

import pytest

from bot.engine import BotEngine
from bot.meter import HuntMeter, Sample
from bot.modes import ModeTask, hunt_done, hunt_switch_free, ranking_request
from bot.planner import Choice, Planner, can_use_pokemon, level_allowed
from core.actions import check_allowed
from core.config import AppConfig, InstanceConfig, ModeConfig
from core.state import GameState
from game import combat
from game.species import (
    SpeciesDB, build_species, cooldown_for_power, parse_move_sheets, speed_discount_pct,
)

NOW_MS = 1796215531843

# ---------------------------------------------------------------- catálogo de teste
SHEETS = """
import { cooldownDoPoder, COOLDOWN_MEGA_MS } from './cooldown-golpes.mjs';
export const GOLPES_INICIAIS = {};
export const GOLPES_A = {
  4: [
    ['Fire Spin',    'FIRE', 'SPECIAL',  30],
    ['Ember',        'FIRE', 'SPECIAL',  45],
    ['Incinerate',   'FIRE', 'SPECIAL',  55],
    ['Lava Plume',   'FIRE', 'SPECIAL',  80],
    ['Flamethrower', 'FIRE', 'SPECIAL',  90],
    ['Inferno',      'FIRE', 'SPECIAL', 100],
    ['Overheat',     'FIRE', 'SPECIAL', 120],
  ],
  1: [
    ['Magical Leaf',    'GRASS',  'SPECIAL',  30],
    ['Absorb',          'GRASS',  'SPECIAL',  40],
    ['Syrup Bomb',      'GRASS',  'SPECIAL',  55],
    ['Sludge',          'POISON', 'SPECIAL',  70],
    ['Energy Ball',     'GRASS',  'SPECIAL',  90],
    ['Malignant Chain', 'POISON', 'SPECIAL', 100],
    ['Solar Beam',      'GRASS',  'SPECIAL', 120],
  ],
  46: [
    ['Pin Missile', 'BUG',   'PHYSICAL',  25],
    ['Power Whip',  'GRASS', 'PHYSICAL', 120],
    ['Hive Crush',  'BUG',   'PHYSICAL', 600],
  ],
  90: [
    ['Brine Cut',     'WATER', 'PHYSICAL',  35],
    ['Aqua Jet',      'WATER', 'PHYSICAL',  45],
    ['Yawn',          'WATER', 'PHYSICAL',  55],
    ['Flip Turn',     'WATER', 'PHYSICAL',  60],
    ['Razor Shell',   'WATER', 'PHYSICAL',  75],
    ['Aqua Step',     'WATER', 'PHYSICAL',  80],
    ['Aqua Tail',     'WATER', 'PHYSICAL',  90],
    ['Wave Crash',    'WATER', 'PHYSICAL', 120],
    ['Cyclonic Tide', 'WATER', 'PHYSICAL', 600],
  ],
  95: [
    ['Old Move', 'NORMAL', 'PHYSICAL', 40],
  ],
};
export const GOLPES_B = {
  95: [
    ['Rock Throw',    'ROCK',   'PHYSICAL',  50],
    ["Land's Wrath",  'GROUND', 'PHYSICAL', 600],
  ],
};
const MEGA = 'MEGA';
export const GOLPES_MEGAS_X = {
  6: [
    ['Mega Blast', 'FIRE', 'SPECIAL', 300, MEGA],
  ],
};
const TABELAS = [
  GOLPES_INICIAIS,
  GOLPES_A,
  GOLPES_B,
];
const TABELAS_FECHADAS = new Set([
  GOLPES_B,
]);
"""

SPECIALS = """
export const GOLPE_600_POR_TIPO = {
  NORMAL: { name: 'Ultimate Force', power: 600, type: 'NORMAL', category: 'PHYSICAL', cooldownMs: COOLDOWN_600_MS },
  DRAGON: { name: 'Eternal Dragon', power: 600, type: 'DRAGON', category: 'SPECIAL', cooldownMs: COOLDOWN_600_MS },
  FLYING: { name: 'Massive Hurricane', power: 600, type: 'FLYING', category: 'PHYSICAL', cooldownMs: COOLDOWN_600_MS },
};
export const GOLPE_600_POR_TIPO_B = {
  NORMAL: { name: 'Giga Impact', power: 600, type: 'NORMAL', category: 'PHYSICAL', cooldownMs: COOLDOWN_600_MS },
};
export const GOLPE_600_RESERVA = {
};
"""

ADJUST = """
export const AJUSTE_TIPOS = {
  448: ['FIGHTING', 'STEEL'],
};
"""


def creature(pid, name, t1, t2, hp, atk, df, spa, spd, spe, evolves=0, attacks=None):
    return {"pokeId": pid, "name": name, "type1": t1, "type2": t2, "baseHp": hp, "baseAtk": atk,
            "baseDef": df, "baseSpAtk": spa, "baseSpDef": spd, "baseSpeed": spe, "evolvesToId": evolves,
            "attacks": attacks or [{"name": "Tackle", "power": 40, "type": "NORMAL", "category": "PHYSICAL",
                                    "cooldownMs": 15900, "learnLevel": 1}]}


RAW = [
    creature(1, "Bulbasaur", "GRASS", "POISON", 45, 49, 49, 65, 65, 45, evolves=2),
    creature(4, "Charmander", "FIRE", None, 39, 52, 43, 60, 50, 65, evolves=5),
    creature(46, "Paras", "BUG", "GRASS", 35, 70, 55, 45, 55, 25, evolves=47),
    creature(90, "Shellder", "WATER", None, 30, 65, 100, 45, 25, 40, evolves=91),
    creature(95, "Onix", "ROCK", "GROUND", 35, 45, 160, 30, 45, 70),
    creature(143, "Snorlax", "NORMAL", None, 160, 110, 65, 65, 110, 30),
    creature(149, "Dragonite", "DRAGON", "FLYING", 91, 134, 95, 100, 100, 80),
    creature(448, "Lucario", "FIGHTING", None, 70, 110, 70, 115, 70, 90),
    creature(13004, "Charmander", "FIRE", None, 39, 52, 43, 60, 50, 65, evolves=13005, attacks=[]),
]
OVERRIDES = [{"pokeId": 143, "baseHp": 170}]

TABLE = {
    "FIRE": {"GRASS": 2, "BUG": 2, "ICE": 2, "STEEL": 2, "WATER": 0.5, "ROCK": 0.5, "DRAGON": 0.5},
    "WATER": {"FIRE": 2, "GROUND": 2, "ROCK": 2, "GRASS": 0.5, "DRAGON": 0.5},
    "GRASS": {"WATER": 2, "GROUND": 2, "ROCK": 2, "FIRE": 0.5, "POISON": 0.5, "BUG": 0.5, "FLYING": 0.5,
              "DRAGON": 0.5, "STEEL": 0.5},
    "POISON": {"GRASS": 2, "FAIRY": 2, "POISON": 0.5, "GROUND": 0.5, "ROCK": 0.5, "GHOST": 0.5, "STEEL": 0},
    "BUG": {"GRASS": 2, "PSYCHIC": 2, "DARK": 2, "FIRE": 0.5, "POISON": 0.5, "FLYING": 0.5},
    "ROCK": {"FIRE": 2, "ICE": 2, "FLYING": 2, "BUG": 2, "GROUND": 0.5},
    "GROUND": {"FIRE": 2, "ELECTRIC": 2, "POISON": 2, "ROCK": 2, "STEEL": 2, "GRASS": 0.5, "BUG": 0.5,
               "FLYING": 0},
    "NORMAL": {"ROCK": 0.5, "STEEL": 0.5, "GHOST": 0},
}


def species_db() -> SpeciesDB:
    db = SpeciesDB(cache=None)
    db.species = build_species(RAW, OVERRIDES, SHEETS, SPECIALS, ADJUST)
    db._loaded = True
    return db


DB = species_db()

# nossos pokemon com os status reais da gravação
CHARMANDER = {"id": 1, "slot": 0, "speciesId": 4, "nome": "Charmander", "tipos": ["FIRE"], "level": 40,
              "starter": True, "maxHp": 732, "hp": 732, "ivs": {"speed": 27},
              "stats": {"hp": 61, "atk": 65, "def": 59, "spAtk": 70, "spDef": 64, "speed": 78}}
BULBASAUR = {"id": 2, "slot": 1, "speciesId": 1, "nome": "Bulbasaur", "tipos": ["GRASS", "POISON"], "level": 21,
             "maxHp": 132, "hp": 132, "ivs": {"speed": 16},
             "stats": {"hp": 11, "atk": 17, "def": 14, "spAtk": 19, "spDef": 19, "speed": 16}}
BIG_ONIX = {"id": 3, "slot": 2, "speciesId": 95, "nome": "Onix", "tipos": ["ROCK", "GROUND"], "level": 50,
            "maxHp": 3000, "hp": 3000, "ivs": {"speed": 16},
            "stats": {"hp": 250, "atk": 90, "def": 300, "spAtk": 60, "spDef": 90, "speed": 100}}

HUNTS = [
    {"slug": "paras", "nome": "Paras", "area": "kanto", "nivel": 1, "especies": [{"pokeId": 46, "nome": "Paras", "pontos": 15}]},
    {"slug": "shellder", "nome": "Shellder", "area": "kanto", "nivel": 10, "especies": [{"pokeId": 90, "nome": "Shellder", "pontos": 12}]},
    {"slug": "bulbasaur", "nome": "Bulbasaur", "area": "kanto", "nivel": 20, "especies": [{"pokeId": 1, "nome": "Bulbasaur", "pontos": 15}]},
    {"slug": "onix", "nome": "Onix", "area": "kanto", "nivel": 30, "especies": [{"pokeId": 95, "nome": "Onix", "pontos": 15}]},
    {"slug": "charmander", "nome": "Charmander", "area": "kanto", "nivel": 45, "especies": [{"pokeId": 4, "nome": "Charmander", "pontos": 15}]},
    {"slug": "dragonite", "nome": "Dragonite", "area": "kanto", "nivel": 60, "especies": [{"pokeId": 149, "nome": "Dragonite", "pontos": 15}]},
    {"slug": "lucario", "nome": "Lucario", "area": "outland", "nivel": 5, "especies": [{"pokeId": 448, "nome": "Lucario", "pontos": 15}]},
]


def welcome(**eu_over) -> dict:
    eu = {
        "cheio": True, "nick": "teste", "level": 40, "gold": 100_000, "huntSlug": "paras", "noCentro": False,
        "servidorAgora": NOW_MS, "activeId": 1, "ondaSeq": 3, "combateOndaSeq": 2, "centroLivreEm": 0,
        "pokemons": [dict(CHARMANDER), dict(BULBASAUR), dict(BIG_ONIX)],
        "items": {"200": 100}, "automation": {"autoPotion": True, "potionIds": [200], "hpLimiar": 0.3},
        "pokedex": {"46": {"k": 10, "c": 1}},
    }
    eu.update(eu_over)
    return {"t": "welcome", "hunts": HUNTS, "tabelaTipos": TABLE, "ampliacaoHunt": 1.5,
            "multHpSelvagem": 5, "multDanoSelvagem": 1.8, "estado": eu}


def game_state(**eu_over) -> GameState:
    st = GameState(clock=lambda: NOW_MS / 1000)
    st.apply(welcome(**eu_over))
    return st


def fighter(p: dict) -> combat.Fighter:
    return combat.our_fighter(p, DB.get(p["speciesId"]))


# ================================================================= catálogo de espécies
def test_move_sheets_parse_in_order_with_marks_and_quotes():
    tables, order, closed = parse_move_sheets(SHEETS)
    assert order == ["GOLPES_INICIAIS", "GOLPES_A", "GOLPES_B"]
    assert closed == {"GOLPES_B"}
    assert tables["GOLPES_B"][95][1][0] == "Land's Wrath"
    assert tables["GOLPES_MEGAS_X"][6][0][4] == "MEGA"
    assert [r[0] for r in tables["GOLPES_A"][4]][-1] == "Overheat"


def test_species_catalog_follows_the_game_pipeline():
    # a planilha posterior troca os golpes; tabela fechada não ganha golpe 600
    onix = DB.get(95)
    assert [m.name for m in onix.moves] == ["Rock Throw", "Land's Wrath"]
    assert onix.moves[1].cooldown_ms == 60_000
    # última evolução ganha o 600 de cada tipo; com um só 600, ganha o segundo (tabela B)
    assert {m.name for m in DB.get(149).moves} >= {"Eternal Dragon", "Massive Hurricane"}
    snorlax = {m.name for m in DB.get(143).moves}
    assert {"Ultimate Force", "Giga Impact"} <= snorlax
    # quem ainda evolui não ganha
    assert all(m.power < 600 for m in DB.get(4).moves)
    # correção de auditoria, ajuste de tipo e Orre herdando golpes
    assert DB.get(143).base["baseHp"] == 170
    assert DB.get(448).types == ("FIGHTING", "STEEL")
    assert [m.name for m in DB.get(13004).moves] == [m.name for m in DB.get(4).moves]


def test_cooldowns_match_the_game_curve():
    assert cooldown_for_power(30) == 13_500      # Magical Leaf / Fire Spin
    assert cooldown_for_power(120) == 31_200     # Overheat / Solar Beam
    assert cooldown_for_power(600) == 60_000
    assert cooldown_for_power(5) == 10_000       # poder mínimo 15
    assert speed_discount_pct(65, 32) == pytest.approx(3.25)
    assert speed_discount_pct(500, 32) == 7      # teto de 7%


# ================================================================= fórmulas
def test_type_effectiveness_with_hunt_amplification():
    assert combat.effectiveness("FIRE", ("BUG", "GRASS"), TABLE) == 4
    assert combat.amplified(4) == 5.5 and combat.amplified(2) == 2.5
    assert combat.amplified(0.5) == pytest.approx(1 / 3)
    assert combat.effectiveness("FIRE", ("FIRE",), TABLE) == 0.5     # diagonal própria do jogo
    assert combat.effectiveness("DRAGON", ("DRAGON",), TABLE) == 2
    assert combat.amplified(0) == 0


def test_xp_and_gold_per_kill_match_the_recording():
    # Shellder Nv 10: morte com xp 68, ouro 167 dos quais 23 de loot
    assert combat.xp_per_kill(10) == 68
    assert combat.gold_per_kill(10) == 144
    assert combat.xp_per_kill(1) == 8 and combat.gold_per_kill(1) == 36


def test_damage_matches_recorded_hits():
    charm = fighter(CHARMANDER)
    paras = combat.wild_fighter(DB.get(46), 1)
    overheat = next(m for m in charm.moves if m.name == "Overheat")
    # gravação: Overheat 22.984 · 24.200 · 22.162 · 21.538 (aleatório 0,85–1)
    assert combat.damage(charm, paras, overheat, TABLE) == pytest.approx(22_700, rel=0.05)
    # Investida sai com o tipo do atacante: 5.748 · 5.025 · 4.959 · 5.491 · 5.319 · 5.332 · 5.032
    assert combat.damage(charm, paras, combat.BASIC, TABLE) == pytest.approx(5_270, rel=0.05)
    # Shellder (×1,8) acertando o Bulbasaur com Cyclonic Tide: 52 · 41 · 41 · 53
    bulba = fighter(BULBASAUR)
    shellder = combat.wild_fighter(DB.get(90), 10)
    tide = next(m for m in shellder.moves if m.name == "Cyclonic Tide")
    assert combat.damage(shellder, bulba, tide, TABLE) == pytest.approx(47, rel=0.15)


def test_moves_are_used_most_effective_first():
    bulba = fighter(BULBASAUR)
    shellder = combat.wild_fighter(DB.get(90), 10)
    order = [m.name for m, _ in combat.move_order(bulba, shellder, TABLE, 1.5)]
    # gravação: Solar Beam, Energy Ball, Syrup Bomb, Absorb, Magical Leaf, Malignant Chain, Sludge
    assert order == ["Solar Beam", "Energy Ball", "Syrup Bomb", "Absorb", "Magical Leaf", "Malignant Chain", "Sludge"]


def test_wild_hp_and_wave_lineup():
    paras = combat.wild_fighter(DB.get(46), 1)
    assert paras.max_hp in (24, 60)                      # gravação: 24 ou 60
    shellder = combat.wild_fighter(DB.get(90), 10)
    assert 180 <= shellder.max_hp <= 540                 # gravação: 180–540
    a, b = combat.wild_fighter(DB.get(46), 5), combat.wild_fighter(DB.get(90), 5)
    lineup = combat.wave_lineup([(a, 10), (b, 5)], 15)
    assert lineup.count(a) == 10 and lineup.count(b) == 5
    assert combat.wave_size({"especies": [{"pontos": 15}, {"pontos": 9}]}) == 16


def test_simulation_matches_measured_kill_rate_and_survival():
    charm = fighter(CHARMANDER)
    lineup = combat.wave_lineup([(combat.wild_fighter(DB.get(46), 1), 15)], 15)
    r = combat.simulate(charm, lineup, TABLE)
    # gravação: 15 Paras por onda em ~46–51 s → ~1.100 abates/h, todos de um golpe
    assert 1000 < r.kills_h < 1250 and r.one_shot and r.dmg_per_kill == 0
    assert r.survives(3)
    # o Bulbasaur desmaiou de verdade na hunt Shellder Nv 10
    bulba = fighter(BULBASAUR)
    lineup = combat.wave_lineup([(combat.wild_fighter(DB.get(90), 10), 12)], 12)
    r = combat.simulate(bulba, lineup, TABLE)
    assert not r.survives(3, potions=True) and not r.survives(3, potions=False)
    assert "HP" in r.risk_text(3)


def test_seasonal_type_doubles_and_quarters():
    charm = fighter(CHARMANDER)
    paras = combat.wild_fighter(DB.get(46), 1)
    base = combat.damage(charm, paras, combat.BASIC, TABLE)
    assert combat.damage(charm, paras, combat.BASIC, TABLE, season="FIRE") == pytest.approx(base * 2)
    assert combat.damage(charm, paras, combat.BASIC, TABLE, season="BUG") == pytest.approx(base / 4)


# ================================================================= planejador
def test_usable_pokemon_and_level_rules():
    assert can_use_pokemon({"level": 45}, 40) and not can_use_pokemon({"level": 46}, 40)
    assert can_use_pokemon({"level": 999, "starter": True}, 40)
    m = ModeConfig()
    assert level_allowed(18, 18, 1.0, m) and not level_allowed(19, 18, 1.0, m)
    m2 = ModeConfig(level_margin=1, strong_type_bonus=5)
    assert level_allowed(19, 18, 1.0, m2) and not level_allowed(24, 18, 1.0, m2)
    assert level_allowed(24, 18, 2.5, m2)


def test_ranking_respects_unlock_level_and_area():
    st = game_state()
    ranked = Planner(DB).rank(st, ModeConfig(), None, "xp")
    slugs = {c.slug for c in ranked}
    assert "dragonite" not in slugs          # Nv 60 > treinador 40
    assert "charmander" not in slugs         # Nv 45 > treinador 40
    assert "lucario" not in slugs            # Outland fora das regiões padrão
    assert all(c.pokemon_id != 3 for c in ranked)   # Onix Nv 50 > treinador + 5
    best_bulba = next(c for c in ranked if c.slug == "bulbasaur")
    assert best_bulba.pokemon_id == 1 and best_bulba.viable  # fogo contra planta
    # margem de nível: Bulbasaur Nv 21 não vai na hunt Onix Nv 30, a não ser liberando +9
    only_bulba = Planner(DB).rank(st, ModeConfig(), None, "xp", pokemon_ids={2})
    assert "onix" not in {c.slug for c in only_bulba} and "bulbasaur" in {c.slug for c in only_bulba}
    looser = Planner(DB).rank(st, ModeConfig(level_margin=9), None, "xp", pokemon_ids={2})
    assert "onix" in {c.slug for c in looser}


def test_ranking_metrics_and_viability_order():
    st = game_state()
    for metric in ("xp", "gold"):
        ranked = Planner(DB).rank(st, ModeConfig(), None, metric)
        viable = [c for c in ranked if c.viable]
        assert viable and all(c.viable for c in ranked[: len(viable)])
        scores = [c.score for c in viable]
        assert scores == sorted(scores, reverse=True)
    gold = Planner(DB).rank(st, ModeConfig(), None, "gold")[0]
    assert gold.score == pytest.approx(gold.gold_h - gold.potion_h)


def test_measurement_blends_in_and_faints_disqualify():
    st = game_state()
    meter = HuntMeter(path=None)
    meter.samples["paras|1"] = Sample(seconds=600, kills=200, xp_trainer=50_000, xp_pokemon=40_000, gold=9_000, level=40)
    c = Planner(DB).best_pokemon_for(st, "paras", ModeConfig(), meter, "xp", pokemon_ids={1})
    assert c.trust == 1 and c.xp_h == pytest.approx(300_000) and c.kills_h == pytest.approx(1200)
    meter.samples["paras|1"].faints = 1
    c = Planner(DB).best_pokemon_for(st, "paras", ModeConfig(), meter, "xp", pokemon_ids={1})
    assert not c.viable and "desmaiou" in c.reason
    c = Planner(DB).best_pokemon_for(st, "paras", ModeConfig(max_faints_h=10), meter, "xp", pokemon_ids={1})
    assert c.viable


def test_ranking_request_by_mode():
    st = game_state()
    assert ranking_request(ModeConfig(mode="gold"), st)[0] == "gold"
    metric, ids, include = ranking_request(ModeConfig(mode="xp", xp_target="pokemon", level_pokemon_id=2), st)
    assert metric == "xp_pokemon" and ids == {2}
    _, ids, include = ranking_request(ModeConfig(mode="hunt", hunt_slug="onix", choose_pokemon=False), st)
    assert ids == {1} and include == {"paras", "onix"}


# ================================================================= medição
def test_meter_counts_time_events_and_survives_restart(tmp_path):
    t = [0.0]
    path = tmp_path / "m.json"
    meter = HuntMeter(path=path, clock=lambda: t[0], price_of=lambda i: 50)
    st = game_state()
    meter.observe(st)
    t[0] = 30
    meter.observe(st)
    meter.on_battle_events([
        {"k": "morte", "quem": "selvagem", "xpTreinador": 79, "xpPokemon": 70, "ouro": 167},
        {"k": "cura", "itemId": 200, "hp": 99},
        {"k": "morte", "quem": "jogador"},
    ])
    t[0] = 200   # buraco grande (desconectado): não conta
    meter.observe(st)
    s = meter.get("paras", 1)
    assert s.seconds == 30 and s.kills == 1 and s.xp_trainer == 79 and s.potion_gold == 50 and s.faints == 1
    meter.save(force=True)
    again = HuntMeter(path=path)
    assert again.get("paras", 1).kills == 1
    # no Centro não conta tempo; pokemon 5 níveis acima zera a medição
    st2 = game_state(noCentro=True)
    meter.observe(st2)
    t[0] = 230
    meter.observe(st2)
    assert meter.get("paras", 1).seconds == 30
    up = game_state(pokemons=[{**CHARMANDER, "level": 45}, dict(BULBASAUR)])
    meter.observe(up)
    assert meter.get("paras", 1).kills == 0


# ================================================================= modos
class FakeHost:
    def __init__(self, state: GameState, cfg: InstanceConfig, ranking: list[Choice]) -> None:
        self.state, self.cfg, self.ranking = state, cfg, ranking
        self.sent: list[dict] = []
        self.attempted: list[dict] = []   # tudo que o bot tentou, inclusive o que a lista barrou
        self.logs: list[str] = []

    def is_online(self) -> bool:
        return True

    async def send(self, msg: dict) -> bool:
        self.attempted.append(msg)
        check_allowed(msg)
        self.sent.append(msg)
        return True

    def shop(self):
        return []

    def ranking_age_s(self) -> float:
        return 1.0

    def _log(self, text: str) -> None:
        self.logs.append(text)


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def choice(slug: str, score: float, pokemon_id: int = 1, viable: bool = True, trust: float = 0.0) -> Choice:
    return Choice(slug=slug, name=slug.title(), level=10, area="kanto", types=("BUG",), species=[46],
                  pokemon_id=pokemon_id, pokemon_name="Charmander" if pokemon_id == 1 else "Bulbasaur",
                  pokemon_level=40, xp_h=score, net_gold_h=score, score=score, viable=viable,
                  reason="" if viable else "um golpe do selvagem tira 50% do HP", trust=trust)


def make(mode: ModeConfig, ranking: list[Choice], **eu_over):
    cfg = InstanceConfig(id="conta1", name="Conta 1", mode=mode)
    host = FakeHost(game_state(**eu_over), cfg, ranking)
    clock = Clock()
    task = ModeTask(rng=random.Random(7))
    return BotEngine(host, tasks=[task], clock=clock), host, clock, task


def arrive(host: FakeHost, **eu) -> None:
    host.state.apply({"t": "estado", "estado": eu})


def tick(engine) -> None:
    asyncio.run(engine.tick())


def test_xp_mode_moves_to_best_hunt_then_sets_best_pokemon():
    engine, host, clock, task = make(ModeConfig(mode="xp"), [choice("shellder", 900, pokemon_id=2), choice("paras", 100)],
                                     activeId=1)
    tick(engine)
    assert host.sent == [{"t": "hunt.select", "slug": "shellder"}]   # não espera 10 min na hunt que achou
    clock.t += 1
    arrive(host, huntSlug="shellder")
    tick(engine)
    assert len(host.sent) == 1                    # 3 s depois de chegar
    clock.t += 3
    tick(engine)
    assert host.sent[-1] == {"t": "team.active", "pokemonId": 2}
    arrive(host, activeId=2)
    clock.t += 3
    tick(engine)
    assert len(host.sent) == 2 and "Shellder" in task.status
    # olha o que o bot tentou enviar, não só o que passou: a lista barraria o desistir antes de chegar em `sent`
    assert all(m["t"] != "centro.desistir" for m in host.attempted)


def test_no_switch_during_combat_lock_or_in_center():
    ranking = [choice("shellder", 900), choice("paras", 100)]
    engine, host, clock, task = make(ModeConfig(mode="xp"), ranking, ondaSeq=3, combateOndaSeq=3,
                                     centroLivreEm=NOW_MS + 5000)
    tick(engine)
    assert host.sent == [] and "luta" in task.status
    arrive(host, combateOndaSeq=2)               # onda limpa: pode sair
    tick(engine)
    assert host.sent == [{"t": "hunt.select", "slug": "shellder"}]

    engine, host, clock, task = make(ModeConfig(mode="xp"), ranking, noCentro=True)
    tick(engine)
    assert host.sent == [] and "Centro" in task.status
    clock.t += 46
    tick(engine)
    assert host.sent == [{"t": "hunt.select", "slug": "shellder"}]


def test_hysteresis_min_stay_and_gain():
    mode = ModeConfig(mode="xp", min_stay_min=10, switch_gain_pct=10, explore=False)
    engine, host, clock, task = make(mode, [choice("shellder", 1000), choice("paras", 100)])
    tick(engine)
    arrive(host, huntSlug="shellder")
    clock.t += 5
    tick(engine)
    host.sent.clear()
    host.ranking = [choice("onix", 1050), choice("shellder", 1000)]     # só 5% melhor
    clock.t += 20 * 60
    tick(engine)
    assert host.sent == []
    host.ranking = [choice("onix", 2000), choice("shellder", 1000)]     # 100% melhor
    tick(engine)
    assert host.sent == [{"t": "hunt.select", "slug": "onix"}]
    clock.t += 15
    arrive(host, huntSlug="onix")
    host.sent.clear()
    host.ranking = [choice("shellder", 5000), choice("onix", 2000)]
    clock.t += 60                                                         # chegou há 1 min
    tick(engine)
    assert host.sent == [] and "min" in task.status
    # hunt atual ficou perigosa: sai na hora
    host.ranking = [choice("shellder", 5000), choice("onix", 2000, viable=False)]
    tick(engine)
    assert host.sent == [{"t": "hunt.select", "slug": "shellder"}]


def test_exploration_measures_second_best():
    mode = ModeConfig(mode="xp", min_stay_min=10, explore=True)
    engine, host, clock, task = make(mode, [choice("shellder", 1000, trust=1.0), choice("onix", 900)],
                                     huntSlug="shellder")
    for _ in range(3):
        tick(engine)
        clock.t += 30 * 60
    assert {"t": "hunt.select", "slug": "onix"} in host.sent


def test_hunt_mode_fixed_and_random_uncaught():
    engine, host, clock, task = make(ModeConfig(mode="hunt", hunt_slug="dragonite"), [choice("paras", 1)])
    tick(engine)
    assert host.sent == [] and "Nv 60" in task.status

    ranking = [choice("paras", 300), choice("shellder", 200), choice("bulbasaur", 100)]
    engine, host, clock, task = make(ModeConfig(mode="hunt", random_uncaught=True), ranking, huntSlug=None)
    tick(engine)
    first = host.sent[-1]["slug"]
    assert first in ("shellder", "bulbasaur")          # Paras já capturado na Pokédex
    species = {"shellder": "90", "bulbasaur": "1"}[first]
    arrive(host, huntSlug=first)
    clock.t += 15
    tick(engine)
    assert len(host.sent) == 1                         # fica até capturar
    arrive(host, pokedex={"46": {"c": 1}, species: {"c": 1}})
    clock.t += 15
    tick(engine)
    other = ({"shellder", "bulbasaur"} - {first}).pop()
    assert host.sent[-1] == {"t": "hunt.select", "slug": other}
    assert any("concluída" in line for line in host.logs)


def test_mode_pauses_in_events_and_when_off():
    engine, host, clock, task = make(ModeConfig(mode="xp"), [choice("shellder", 900)], safari={"dentro": True})
    tick(engine)
    assert host.sent == [] and "Safari" in task.status
    engine, host, clock, task = make(ModeConfig(mode="off"), [choice("shellder", 900)])
    tick(engine)
    assert host.sent == [] and not task.enabled(host.cfg)


def test_switch_lock_helpers():
    st = game_state(ondaSeq=3, combateOndaSeq=3, centroLivreEm=NOW_MS + 2500)
    free, wait = hunt_switch_free(st)
    assert not free and wait == pytest.approx(2.5)
    assert hunt_switch_free(game_state(ondaSeq=3, combateOndaSeq=2))[0]
    assert not hunt_switch_free(game_state(), troca_livre_ms=NOW_MS + 4000)[0]
    st = game_state()
    assert hunt_done(st, st.hunt("paras"), 1) and not hunt_done(st, st.hunt("paras"), 2)
    assert not hunt_done(st, st.hunt("shellder"), 1)


def test_old_config_without_mode_still_loads(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"instances": [{"id": "conta1", "name": "Conta 1"}]}', encoding="utf-8")
    cfg = AppConfig.load(p)
    assert cfg.instance("conta1").mode.mode == "off"
    assert cfg.instance("conta1").mode.areas == ["kanto", "orre"]
