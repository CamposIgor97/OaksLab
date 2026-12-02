"""Catálogo de espécies (status base, tipos e golpes), montado como o cliente do jogo monta.

O jogo junta quatro listas públicas (/assets/creatures*.json), aplica correções e
troca os golpes pelos das planilhas (/shared/golpes-planilhas.mjs, aplicadas em
ordem, a última ganha). Depois injeta os golpes de poder 600 nas últimas evoluções
(/shared/golpes-especiais.mjs) e as espécies de Orre (13000+) herdam os golpes da
espécie nacional. Esta classe repete esses passos para o bot poder simular combates.
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass, field

from game.assets import AssetCache

log = logging.getLogger(__name__)

CREATURE_FILES = (
    "/assets/creatures.json",
    "/assets/creatures-novos.json",
    "/assets/creatures-outland-novos.json",
    "/assets/creatures-formas.json",
)
OVERRIDES_FILE = "/assets/creatures-audit-overrides.json"
SHEETS_FILE = "/shared/golpes-planilhas.mjs"
SPECIALS_FILE = "/shared/golpes-especiais.mjs"
ADJUST_FILE = "/shared/ajustes-especie-espelho.mjs"

STAT_KEYS = ("baseHp", "baseAtk", "baseDef", "baseSpAtk", "baseSpDef", "baseSpeed")
ORRE_MIN, ORRE_MAX = 13000, 14000

# /shared/cooldown-golpes.mjs
POWER_MIN = 15
POWER_KNEE = 100
COOLDOWN_600_MS = 60_000
COOLDOWN_MEGA_MS = 30_000
SPEED_CAP_PCT = 7
SPEED_KNEE = 120

ELEMENT_TYPES = (
    "GRASS", "WATER", "FIRE", "FLYING", "BUG", "POISON", "ELECTRIC", "GROUND", "FIGHTING",
    "PSYCHIC", "ROCK", "GHOST", "ICE", "DARK", "STEEL", "DRAGON", "FAIRY", "NORMAL",
)
# Reserva caso /shared/ajustes-especie-espelho.mjs não carregue
_DEFAULT_TYPE_FIXES = {448: ("FIGHTING", "STEEL"), 13448: ("FIGHTING", "STEEL")}


def normalized_power(power) -> float:
    try:
        p = float(power)
    except (TypeError, ValueError):
        return POWER_MIN
    return p if p > POWER_MIN else POWER_MIN


def cooldown_for_power(power) -> int:
    """cooldownDoPoder: 10–30 s até poder 100, 30–60 s até 600 (ms, múltiplo de 100)."""
    p = normalized_power(power)
    if p <= POWER_KNEE:
        sec = 10 + (p - POWER_MIN) * 20 / (POWER_KNEE - POWER_MIN)
    else:
        sec = 30 + (p - POWER_KNEE) * 30 / (600 - POWER_KNEE)
    return int(round(sec * 10)) * 100


def speed_discount_pct(base_speed, iv_speed) -> float:
    """descontoDoSpeedPct: até 7% de cooldown a menos, proporcional ao IV de speed."""
    s = max(0.0, float(base_speed or 0))
    pct = s / 20 if s <= SPEED_KNEE else 6 + (s - SPEED_KNEE) / 40
    iv = min(32, max(1, round(float(iv_speed or 1))))
    return min(SPEED_CAP_PCT, pct) * (iv / 32)


@dataclass(frozen=True)
class Move:
    name: str
    type: str
    category: str  # PHYSICAL | SPECIAL
    power: float
    cooldown_ms: int
    learn_level: int = 1


@dataclass
class Species:
    id: int
    name: str
    types: tuple[str, ...]
    base: dict[str, float]
    moves: list[Move] = field(default_factory=list)
    evolves_to: int = 0

    def moves_at(self, level: int) -> list[Move]:
        return [m for m in self.moves if m.learn_level <= level]


# ---------------------------------------------------------------- planilhas
_TABLE_RE = re.compile(r"export const (GOLPES_\w+)\s*=\s*\{(.*?)\};", re.S)
_ID_RE = re.compile(r"(?m)^\s*(\d+)\s*:\s*\[")
_ROW_RE = re.compile(
    r"\[\s*(?P<q>['\"])(?P<name>(?:\\.|(?!(?P=q)).)*?)(?P=q)\s*,\s*'(?P<type>\w+)'\s*,"
    r"\s*'(?P<cat>\w+)'\s*,\s*(?P<power>\d+(?:\.\d+)?)\s*(?:,\s*(?P<mark>\w+))?\s*,?\s*\]"
)
_LIST_RE = r"const {name}\s*=\s*(?:new Set\()?\[(.*?)\]"


def parse_move_sheets(text: str) -> tuple[dict[str, dict[int, list[tuple]]], list[str], set[str]]:
    """Lê golpes-planilhas.mjs: {tabela: {pokeId: [linhas]}}, ordem de TABELAS e as fechadas."""
    tables: dict[str, dict[int, list[tuple]]] = {}
    for m in _TABLE_RE.finditer(text):
        name, body = m.group(1), m.group(2)
        rows_by_id: dict[int, list[tuple]] = {}
        ids = list(_ID_RE.finditer(body))
        for i, idm in enumerate(ids):
            end = ids[i + 1].start() if i + 1 < len(ids) else len(body)
            chunk = body[idm.end():end]
            rows = [
                (r.group("name").replace("\\'", "'").replace('\\"', '"'), r.group("type"),
                 r.group("cat"), float(r.group("power")), r.group("mark"))
                for r in _ROW_RE.finditer(chunk)
            ]
            rows_by_id[int(idm.group(1))] = rows
        tables[name] = rows_by_id

    def names_in(const: str) -> list[str]:
        m = re.search(_LIST_RE.format(name=const), text, re.S)
        return re.findall(r"GOLPES_\w+", m.group(1)) if m else []

    order = [n for n in names_in("TABELAS") if n in tables]
    closed = set(names_in("TABELAS_FECHADAS"))
    return tables, order, closed


def move_from_row(row: tuple) -> tuple[Move, bool]:
    """golpeDaLinha: devolve o golpe e se a categoria é fixa."""
    name, mtype, cat, power, mark = row
    if mark == "MEGA":
        return Move(name, mtype, cat, power, COOLDOWN_MEGA_MS), True
    return Move(name, mtype, cat, power, cooldown_for_power(power)), power >= 600


# ---------------------------------------------------------------- golpes 600
_SPECIAL_TABLE_RE = r"export const {name}\s*=\s*\{{(.*?)\n\}};"
_SPECIAL_ROW_RE = re.compile(r"(\w+)\s*:\s*\{\s*name:\s*(['\"])(.*?)\2\s*,\s*power:\s*(\d+)\s*,\s*type:\s*'(\w+)'")


def parse_special_moves(text: str) -> dict[str, dict[str, str]]:
    """{tabela: {TIPO: nome}} para GOLPE_600_POR_TIPO, _B e _RESERVA."""
    out: dict[str, dict[str, str]] = {}
    for name in ("GOLPE_600_POR_TIPO", "GOLPE_600_POR_TIPO_B", "GOLPE_600_RESERVA"):
        m = re.search(_SPECIAL_TABLE_RE.format(name=name), text, re.S)
        if m:
            out[name] = {r.group(1): r.group(3) for r in _SPECIAL_ROW_RE.finditer(m.group(1))}
    return out


def parse_type_fixes(text: str) -> dict[int, tuple[str, ...]]:
    m = re.search(r"export const AJUSTE_TIPOS\s*=\s*\{(.*?)\};", text, re.S)
    if not m:
        return {}
    out = {}
    for r in re.finditer(r"(\d+)\s*:\s*\[\s*'(\w+)'(?:\s*,\s*'(\w+)')?", m.group(1)):
        out[int(r.group(1))] = tuple(t for t in (r.group(2), r.group(3)) if t)
    return out


# ---------------------------------------------------------------- catálogo
class SpeciesDB:
    """Espécies do jogo. `ensure_loaded()` baixa/lê do cache uma vez (thread-safe)."""

    def __init__(self, cache: AssetCache | None = None) -> None:
        self.cache = cache or AssetCache()
        self._lock = threading.Lock()
        self._loaded = False
        self.species: dict[int, Species] = {}

    @property
    def loaded(self) -> bool:
        return self._loaded

    def get(self, pid) -> Species | None:
        try:
            return self.species.get(int(pid))
        except (TypeError, ValueError):
            return None

    def ensure_loaded(self) -> bool:
        with self._lock:
            if self._loaded:
                return True
        raw: list[dict] = []
        for path in CREATURE_FILES:
            data = self.cache.json(path)
            if isinstance(data, dict):
                raw.extend(c for c in data.get("creatures") or [] if isinstance(c, dict) and "pokeId" in c)
        if not raw:
            return False
        overrides = (self.cache.json(OVERRIDES_FILE) or {}).get("overrides") or []
        sheets = self.cache.text(SHEETS_FILE) or ""
        specials = self.cache.text(SPECIALS_FILE) or ""
        adjust = self.cache.text(ADJUST_FILE) or ""
        species = build_species(raw, overrides, sheets, specials, adjust)
        with self._lock:
            self.species = species
            self._loaded = True
        log.info("catálogo de espécies: %d espécies", len(species))
        return True


def build_species(raw: list[dict], overrides: list[dict], sheets_text: str,
                  specials_text: str = "", adjust_text: str = "") -> dict[int, Species]:
    """Os mesmos passos de carregarCatalogoEspecies() do cliente, só no que afeta combate."""
    lista = [dict(c) for c in raw]
    by_id: dict[int, list[dict]] = {}
    for c in lista:
        c["pokeId"] = int(c["pokeId"])
        c["attacks"] = [dict(a) for a in c.get("attacks") or []]
        by_id.setdefault(c["pokeId"], []).append(c)

    # 1. correções de auditoria (status base e golpes), na primeira ocorrência
    for o in overrides:
        alvo = (by_id.get(int(o.get("pokeId", -1))) or [None])[0]
        if not alvo:
            continue
        for k in STAT_KEYS:
            if isinstance(o.get(k), (int, float)):
                alvo[k] = o[k]
        if isinstance(o.get("attacks"), list):
            alvo["attacks"] = [dict(a) for a in o["attacks"]]

    # 2. ajustes de tipo
    fixes = parse_type_fixes(adjust_text) or _DEFAULT_TYPE_FIXES
    for pid, types in fixes.items():
        for c in by_id.get(pid, []):
            c["type1"] = types[0]
            c["type2"] = types[1] if len(types) > 1 else None

    # 3. planilhas de golpes (em ordem; a última ganha)
    tables, order, closed = parse_move_sheets(sheets_text) if sheets_text else ({}, [], set())

    def set_moves(c: dict, rows: list[tuple]) -> None:
        moves = []
        for row in rows:
            mv, fixed = move_from_row(row)
            moves.append({"name": mv.name, "type": mv.type, "category": mv.category, "power": mv.power,
                          "cooldownMs": mv.cooldown_ms, "learnLevel": 1, "categoriaFixa": fixed,
                          "cdFixo": row[4] == "MEGA"})
        c["attacks"] = moves

    for tname in order:
        fechada = tname in closed
        for pid, rows in tables[tname].items():
            for c in by_id.get(pid, []):
                set_moves(c, rows)
                c["golpesFechados"] = fechada

    # 4. Outland: planilha própria (a mais nova primeiro)
    outland = sorted((n for n in tables if n.startswith("GOLPES_OUTLAND_")), reverse=True)
    outland_closed = set(re.findall(r"Object\.hasOwn\((GOLPES_OUTLAND_\w+)", sheets_text))
    for pid, cs in by_id.items():
        for tname in outland:
            if pid in tables[tname]:
                for c in cs:
                    set_moves(c, tables[tname][pid])
                break
        if any(pid in tables.get(n, {}) for n in outland_closed):
            for c in cs:
                c["golpesFechados"] = True

    # 5. golpes de poder 600 nas últimas evoluções
    special = parse_special_moves(specials_text) if specials_text else {}
    for c in lista:
        _inject_special_moves(c, special)

    # 6. mapa final (a última ocorrência ganha, como estado.especies.set)
    final: dict[int, dict] = {}
    for c in lista:
        final[c["pokeId"]] = c

    # 7. Orre herda os golpes da espécie nacional
    for pid, c in final.items():
        if ORRE_MIN <= pid < ORRE_MAX:
            base = final.get(pid - ORRE_MIN)
            if base and base.get("attacks"):
                c["attacks"] = [dict(a) for a in base["attacks"]]

    return {pid: _to_species(c) for pid, c in final.items()}


def _inject_special_moves(c: dict, special: dict[str, dict[str, str]]) -> None:
    """injetarGolpesEspeciais (/shared/golpes-especiais.mjs)."""
    for a in c["attacks"]:
        if not a.get("cdFixo") and (a.get("power") or 0) >= 600:
            a["cooldownMs"] = COOLDOWN_600_MS
    if c.get("evolvesToId") or c.get("megaDeDex") is not None or c.get("golpesFechados"):
        return
    if not special:
        return
    attacks = [a for a in c["attacks"] if a.get("type") in ELEMENT_TYPES and (a.get("power") or 0) > 10]
    sig = "PHYSICAL" if (c.get("baseAtk") or 0) >= (c.get("baseSpAtk") or 0) else "SPECIAL"
    for a in attacks:
        if (a.get("power") or 0) < 600:
            continue
        if not a.get("categoriaFixa"):
            a["category"] = sig
        a["cooldownMs"] = COOLDOWN_600_MS
    types = []
    for t in (c.get("type1"), c.get("type2")):
        if t and t in ELEMENT_TYPES and t not in types:
            types.append(t)

    def has600(t: str) -> bool:
        return any((a.get("power") or 0) >= 600 and a.get("type") == t for a in attacks)

    def make(name: str, t: str) -> dict:
        return {"name": name, "type": t, "category": sig, "power": 600, "cooldownMs": COOLDOWN_600_MS, "learnLevel": 1}

    first = special.get("GOLPE_600_POR_TIPO", {})
    for t in types:
        if t in first and not has600(t):
            attacks.append(make(first[t], t))
    g600 = [a for a in attacks if (a.get("power") or 0) >= 600 and a.get("type") in ELEMENT_TYPES]
    if len(g600) == 1:
        t = g600[0]["type"]
        names = {a.get("name") for a in attacks}
        for table in ("GOLPE_600_POR_TIPO_B", "GOLPE_600_RESERVA"):
            name = special.get(table, {}).get(t)
            if name and name not in names:
                attacks.append(make(name, t))
                break
    c["attacks"] = attacks


def _to_species(c: dict) -> Species:
    types = tuple(t for t in (c.get("type1"), c.get("type2")) if t)
    moves = []
    for a in c.get("attacks") or []:
        if not a.get("type") or not a.get("category"):
            continue
        power = normalized_power(a.get("power"))
        cd = a.get("cooldownMs")
        moves.append(Move(
            name=str(a.get("name") or "?"), type=str(a["type"]).upper(), category=str(a["category"]).upper(),
            power=power, cooldown_ms=int(cd) if isinstance(cd, (int, float)) and cd > 0 else cooldown_for_power(power),
            learn_level=int(a.get("learnLevel") or 1),
        ))
    return Species(
        id=c["pokeId"], name=str(c.get("name") or c["pokeId"]), types=types or ("NORMAL",),
        base={k: float(c.get(k) or 0) for k in STAT_KEYS}, moves=moves,
        evolves_to=int(c.get("evolvesToId") or 0),
    )


SPECIES_DB = SpeciesDB()
