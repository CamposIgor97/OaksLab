"""Modos de objetivo da fase 3: Farm XP, Farm Ouro e Hunt (fixa ou aleatórias não capturadas).

A tarefa lê o ranking que a instância mantém (bot/planner.py) e faz no máximo uma ação
por tique: trocar de hunt (`hunt.select`) ou trocar o pokemon ativo (`team.active`).
Regras de segurança:
- só troca de hunt fora de luta (trava de combate do jogo) e com 12 s entre trocas
- troca de ativo com 4 s entre trocas
- nunca usa `centro.desistir` (custa XP); se estiver no Centro, espera a volta automática
- fica no mínimo `min_stay_min` numa hunt e só troca se a outra for `switch_gain_pct`% melhor
- não mexe em nada durante Safari, Boss, Místico ou Casa
"""
from __future__ import annotations

import math
import random
from typing import Callable

from bot.planner import METRIC_LABELS, Choice, fmt_rate
from bot.tasks import CONFIRM_TIMEOUT_S, Ctx, Task
from core.config import InstanceConfig, ModeConfig
from core.state import GameState

HUNT_SWITCH_GAP_S = 12.0     # o jogo pede 10 s entre trocas de área
ACTIVE_SWITCH_GAP_S = 4.0    # o jogo pede 3 s entre trocas de ativo
CENTER_WAIT_S = 45.0         # no Centro: espera a volta automática antes de chamar a hunt
EXPLORE_EVERY_S = 60 * 60.0  # a cada 1 h na melhor, mede a 2ª por `min_stay_min`
RANKING_MAX_AGE_S = 180.0

MODE_LABELS = {"off": "Desligado", "xp": "Farm XP", "gold": "Farm Ouro", "hunt": "Hunt"}


def ranking_request(mode: ModeConfig, state: GameState) -> tuple[str, set[int] | None, set[str]]:
    """(métrica, pokemon permitidos, hunts que precisam entrar no ranking) para o modo atual."""
    if mode.mode == "gold":
        metric = "gold"
    elif mode.mode == "xp" and mode.xp_target == "pokemon":
        metric = "xp_pokemon"
    else:
        metric = "xp"
    ids: set[int] | None = None
    if metric == "xp_pokemon" and mode.level_pokemon_id is not None:
        ids = {mode.level_pokemon_id}
    elif not mode.choose_pokemon and state.eu.get("activeId") is not None:
        ids = {state.eu["activeId"]}
    include = {s for s in (state.hunt_slug, mode.hunt_slug) if s}
    return metric, ids, include


def busy_elsewhere(state: GameState) -> str | None:
    eu = state.eu
    if (eu.get("safari") or {}).get("dentro"):
        return "no Safari"
    if (eu.get("boss") or {}).get("arena"):
        return "na arena do Boss"
    if eu.get("mistico"):
        return "no encontro místico"
    if (eu.get("casa") or {}).get("dentro"):
        return "na Casa"
    return None


def hunt_switch_free(state: GameState, troca_livre_ms: float = 0) -> tuple[bool, float]:
    """Pode trocar de hunt agora? (livre, segundos até liberar).

    Mesma regra do cliente: fora de hunt ou no Centro está livre; numa hunt, só depois que a
    onda atual foi limpa ou que passou `centroLivreEm` (trava de combate), e depois de
    `trocaLivreEm` (espera de troca de área).
    """
    eu = state.eu
    now = state.server_now_ms()
    wait = max(0.0, (troca_livre_ms or 0) - now)
    if not eu.get("huntSlug") or eu.get("noCentro"):
        return wait <= 0, wait / 1000
    if (eu.get("combateOndaSeq") or 0) < (eu.get("ondaSeq") or 0):
        return wait <= 0, wait / 1000
    lock = max(0.0, float(eu.get("centroLivreEm") or 0) - now)
    wait = max(wait, lock)
    return wait <= 0, wait / 1000


def hunt_done(state: GameState, hunt: dict | None, captures: int) -> bool:
    """A hunt está concluída quando todas as espécies dela têm `captures` capturas na Pokédex."""
    if not hunt:
        return False
    dex = state.eu.get("pokedex") or {}
    ids = [e.get("pokeId") for e in hunt.get("especies") or [] if e.get("pokeId") is not None]
    return bool(ids) and all(int((dex.get(str(i)) or {}).get("c") or 0) >= captures for i in ids)


class ModeTask(Task):
    key = "mode"
    label = "Modo"

    def __init__(self, rng: random.Random | None = None) -> None:
        super().__init__()
        self.rng = rng or random.Random()
        self.target: Choice | None = None
        self.summary: dict = {}
        self._pending: tuple[str, object] | None = None
        self._last_hunt_cmd = -1e9
        self._last_active_cmd = -1e9
        self._seen_slug: str | None = None
        self._commanded_slug: str | None = None
        self._arrived_at = -1e9
        self._center_since: float | None = None
        self._troca_livre_ms = 0.0
        self._explore_slug: str | None = None
        self._explore_until = 0.0
        self._next_explore_at: float | None = None
        self._random_slug: str | None = None
        self._last_mode: str | None = None

    def enabled(self, cfg: InstanceConfig) -> bool:
        return cfg.mode.mode != "off"

    def disabled_text(self, cfg: InstanceConfig) -> str:
        return "desligado (escolha um modo em Configurar)"

    # ---- respostas do jogo ----
    def on_events(self, events: list[dict], ctx_log: Callable[[str], None]) -> None:
        for e in events or []:
            if e.get("k") == "hunt" and e.get("trocaLivreEm"):
                self._troca_livre_ms = float(e["trocaLivreEm"])

    def on_error(self, chave: str, texto: str, now: float) -> None:
        # Sem isso a mesma recusa contava duas vezes: agora e de novo quando o prazo da confirmação vencesse.
        self._pending = None
        super().on_error(chave, texto, now)

    # ---- decisão ----
    async def run(self, ctx: Ctx) -> None:
        mode = ctx.cfg.mode
        state = ctx.state
        now = ctx.now
        if mode.mode != self._last_mode:
            self._reset_targets()
            self._last_mode = mode.mode

        # chegada numa hunt nova; o tempo mínimo só vale para hunts que o bot escolheu
        if state.hunt_slug != self._seen_slug:
            self._seen_slug = state.hunt_slug
            self._arrived_at = now if state.hunt_slug == self._commanded_slug else -1e9
        self._center_since = (self._center_since or now) if state.in_center else None

        # confirmação da última ação
        if self._pending:
            kind, value = self._pending
            # No Centro o huntSlug já costuma ser o da hunt pedida: só confirma quando saiu do Centro.
            done = (kind == "hunt" and state.hunt_slug == value and not state.in_center) or \
                   (kind == "active" and state.eu.get("activeId") == value)
            if done:
                self._pending = None
                self.ok()
            elif self.waiting_confirmation(now):
                return
            else:
                self._pending = None
                self.fail(now, "o jogo não confirmou a troca; tento de novo depois")
                return

        busy = busy_elsewhere(state)
        if busy:
            self.status = f"pausado: conta {busy}"
            return
        ranking: list[Choice] = list(getattr(ctx, "ranking", None) or [])
        age = getattr(ctx, "ranking_age_s", 0.0)
        if not ranking:
            self.status = "calculando o ranking de hunts…"
            return
        if age > RANKING_MAX_AGE_S:
            self.status = "ranking desatualizado, recalculando…"
            return

        target, why = self._choose(ctx, mode, ranking)
        self.target = target
        if target is None:
            self.status = why
            return
        await self._act(ctx, mode, target, why)

    def _reset_targets(self) -> None:
        self._explore_slug = None
        self._explore_until = 0.0
        self._next_explore_at = None
        self._random_slug = None

    def _choose(self, ctx: Ctx, mode: ModeConfig, ranking: list[Choice]) -> tuple[Choice | None, str]:
        state = ctx.state
        now = ctx.now
        by_slug = {c.slug: c for c in ranking}
        viable = [c for c in ranking if c.viable]

        if mode.mode == "hunt":
            if mode.random_uncaught and not mode.hunt_slug:
                return self._choose_random(ctx, mode, viable, by_slug)
            if not mode.hunt_slug:
                return None, "escolha a hunt em Configurar → Modo"
            h = state.hunt(mode.hunt_slug)
            if h is None:
                return None, f"hunt '{mode.hunt_slug}' não existe mais no jogo"
            if int(state.level or 0) < int(h.get("nivel") or 0):
                return None, f"{h.get('nome')} precisa do treinador Nv {h.get('nivel')}"
            c = by_slug.get(mode.hunt_slug)
            if c is None:
                return None, f"nenhum pokemon do time pode caçar em {h.get('nome')} (Nv {h.get('nivel')})"
            if hunt_done(state, h, mode.captures_to_finish):
                return c, "concluída (já capturada); continuo nela"
            return c, ""

        if not viable:
            return None, "nenhuma hunt segura para o time agora (veja a tabela em Configurar → Modo)"
        best = viable[0]
        current = by_slug.get(state.hunt_slug or "")
        stay_s = mode.min_stay_min * 60.0
        in_current_s = now - self._arrived_at

        # exploração: medir a 2ª colocada de tempos em tempos
        if self._explore_slug:
            exp = by_slug.get(self._explore_slug)
            if exp and exp.viable and now < self._explore_until:
                return exp, f"medindo a 2ª melhor por {mode.min_stay_min} min"
            self._explore_slug = None
        if mode.explore and len(viable) > 1 and current is not None and current.slug == best.slug \
                and in_current_s >= stay_s:
            if self._next_explore_at is None:
                self._next_explore_at = now + EXPLORE_EVERY_S
            second = viable[1]
            if now >= self._next_explore_at and second.trust < 1.0:
                self._explore_slug = second.slug
                self._explore_until = now + stay_s + HUNT_SWITCH_GAP_S
                self._next_explore_at = now + EXPLORE_EVERY_S
                return second, f"medindo a 2ª melhor por {mode.min_stay_min} min"

        if current is None or not current.viable:
            return best, ""
        if current.slug == best.slug:
            return best, ""
        # histerese: fica o tempo mínimo e só troca se ganhar o bastante
        if in_current_s < stay_s:
            left = (stay_s - in_current_s) / 60
            return current, f"fico ao menos mais {left:.0f} min antes de comparar"
        if best.score > current.score * (1 + mode.switch_gain_pct / 100) or current.score <= 0:
            return best, ""
        return current, f"a melhor rende menos de {mode.switch_gain_pct}% a mais; fico"

    def _choose_random(self, ctx: Ctx, mode: ModeConfig, viable: list[Choice],
                       by_slug: dict[str, Choice]) -> tuple[Choice | None, str]:
        state = ctx.state
        cur = by_slug.get(self._random_slug or "")
        if cur and cur.viable and not hunt_done(state, state.hunt(cur.slug), mode.captures_to_finish):
            return cur, "hunt sorteada (espécie ainda não capturada)"
        if cur and hunt_done(state, state.hunt(cur.slug), mode.captures_to_finish):
            ctx.log(f"modo Hunt: {cur.name} concluída, sorteando a próxima")
        options = [c for c in viable if not hunt_done(state, state.hunt(c.slug), mode.captures_to_finish)]
        if not options:
            self._random_slug = None
            return None, "todas as hunts seguras e liberadas já foram concluídas"
        pick = self.rng.choice(options)
        self._random_slug = pick.slug
        return pick, "hunt sorteada (espécie ainda não capturada)"

    async def _act(self, ctx: Ctx, mode: ModeConfig, target: Choice, why: str) -> None:
        state = ctx.state
        now = ctx.now
        metric_label = METRIC_LABELS.get(_metric(mode), "")
        value = target.metric(_metric(mode))
        measured = f"medido {target.trust:.0%}" if target.trust > 0 else "estimado"
        where = f"{target.name} (Nv {target.level}) com {target.pokemon_name}"
        self.summary = {
            "slug": target.slug, "hunt": target.name, "level": target.level,
            "pokemon": target.pokemon_name, "pokemon_id": target.pokemon_id,
            "metric": metric_label, "value": round(value), "trust": target.trust,
            "viable": target.viable, "reason": target.reason, "note": why,
        }

        if state.in_center and self._center_since is not None and now - self._center_since < CENTER_WAIT_S:
            self.status = "no Centro: esperando a volta automática para a hunt"
            return
        if state.hunt_slug != target.slug or state.in_center:
            free, wait_s = hunt_switch_free(state, self._troca_livre_ms)
            if not free:
                self.status = f"vou para {where}; esperando a luta acabar ({max(1, math.ceil(wait_s))} s)"
                return
            if now - self._last_hunt_cmd < HUNT_SWITCH_GAP_S:
                self.status = f"vou para {where}; esperando a troca de área liberar"
                return
            if not await ctx.api.select_hunt(target.slug):
                self.fail(now, "não consegui pedir a troca de hunt")
                return
            self._last_hunt_cmd = ctx.now
            self._commanded_slug = target.slug
            self._pending = ("hunt", target.slug)
            self.pending_until = ctx.now + CONFIRM_TIMEOUT_S
            ctx.log(f"{MODE_LABELS[mode.mode]}: indo para {target.name} (Nv {target.level}) — "
                    f"{fmt_rate(value)} {metric_label} ({measured})" + (f" · {why}" if why else ""))
            self.status = f"indo para {where}"
            return

        want = target.pokemon_id
        if want is not None and state.eu.get("activeId") != want and (mode.choose_pokemon or _metric(mode) == "xp_pokemon"):
            if now - max(self._arrived_at, self._last_hunt_cmd) < 3.0 or now - self._last_active_cmd < ACTIVE_SWITCH_GAP_S:
                self.status = f"trocando o ativo para {target.pokemon_name} em instantes"
                return
            p = state.pokemon(want)
            if p is None:
                self.status = f"{target.pokemon_name} não está mais no time"
                return
            if not await ctx.api.set_active(want):
                self.fail(now, "não consegui trocar o pokemon ativo")
                return
            self._last_active_cmd = ctx.now
            self._pending = ("active", want)
            self.pending_until = ctx.now + CONFIRM_TIMEOUT_S
            ctx.log(f"{MODE_LABELS[mode.mode]}: ativo {target.pokemon_name} Nv {target.pokemon_level} em {target.name}")
            self.status = f"trocando o ativo para {target.pokemon_name}"
            return

        risk = "" if target.viable else f" · ⚠ {target.reason}"
        note = f" · {why}" if why else ""
        self.status = f"{where} · {fmt_rate(value)} {metric_label} ({measured}){risk}{note}"


def _metric(mode: ModeConfig) -> str:
    if mode.mode == "gold":
        return "gold"
    if mode.mode == "xp" and mode.xp_target == "pokemon":
        return "xp_pokemon"
    return "xp"
