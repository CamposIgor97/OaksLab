"""Avaliador de confronto: quanto o nosso pokemon bate, quanto apanha e quantos abates por hora.

Fórmulas do jogo (conferidas com a gravação de 02/12/2026):
- dano = (((2·Nv/5 + 2) · poder · Atq/Def) / 50 + 2) · STAB 1,5 · efetividade · aleatório 0,85–1
- efetividade: tabela do jogo (`tabelaTipos`, diagonal própria), dois tipos multiplicam, e na
  hunt ela é ampliada (`ampliacaoHunt` 1,5): ×2 vira ×2,5, ×4 vira ×5,5, ×0,5 vira ×0,333
- o selvagem bate ×1,8 (`multDanoSelvagem`) e tem HP = máx(24, stat·12) × 5 (`multHpSelvagem`)
- "Investida" (golpe básico) tem poder 30, físico, sempre com STAB, a cada ~2 s
- os golpes saem do mais eficaz para o menos eficaz (e do mais forte ao mais fraco), um por
  segundo, cada um com o seu tempo de recarga (que o Speed reduz em até 7%)
- o selvagem nasce com todos os golpes prontos e bate a cada ~1,3 s
- XP e ouro por abate dependem só do nível da hunt (/shared/sell-value.mjs)

O combate é um contra um: o nosso ativo enfrenta um selvagem por vez, a onda tem até 16.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from game.species import Move, Species, speed_discount_pct

# ---- constantes do jogo (welcome manda as três primeiras; estas são as reservas) ----
AMPLIFICATION = 1.5
WILD_HP_MULT = 5.0
WILD_DMG_MULT = 1.8
DIAGONAL = {
    "FIRE": 0.5, "WATER": 0.5, "ELECTRIC": 0.5, "GRASS": 0.5, "ICE": 0.5, "POISON": 0.5,
    "PSYCHIC": 0.5, "DARK": 0.5, "STEEL": 0.5, "GHOST": 2.0, "DRAGON": 2.0,
}
POTENCY_BONUS = {1: 0.0, 2: 0.05, 3: 0.10, 4: 0.25, 5: 1.0}
MAX_WAVE = 16

BASIC = Move("Investida", "NORMAL", "PHYSICAL", 30, 2000)
RAND_AVG = 0.925

# ---- ritmo medido na gravação ----
OUR_GAP_S = 1.0        # entre dois golpes nossos
BASIC_GAP_S = 2.0      # Investida quando nenhum golpe está pronto
WILD_FIRST_S = 0.5     # o selvagem começa a bater logo
WILD_GAP_S = 1.3
WAVE_START_S = 8.7     # da última morte da onda até o primeiro golpe na próxima (2,7 + 6,0)
WALK_GAP_S = 2.8       # entre um abate e o primeiro golpe no próximo
FIGHT_CAP_S = 90.0     # luta mais longa que isso não compensa

# ---- selvagem típico (média das capturas) ----
WILD_IV = 16.5
WILD_QUALITY = 1.15

SEASON_MULT = 2  # Dia Sazonal: o tipo do dia bate ×2 e apanha ÷4 (/shared/dia-sazonal.mjs)

# Ouro por HP curado das poções do NPC (Small 50/60 … Ultimate 1500/3000); média conservadora
GOLD_PER_HP = 0.8


# ---------------------------------------------------------------- XP e ouro
def xp_per_kill(level: int) -> int:
    """xpDoNivel (/shared/sell-value.mjs)."""
    n = max(1, int(level))
    if n <= 150:
        return math.floor(6 * n * n / 10) + 8
    return round(13500 * (n / 150) ** 1.25)


_GOLD_EXP = math.log(6000 / 36) / math.log(5000)
_GOLD_CAP_LEVEL = 25000
_GOLD_CAP = round(36 * _GOLD_CAP_LEVEL ** _GOLD_EXP)


def gold_per_kill(level: int) -> int:
    """ouroPorKillDoNivel (/shared/recompensa-hunt.mjs), sem o bônus de loot."""
    n = max(1, int(level))
    return min(_GOLD_CAP, max(1, round(36 * n ** _GOLD_EXP)))


# ---------------------------------------------------------------- tipos
def effectiveness(atk_type: str, def_types: tuple[str, ...] | list[str], table: dict | None) -> float:
    """efetividade() de /shared/tipo-efetividade.mjs."""
    a = str(atk_type).upper()
    row = (table or {}).get(a) or {}
    v = 1.0
    seen = []
    for d in def_types[:2]:
        d = str(d).upper()
        if d in seen:
            continue
        seen.append(d)
        v *= DIAGONAL.get(a, 1.0) if d == a else float(row.get(d, 1.0))
    return v


def amplified(m: float, amp: float = AMPLIFICATION) -> float:
    """Na hunt a vantagem e a desvantagem de tipo ficam maiores."""
    if m > 1:
        return 1 + (m - 1) * amp
    if m < 1:
        return m / amp
    return 1.0


# ---------------------------------------------------------------- lutadores
@dataclass
class Fighter:
    name: str
    level: int
    types: tuple[str, ...]
    stats: dict[str, float]          # atk, def, spAtk, spDef, speed
    max_hp: float
    moves: list[Move] = field(default_factory=list)  # já com o desconto do Speed
    dmg_mult: float = 1.0


def our_fighter(p: dict, sp: Species | None) -> Fighter:
    """Nosso pokemon com os status reais que o jogo manda (stats e maxHp)."""
    st = p.get("stats") or {}
    level = int(p.get("level") or 1)
    stats = {k: float(st.get(k) or 1) for k in ("atk", "def", "spAtk", "spDef", "speed")}
    max_hp = float(p.get("maxHp") or max(24, float(st.get("hp") or 1) * 12))
    types = tuple(p.get("tipos") or (sp.types if sp else ("NORMAL",)))
    moves: list[Move] = []
    if sp:
        disc = speed_discount_pct(sp.base.get("baseSpeed"), (p.get("ivs") or {}).get("speed"))
        moves = [_with_cooldown(m, round(m.cooldown_ms * (1 - disc / 100))) for m in sp.moves_at(level)]
    return Fighter(p.get("nome") or (sp.name if sp else "?"), level, types, stats, max_hp, moves)


def estimate_stat(base: float, level: int, iv: float = WILD_IV, quality: float = WILD_QUALITY,
                  potency: int = 1, hp_or_speed: bool = False) -> float:
    """Calibrado com os status reais da equipe: (base + IV·50/32) · Nv/90 · qualidade^e · potência."""
    e = 0.95 if hp_or_speed else 0.8
    pot = 1 + POTENCY_BONUS.get(int(potency), 0.0)
    return (base + iv * 50 / 32) * level / 90 * quality ** e * pot


def wild_fighter(sp: Species, level: int, hp_mult: float = WILD_HP_MULT, dmg_mult: float = WILD_DMG_MULT) -> Fighter:
    b = sp.base
    stats = {
        "atk": max(1, round(estimate_stat(b["baseAtk"], level))),
        "def": max(1, round(estimate_stat(b["baseDef"], level))),
        "spAtk": max(1, round(estimate_stat(b["baseSpAtk"], level))),
        "spDef": max(1, round(estimate_stat(b["baseSpDef"], level))),
        "speed": max(1, round(estimate_stat(b["baseSpeed"], level, hp_or_speed=True))),
    }
    hp_stat = round(estimate_stat(b["baseHp"], level, hp_or_speed=True))
    max_hp = max(24.0, hp_stat * 12 * hp_mult)
    disc = speed_discount_pct(b.get("baseSpeed"), WILD_IV)
    moves = [_with_cooldown(m, round(m.cooldown_ms * (1 - disc / 100))) for m in sp.moves_at(level)]
    return Fighter(sp.name, level, sp.types, stats, max_hp, moves, dmg_mult)


def _with_cooldown(m: Move, cd: int) -> Move:
    return Move(m.name, m.type, m.category, m.power, cd, m.learn_level)


# ---------------------------------------------------------------- dano
def move_effectiveness(att: Fighter, dfn: Fighter, move: Move, table: dict | None, amp: float) -> float:
    if move is BASIC:
        # a Investida sai com o tipo do atacante (×2,5 do Bulbasaur no Shellder)
        return max(amplified(effectiveness(t, dfn.types, table), amp) for t in att.types)
    return amplified(effectiveness(move.type, dfn.types, table), amp)


def season_mult(season: str | None, att: Fighter, dfn: Fighter) -> float:
    """multDanoSazonal: quem é do tipo do dia bate ×2 e apanha ÷4."""
    if not season:
        return 1.0
    hits = SEASON_MULT if season in att.types else 1
    takes = SEASON_MULT * SEASON_MULT if season in dfn.types else 1
    return hits / takes


def damage(att: Fighter, dfn: Fighter, move: Move, table: dict | None, amp: float = AMPLIFICATION,
           season: str | None = None) -> float:
    """Dano médio de um golpe."""
    physical = move.category == "PHYSICAL"
    a = att.stats["atk" if physical else "spAtk"]
    d = max(1.0, dfn.stats["def" if physical else "spDef"])
    base = ((2 * att.level / 5 + 2) * move.power * a / d) / 50 + 2
    stab = 1.5 if (move is BASIC or move.type in att.types) else 1.0
    ef = move_effectiveness(att, dfn, move, table, amp)
    return base * stab * ef * RAND_AVG * att.dmg_mult * season_mult(season, att, dfn)


def move_order(att: Fighter, dfn: Fighter, table: dict | None, amp: float,
               season: str | None = None) -> list[tuple[Move, float]]:
    """Golpes na ordem em que o jogo usa (mais eficaz, depois mais forte), com o dano de cada."""
    ranked = sorted(att.moves, key=lambda m: (-move_effectiveness(att, dfn, m, table, amp), -m.power))
    return [(m, damage(att, dfn, m, table, amp, season)) for m in ranked]


def best_effectiveness(att: Fighter, dfn: Fighter, table: dict | None, amp: float = AMPLIFICATION) -> float:
    """A melhor efetividade (ampliada) que o atacante tem contra o defensor, Investida incluída."""
    return max([move_effectiveness(att, dfn, m, table, amp) for m in att.moves]
               + [move_effectiveness(att, dfn, BASIC, table, amp)])


# ---------------------------------------------------------------- simulação
@dataclass
class SimResult:
    kills_h: float = 0.0
    sec_per_kill: float = 0.0
    dmg_per_kill: float = 0.0       # HP perdido por abate (média)
    worst_fight_dmg: float = 0.0    # pior luta da simulação
    worst_fight_frac: float = 0.0   # pior luta / HP máximo
    worst_hit_frac: float = 0.0     # golpe mais forte que o selvagem acertou / HP máximo
    avg_fight_s: float = 0.0
    one_shot: bool = False
    gave_up: bool = False           # alguma luta passou de FIGHT_CAP_S

    def survives(self, margin: float, potions: bool = True) -> bool:
        """Regra do spec: tempo para morrer > tempo para matar × margem.

        Sem poção: a pior luta inteira tira no máximo 1/margem do HP.
        Com a poção automática do jogo (cura no meio da luta quando o HP cai do limiar):
        nenhum golpe sozinho tira mais que 1/margem do HP e a pior luta não passa do HP cheio.
        """
        if self.gave_up:
            return False
        m = max(1.0, margin)
        if self.worst_hit_frac * m > 1.0:
            return False
        if potions:
            return self.worst_fight_frac <= 1.0
        return self.worst_fight_frac * m <= 1.0

    def risk_text(self, margin: float, potions: bool = True) -> str:
        if self.gave_up:
            return f"luta longa demais (mais de {FIGHT_CAP_S:.0f} s por abate)"
        m = max(1.0, margin)
        if self.worst_hit_frac * m > 1.0:
            return f"um golpe do selvagem tira {self.worst_hit_frac:.0%} do HP"
        if potions and self.worst_fight_frac > 1.0:
            return f"uma luta tira {self.worst_fight_frac:.0%} do HP"
        if not potions and self.worst_fight_frac * m > 1.0:
            return f"uma luta tira {self.worst_fight_frac:.0%} do HP (sem poção automática)"
        return ""


def wave_lineup(species_points: list[tuple[Fighter, float]], size: int) -> list[Fighter]:
    """Distribui os corpos da onda pelas espécies, proporcional aos pontos (maior resto)."""
    total = sum(p for _, p in species_points) or 1
    quotas = [(f, size * p / total) for f, p in species_points]
    counts = [int(q) for _, q in quotas]
    rest = size - sum(counts)
    order = sorted(range(len(quotas)), key=lambda i: quotas[i][1] - counts[i], reverse=True)
    for i in order[:rest]:
        counts[i] += 1
    lineup: list[Fighter] = []
    # intercala as espécies para a recarga dos golpes valer para todas
    while any(counts):
        for i, (f, _) in enumerate(quotas):
            if counts[i]:
                lineup.append(f)
                counts[i] -= 1
    return lineup


def simulate(our: Fighter, lineup: list[Fighter], table: dict | None, amp: float = AMPLIFICATION,
             waves: int = 2, season: str | None = None) -> SimResult:
    """Simula `waves` ondas seguidas (a recarga dos nossos golpes passa de uma luta para outra)."""
    if not lineup:
        return SimResult()
    t = 0.0
    ready: dict[str, float] = {}
    kills = 0
    fight_time = 0.0
    dmg_total = 0.0
    worst = 0.0
    worst_hit = 0.0
    one_shot = True
    gave_up = False
    orders = {}
    wild_orders = {}
    basic_dmg = {}
    wild_basic = {}
    for w in range(waves):
        t += WAVE_START_S
        for i, wild in enumerate(lineup):
            if i:
                t += WALK_GAP_S
            key = id(wild)
            if key not in orders:
                orders[key] = move_order(our, wild, table, amp, season)
                basic_dmg[key] = damage(our, wild, BASIC, table, amp, season)
                wild_orders[key] = [d for _, d in move_order(wild, our, table, amp, season)]
                wild_basic[key] = damage(wild, our, BASIC, table, amp, season)
            hp = wild.max_hp
            start = t
            hit_at = t
            hits = 0
            w_next = t + WILD_FIRST_S
            w_idx = 0
            taken = 0.0
            last = t
            while True:
                # o selvagem bate até o nosso próximo golpe
                while w_next < hit_at:
                    if w_idx < len(wild_orders[key]):
                        hit = wild_orders[key][w_idx]
                        w_idx += 1
                        w_next += WILD_GAP_S
                    else:
                        hit = wild_basic[key]
                        w_next += BASIC_GAP_S
                    taken += hit
                    worst_hit = max(worst_hit, hit)
                move = next(((m, d) for m, d in orders[key] if ready.get(m.name, 0.0) <= hit_at), None)
                if move:
                    m, d = move
                    ready[m.name] = hit_at + m.cooldown_ms / 1000
                else:
                    d = basic_dmg[key]
                hp -= d
                hits += 1
                last = hit_at
                if hp <= 0:
                    break
                if hit_at - start > FIGHT_CAP_S:
                    gave_up = True
                    break
                soonest = min((ready.get(m.name, 0.0) for m, _ in orders[key]), default=math.inf)
                hit_at = max(last + OUR_GAP_S, min(soonest, last + BASIC_GAP_S))
            if hits > 1:
                one_shot = False
            t = last
            kills += 1
            fight_time += last - start
            dmg_total += taken
            worst = max(worst, taken)
            if gave_up:
                break
        if gave_up:
            break
    sec_per_kill = t / kills if kills else math.inf
    return SimResult(
        kills_h=3600.0 / sec_per_kill if kills and sec_per_kill > 0 else 0.0,
        sec_per_kill=sec_per_kill,
        dmg_per_kill=dmg_total / kills if kills else 0.0,
        worst_fight_dmg=worst,
        worst_fight_frac=worst / our.max_hp if our.max_hp else math.inf,
        worst_hit_frac=worst_hit / our.max_hp if our.max_hp else math.inf,
        avg_fight_s=fight_time / kills if kills else 0.0,
        one_shot=one_shot,
        gave_up=gave_up,
    )


def wave_size(hunt: dict) -> int:
    """porOnda do Hunt Analyser: soma dos pontos das espécies, no máximo 16."""
    pts = sum(int(e.get("pontos") or 0) for e in hunt.get("especies") or [])
    return max(1, min(MAX_WAVE, pts or int(hunt.get("totalSpawns") or 1)))
