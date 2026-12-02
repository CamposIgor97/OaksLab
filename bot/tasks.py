"""Tarefas da fase 2 (estoque, automações do jogo e bônus diários) e a base de todas as tarefas.

Os modos de objetivo (fase 3) ficam em bot/modes.py.

Cada tarefa roda a cada tique do motor (bot/engine.py) e faz no máximo uma ação por tique.
Depois de agir, espera a confirmação no estado do jogo antes de agir de novo; se o jogo
recusar ou não confirmar, espera cada vez mais antes de tentar outra vez.
As decisões ficam em funções puras (plan_purchases, automation_patch, choose_prey_species...)
para serem testadas sem o jogo.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from bot.api import GameApi
from core.config import CaptureConfig, GameAutomationConfig, InstanceConfig, StockConfig
from core.state import GameState
from game import calendar
from game.catalog import EGGS, MAX_PER_ORDER, ShopEntry

CONFIRM_TIMEOUT_S = 20.0
MAX_BACKOFF_S = 30 * 60.0


@dataclass
class Ctx:
    state: GameState
    cfg: InstanceConfig
    api: GameApi
    shop: list[ShopEntry]
    now: float          # relógio monotônico (s)
    server_ms: float    # hora do servidor (ms)
    log: Callable[[str], None]
    ranking: list = field(default_factory=list)   # bot.planner.Choice, a melhor primeiro
    ranking_age_s: float = 0.0


def capture_ball(config: CaptureConfig, inventory: dict[int, int]) -> int | None:
    """Escolhe a primeira bola configurada que já existe na mochila."""
    return next((ball_id for ball_id in config.ball_ids if inventory.get(ball_id, 0) > 0), None)


def fmt(n: float | int | None) -> str:
    return f"{int(n or 0):,}".replace(",", ".")


class Task:
    key = ""
    label = ""

    def __init__(self) -> None:
        self.status = "aguardando o jogo"
        self.retry_at = 0.0
        self.failures = 0
        self.pending_until = 0.0

    def enabled(self, cfg: InstanceConfig) -> bool:
        return True

    def disabled_text(self, cfg: InstanceConfig) -> str:
        return "desligado"

    async def run(self, ctx: Ctx) -> None:
        raise NotImplementedError

    # ---- respostas do jogo ----
    def on_events(self, events: list[dict], ctx_log: Callable[[str], None]) -> None:
        pass

    def on_message(self, msg: dict, ctx_log: Callable[[str], None]) -> None:
        pass

    def on_error(self, chave: str, texto: str, now: float) -> None:
        self.pending_until = 0.0
        self.fail(now, f"o jogo recusou: {texto or chave}")

    # ---- utilidades ----
    def fail(self, now: float, status: str) -> None:
        self.failures += 1
        self.retry_at = now + min(MAX_BACKOFF_S, 60.0 * 2 ** (self.failures - 1))
        self.status = status

    def ok(self) -> None:
        self.failures = 0
        self.pending_until = 0.0

    def waiting_confirmation(self, now: float) -> bool:
        return self.pending_until > now


class CaptureTask(Task):
    key = "capture"
    label = "Captura automática"

    def __init__(self) -> None:
        super().__init__()
        self.corpses: dict[int, float] = {}
        self.pending: dict[int, float] = {}
        self.missing_slot = False
        self._warned_missing_slot = False

    def enabled(self, cfg: InstanceConfig) -> bool:
        return cfg.capture.enabled

    def disabled_text(self, cfg: InstanceConfig) -> str:
        return "desligada"

    def on_events(self, events: list[dict], ctx_log) -> None:
        now = time.monotonic()
        for event in events or []:
            kind = event.get("k")
            slot = event.get("slot")
            if kind == "morte" and event.get("quem") == "selvagem" and slot is None:
                self.missing_slot = True
                if not self._warned_missing_slot:
                    ctx_log("Captura: abate recebido sem slot; confira o protocolo do evento de batalha")
                    self._warned_missing_slot = True
                continue
            try:
                slot = int(slot)
            except (TypeError, ValueError):
                continue
            if kind == "morte" and event.get("quem") == "selvagem":
                self.corpses[slot] = now + 30.0
                self.missing_slot = False
            elif kind in {"bola", "fugiu", "capturado"}:
                self.pending.pop(slot, None)
                self.corpses.pop(slot, None)

    async def run(self, ctx: Ctx) -> None:
        for slot, expires in list(self.corpses.items()):
            if expires <= ctx.now:
                self.corpses.pop(slot, None)
                self.pending.pop(slot, None)
        for slot, expires in list(self.pending.items()):
            if expires <= ctx.now:
                self.pending.pop(slot, None)
        available_slots = [slot for slot in self.corpses if slot not in self.pending]
        if not available_slots:
            self.status = ("aguardando resultado da bola" if self.pending else
                           "evento de abate sem slot" if self.missing_slot else "aguardando corpos")
            return
        ball_id = capture_ball(ctx.cfg.capture, ctx.state.balls)
        if ball_id is None:
            self.status = "sem bolas configuradas no inventário"
            return
        slot = available_slots[0]
        if await ctx.api.throw_ball(ball_id, slot):
            self.pending[slot] = ctx.now + 20.0
            self.corpses.pop(slot, None)
            self.status = f"arremessando bola {ball_id} no corpo {slot}"
            ctx.log(f"Captura: arremessando bola {ball_id} no corpo {slot}")


# =====================================================================================
# Estoque
# =====================================================================================
@dataclass
class Order:
    entry: ShopEntry
    qty: int
    cost: int


def plan_purchases(shop: list[ShopEntry], stock: StockConfig, balls: dict[int, int], items: dict[int, int],
                   gold: int, spent_last_hour: int = 0, filling: set[str] | None = None,
                   skip: set[str] | None = None) -> tuple[list[Order], list[str]]:
    """Compras que as regras pedem agora, cabendo no ouro (menos a reserva) e no teto por hora.

    Uma regra dispara quando a quantidade fica abaixo de `below` e compra até chegar em
    `target` (pode levar mais de um pedido, cada um com no máximo 9.999). `filling` guarda
    as regras que já dispararam e ainda não chegaram no alvo.
    Devolve (pedidos, avisos).
    """
    filling = filling if filling is not None else set()
    skip = skip or set()
    budget = max(0, int(gold or 0) - stock.gold_reserve)
    if stock.max_spend_per_hour:
        budget = min(budget, max(0, stock.max_spend_per_hour - spent_last_hour))
    orders: list[Order] = []
    notes: list[str] = []
    for entry in shop:
        rule = stock.rule(entry.kind, entry.id)
        if rule is None or not rule.enabled or entry.key in skip:
            filling.discard(entry.key)
            continue
        have = (balls if entry.kind == "ball" else items).get(entry.id, 0)
        target = max(rule.target, rule.below)
        if have < rule.below:
            filling.add(entry.key)
        if entry.key not in filling:
            continue
        if have >= target:
            filling.discard(entry.key)
            continue
        qty = min(target - have, MAX_PER_ORDER, budget // entry.price if entry.price > 0 else 0)
        if qty <= 0:
            notes.append(f"sem ouro para {entry.name}")
            continue
        cost = qty * entry.price
        orders.append(Order(entry, qty, cost))
        budget -= cost
    return orders, notes


class StockTask(Task):
    key = "stock"
    label = "Estoque"
    MAX_FAILS_PER_ITEM = 3

    def __init__(self) -> None:
        super().__init__()
        self.filling: set[str] = set()
        self.spend_log: list[tuple[float, int]] = []
        self._pending: dict[str, tuple[int, float]] = {}   # key -> (quantidade antes, prazo)
        self._item_fails: dict[str, int] = {}
        self._skip_until: dict[str, float] = {}

    def enabled(self, cfg: InstanceConfig) -> bool:
        return cfg.stock.enabled and any(r.enabled for r in cfg.stock.rules)

    def disabled_text(self, cfg: InstanceConfig) -> str:
        return "nenhuma regra ativa" if cfg.stock.enabled else "desligado"

    def spent_last_hour(self, now: float) -> int:
        self.spend_log = [(t, c) for t, c in self.spend_log if now - t < 3600]
        return sum(c for _, c in self.spend_log)

    async def run(self, ctx: Ctx) -> None:
        balls, items = ctx.state.balls, ctx.state.items
        # confirmações pendentes: a quantidade mudou?
        for key, (before, deadline) in list(self._pending.items()):
            kind, item_id = key.split(":")
            have = (balls if kind == "ball" else items).get(int(item_id), 0)
            if have != before:
                del self._pending[key]
                self._item_fails.pop(key, None)
                self.ok()
            elif ctx.now >= deadline:
                del self._pending[key]
                fails = self._item_fails[key] = self._item_fails.get(key, 0) + 1
                if fails >= self.MAX_FAILS_PER_ITEM:
                    self._skip_until[key] = ctx.now + MAX_BACKOFF_S
                    ctx.log(f"estoque: a compra de {key} não confirmou {fails} vezes; pausando este item por 30 min")
        if self._pending:
            return
        skip = {k for k, t in self._skip_until.items() if t > ctx.now}
        orders, notes = plan_purchases(
            ctx.shop, ctx.cfg.stock, balls, items, ctx.state.gold or 0,
            self.spent_last_hour(ctx.now), self.filling, skip,
        )
        if not orders:
            hour_cap = ctx.cfg.stock.max_spend_per_hour
            if hour_cap and self.spent_last_hour(ctx.now) >= hour_cap:
                self.status = f"teto de {fmt(hour_cap)} ouro/h atingido"
            elif notes:
                self.status = notes[0] + (f" (reserva {fmt(ctx.cfg.stock.gold_reserve)})" if ctx.cfg.stock.gold_reserve else "")
            else:
                self.status = "em dia"
            return
        o = orders[0]
        have = (balls if o.entry.kind == "ball" else items).get(o.entry.id, 0)
        if await ctx.api.buy(o.entry.kind, o.entry.id, o.qty):
            self._pending[o.entry.key] = (have, ctx.now + CONFIRM_TIMEOUT_S)
            self.spend_log.append((ctx.now, o.cost))
            self.status = f"comprando {fmt(o.qty)} {o.entry.name} ({fmt(o.cost)} ouro)"
            ctx.log(f"estoque: {o.entry.name} {fmt(have)} → comprando {fmt(o.qty)} por {fmt(o.cost)} ouro")

    def on_error(self, chave: str, texto: str, now: float) -> None:
        self._pending.clear()
        super().on_error(chave, texto, now)


# =====================================================================================
# Automações do próprio jogo (auto.set)
# =====================================================================================
def _merge_ids(wanted: list[int], current: list | None, known: set[int]) -> list[int]:
    """Lista nova para o jogo: mantém a ordem atual, tira os conhecidos desmarcados,
    acrescenta os marcados que faltam e preserva ids que o bot não conhece."""
    cur = [int(x) for x in (current or []) if isinstance(x, (int, float, str)) and str(x).lstrip("-").isdigit()]
    want = set(int(x) for x in wanted)
    out = [x for x in cur if x in want or x not in known]
    out += [x for x in wanted if x not in out]
    return out


def automation_patch(desired: GameAutomationConfig, current: dict | None,
                     known_potions: set[int], known_revives: set[int]) -> dict:
    cur = current or {}
    patch: dict = {}
    if bool(cur.get("autoPotion")) != desired.auto_potion:
        patch["autoPotion"] = desired.auto_potion
    potions = _merge_ids(desired.potion_ids, cur.get("potionIds"), known_potions)
    if set(potions) != set(cur.get("potionIds") or []):
        patch["potionIds"] = potions
    hp = cur.get("hpLimiar")
    if not isinstance(hp, (int, float)) or abs(hp - desired.hp_threshold) > 0.005:
        patch["hpLimiar"] = round(desired.hp_threshold, 2)
    if bool(cur.get("autoRevive")) != desired.auto_revive:
        patch["autoRevive"] = desired.auto_revive
    revives = _merge_ids(desired.revive_ids, cur.get("reviveIds"), known_revives)
    if set(revives) != set(cur.get("reviveIds") or []):
        patch["reviveIds"] = revives
    if bool(cur.get("autoVoltarHunt")) != desired.auto_return_hunt:
        patch["autoVoltarHunt"] = desired.auto_return_hunt
    return patch


class AutomationTask(Task):
    key = "automation"
    label = "Automações do jogo"

    def enabled(self, cfg: InstanceConfig) -> bool:
        return cfg.automation.manage

    def disabled_text(self, cfg: InstanceConfig) -> str:
        return "o bot não mexe (fica como está no jogo)"

    async def run(self, ctx: Ctx) -> None:
        current = ctx.state.automation
        if not current:
            return
        known_p = {e.id for e in ctx.shop if e.category == "heal"}
        known_r = {e.id for e in ctx.shop if e.category == "revive"}
        patch = automation_patch(ctx.cfg.automation, current, known_p, known_r)
        if not patch:
            self.ok()
            self.status = "em dia"
            return
        if self.waiting_confirmation(ctx.now):
            return
        if self.pending_until:  # já enviou e o jogo não mudou
            self.pending_until = 0.0
            self.fail(ctx.now, "o jogo não aplicou a mudança; tentando de novo mais tarde")
            ctx.log(f"automações: o jogo não aplicou {sorted(patch)}")
            return
        if await ctx.api.set_automation(current, patch):
            self.pending_until = ctx.now + CONFIRM_TIMEOUT_S
            self.status = "ajustando " + ", ".join(sorted(patch))
            ctx.log(f"automações: ajustando {patch}")


# =====================================================================================
# Passe de Batalha
# =====================================================================================
class PasseTask(Task):
    key = "passe"
    label = "Passe de Batalha"

    def enabled(self, cfg: InstanceConfig) -> bool:
        return cfg.bonuses.passe

    async def run(self, ctx: Ctx) -> None:
        if (ctx.state.level or 0) < calendar.PASSE_NIVEL_MIN:
            self.status = f"libera no Nv {calendar.PASSE_NIVEL_MIN}"
            self.retry_at = ctx.now + 600
            return
        st = calendar.passe_status(ctx.state.eu.get("passe"), ctx.server_ms)
        if st["claimed_today"] and not st["vip_pending"]:
            self.ok()
            self.status = f"resgatado hoje (dia {st['degrau']}/{calendar.PASSE_DIAS})"
            return
        if self.waiting_confirmation(ctx.now):
            return
        if self.pending_until:
            self.pending_until = 0.0
            self.fail(ctx.now, "o resgate não confirmou; tentando de novo mais tarde")
            return
        if await ctx.api.claim_passe():
            self.pending_until = ctx.now + CONFIRM_TIMEOUT_S
            self.status = f"resgatando o dia {st['degrau']}"
            ctx.log(f"Passe: resgatando o dia {st['degrau']}")

    def on_message(self, msg: dict, ctx_log) -> None:
        if msg.get("t") == "passe" and isinstance(msg.get("resgate"), dict):
            r = msg["resgate"]
            ctx_log(f"Passe: dia {r.get('degrau', '?')} resgatado")


# =====================================================================================
# Prey
# =====================================================================================
PREY_VALUES = {"dano": (10, 20, 30, 40, 50), "defesa": (10, 20, 30, 40, 50),
               "captura": (2, 4, 6, 8, 10), "spawn": (1, 2, 3, 4, 5)}
PREY_LABELS = {"dano": "dano", "defesa": "defesa", "captura": "captura", "spawn": "spawn extra"}


def prey_card(automation: dict | None, day_key: str, index: int = 0) -> dict | None:
    """A cartela de hoje (None se o dia virou ou ainda não rolou)."""
    prey = (automation or {}).get("prey") or {}
    if prey.get("dia") != day_key:
        return None
    cards = prey.get("cartelas") or []
    c = cards[index] if index < len(cards) else None
    return c if isinstance(c, dict) else None


def prey_effect_text(card: dict, species_name: Callable[[int], str]) -> str:
    bonus, est = card.get("bonus"), int(card.get("est") or 0)
    vals = PREY_VALUES.get(bonus, ())
    v = vals[est - 1] if 1 <= est <= len(vals) else 0
    unit = "" if bonus == "spawn" else "%"
    return f"+{v}{unit} {PREY_LABELS.get(bonus, bonus)} em {species_name(card.get('pk'))} ({est}★)"


def choose_prey_species(options: list[int], state: GameState) -> int | None:
    """Prioridade: espécie da hunt atual → a que aparece na hunt de nível mais alto
    que o time já aguenta → a primeira da lista."""
    if not options:
        return None
    opts = [int(x) for x in options]
    hunt = state.hunt(state.hunt_slug)
    here = {int(e["pokeId"]) for e in (hunt or {}).get("especies") or [] if e.get("pokeId") is not None}
    for pk in opts:
        if pk in here:
            return pk
    team_levels = [p.get("level") or 0 for p in state.team] or [state.level or 0]
    reach = max(team_levels)
    best: tuple[int, int] | None = None   # (nível da hunt, pk)
    for h in state.hunts:
        lvl = h.get("nivel")
        if not isinstance(lvl, (int, float)) or lvl > reach:
            continue
        for e in h.get("especies") or []:
            pk = e.get("pokeId")
            if pk in opts and (best is None or lvl > best[0]):
                best = (int(lvl), int(pk))
    return best[1] if best else opts[0]


class PreyTask(Task):
    key = "prey"
    label = "Prey"

    def __init__(self) -> None:
        super().__init__()
        self._sent_stage: str | None = None

    def enabled(self, cfg: InstanceConfig) -> bool:
        return cfg.bonuses.prey_free

    def ok(self) -> None:
        super().ok()
        self._sent_stage = None

    async def run(self, ctx: Ctx) -> None:
        day = calendar.prey_day_key(ctx.server_ms)
        card = prey_card(ctx.state.automation, day)
        if card and card.get("bonus") and card.get("pk") is not None:
            stage = "done"
        elif card and card.get("bonus"):
            stage = "choose"
        else:
            stage = "roll"
        if self._sent_stage and stage != self._sent_stage:
            self.ok()  # o jogo confirmou a etapa enviada
        if stage == "done":
            self.status = "ativo: " + prey_effect_text(card, ctx.state.species_name)
            return
        if self.waiting_confirmation(ctx.now):
            return
        if self.pending_until:
            self.pending_until = 0.0
            self._sent_stage = None
            self.fail(ctx.now, "o Prey não confirmou; tentando de novo mais tarde")
            return
        if stage == "roll":
            if await ctx.api.prey_roll_free(0, day):
                self.pending_until = ctx.now + CONFIRM_TIMEOUT_S
                self._sent_stage = stage
                self.status = "roletada grátis"
                ctx.log("Prey: roletada grátis do dia")
            return
        pk = choose_prey_species(card.get("lista") or [], ctx.state)
        if pk is None:
            self.status = "sem opções na cartela"
            return
        if await ctx.api.prey_choose(0, day, pk):
            self.pending_until = ctx.now + CONFIRM_TIMEOUT_S
            self._sent_stage = stage
            self.status = f"escolhendo {ctx.state.species_name(pk)}"
            ctx.log(f"Prey: escolhendo {ctx.state.species_name(pk)} ({PREY_LABELS.get(card.get('bonus'), '')})")


# =====================================================================================
# Chocadeira
# =====================================================================================
def incubator_slots(eu: dict) -> tuple[int, set[int]]:
    """(chocadeiras liberadas, slots ocupados)."""
    choc = eu.get("chocadeira") or (eu.get("automation") or {}).get("chocadeira") or {}
    total = int(choc.get("total") or 1)
    used = {int(o.get("slot")) for o in choc.get("ovos") or [] if isinstance(o, dict) and o.get("slot") is not None}
    return total, used


def incubator_plan(eu: dict, shiny_item_id: int | None = None) -> tuple[int, str, str] | str:
    """(slot, ovo, nome) para colocar agora, ou o motivo de não colocar."""
    total, used = incubator_slots(eu)
    free = next((s for s in range(total) if s not in used), None)
    items = eu.get("items") or {}
    egg = None
    for e in EGGS:
        item_id = shiny_item_id if (e["ovo"] == "shiny" and shiny_item_id) else e["item"]
        if int(items.get(str(item_id), items.get(item_id, 0)) or 0) > 0:
            egg = e
            break
    if egg is None:
        return f"sem ovos na mochila ({len(used)}/{total} chocando)"
    if free is None:
        return f"chocadeiras cheias ({len(used)}/{total})"
    return free, egg["ovo"], egg["nome"]


class IncubatorTask(Task):
    key = "incubator"
    label = "Chocadeira"

    def __init__(self) -> None:
        super().__init__()
        self._used_before = 0

    def enabled(self, cfg: InstanceConfig) -> bool:
        return cfg.bonuses.incubator

    async def run(self, ctx: Ctx) -> None:
        shiny_id = (ctx.state.catalogs.get("ovoShiny") or {}).get("ovoItemId")
        _, used = incubator_slots(ctx.state.eu)
        if self.pending_until and len(used) > self._used_before:
            self.ok()  # o ovo entrou
        plan = incubator_plan(ctx.state.eu, shiny_id)
        if self.waiting_confirmation(ctx.now):
            return
        if isinstance(plan, str):
            self.ok()
            self.status = plan
            return
        if self.pending_until:
            self.pending_until = 0.0
            self.fail(ctx.now, "o ovo não entrou; tentando de novo mais tarde")
            return
        slot, ovo, nome = plan
        if await ctx.api.place_egg(slot, ovo):
            self._used_before = len(used)
            self.pending_until = ctx.now + CONFIRM_TIMEOUT_S
            self.status = f"colocando {nome}"
            ctx.log(f"Chocadeira: colocando {nome} na chocadeira {slot + 1}")

    def on_events(self, events: list[dict], ctx_log) -> None:
        for e in events:
            if e.get("k") == "ovoColocado":
                self.ok()
            elif e.get("k") == "ovoChocou":
                p = e.get("pokemon") or {}
                ctx_log(f"Chocadeira: chocou {'✨ ' if p.get('shiny') else ''}{p.get('nome') or 'um ovo'}")


def default_tasks() -> list[Task]:
    # Ordem de prioridade dentro de um tique.
    from bot.modes import ModeTask  # importa aqui: modes usa Task e Ctx deste módulo
    return [CaptureTask(), AutomationTask(), ModeTask(), PasseTask(), PreyTask(), IncubatorTask(), StockTask()]
