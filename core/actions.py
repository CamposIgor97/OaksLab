"""O que o bot pode enviar ao jogo, e em que ritmo.

Toda ação passa por aqui antes de sair: tipo na lista de permitidos, campos dentro
das regras (FIELD_RULES) e limite de ritmo por conta (o servidor responde "Devagar aí"
a rajadas). A lista e as regras são embutidas no hook.js, então valem nos dois lados.
"""
from __future__ import annotations

import asyncio
import time

# Só o que o bot envia hoje (bot/api.py). Acrescentar aqui conscientemente, uma a uma,
# junto com a regra de campos se a ação mexer com ouro, Gemas ou roletadas.
ALLOWED_TYPES: frozenset[str] = frozenset({
    # hunt e equipe
    "hunt.select", "team.active", "centro.ir", "centro.curar",
    # automações do próprio jogo
    "auto.set",
    # captura: bola num corpo caído (bot/capture.py)
    "ball.throw",
    # loja do NPC (ouro)
    "shop.buy",
    # bônus diários
    "passe.resgatar", "prey.roletar", "prey.escolher", "chocadeira.colocar",
})

# Previstas para as próximas fases, ainda NÃO permitidas. Antes de mover uma para
# ALLOWED_TYPES, escrever a regra de campos (ex.: market.comprar só com moeda de ouro).
PLANNED_TYPES: frozenset[str] = frozenset({
    "outland.tier", "team.move", "shop.autoColecao", "shop.autoVendaDepot",
    "colecao.mover", "sacrificio.resgatar", "pokemon.evoluir", "xpshare.escolher", "topcatch.pedir",
    "raid.info", "raid.inscrever", "boss.entrar", "boss.auto", "safari.entrar",
    "market.listar", "market.especies", "market.item", "market.itens",
    "market.comprar", "market.comprarLote", "market.meus",
})

# Regras de campos por tipo. Cada campo listado é obrigatório e precisa bater:
#   {"eq": valor}            igual (e do mesmo tipo)
#   {"in": [valores]}        um dos valores
#   {"int": [mín, máx]}      inteiro dentro da faixa (None = sem limite)
FIELD_RULES: dict[str, dict[str, dict]] = {
    # Market do NPC: só ouro, no máximo 9.999 por pedido (o mesmo limite do cliente)
    "shop.buy": {"kind": {"in": ["ball", "item"]}, "id": {"int": [1, None]}, "qty": {"int": [1, 9999]}},
    # Prey: só a roletada grátis do dia (categoria "tudo", n = 0); roletadas pagas ficam de fora
    "prey.roletar": {"categoria": {"eq": "tudo"}, "n": {"eq": 0}},
    # Bola: uma bola da mochila num slot do campo
    "ball.throw": {"ballId": {"int": [1, None]}, "slot": {"int": [0, None]}},
}

assert set(FIELD_RULES) <= ALLOWED_TYPES

# Nunca saem do bot: dinheiro real, chat, mensagens a outros jogadores, ações irreversíveis de conta.
BLOCKED_TYPES: frozenset[str] = frozenset({
    "loja.comprar", "passe.comprarVip", "orbs.sacar", "orbs.painel", "orbs.declararConta",
    "guild.doar", "amigo.coins", "banco.coins", "market.anunciarChat", "afiliado.recolher",
    "convite.resgatar", "chat.send", "chat.comando", "amigo.dm.enviar", "comercio.enviar",
    "pokemon.megaRetroceder", "pokemon.reduzirNivel", "nametag.usar",
    "guild.apagar", "guild.sair", "guild.transferirLider", "leilao.lance", "prey.desbloquear",
    # "desistir do combate": o jogo conta como nocaute do treinador e tira ~10% do XP do nível
    "centro.desistir",
})

assert not (ALLOWED_TYPES & BLOCKED_TYPES), "tipo ao mesmo tempo permitido e bloqueado"
assert not (PLANNED_TYPES & BLOCKED_TYPES), "tipo ao mesmo tempo previsto e bloqueado"


class ActionRejected(Exception):
    pass


def _field_ok(value, rule: dict) -> bool:
    if "eq" in rule:
        want = rule["eq"]
        return type(value) is type(want) and value == want
    if "in" in rule:
        return any(type(value) is type(v) and value == v for v in rule["in"])
    if "int" in rule:
        lo, hi = rule["int"]
        return (isinstance(value, int) and not isinstance(value, bool)
                and (lo is None or value >= lo) and (hi is None or value <= hi))
    return False


def check_allowed(msg: dict) -> None:
    t = msg.get("t") if isinstance(msg, dict) else None
    if not isinstance(t, str):
        raise ActionRejected("mensagem sem tipo")
    if t in BLOCKED_TYPES or t not in ALLOWED_TYPES:
        raise ActionRejected(f"ação '{t}' não está na lista de permitidas")
    for field, rule in FIELD_RULES.get(t, {}).items():
        if not _field_ok(msg.get(field), rule):
            raise ActionRejected(f"campo '{field}' fora do permitido em '{t}': {msg.get(field)!r}")


class RateLimiter:
    """Balde de fichas: `rate` ações por segundo, com rajada de até `burst`."""

    def __init__(self, rate: float, burst: int, clock=time.monotonic) -> None:
        self.rate = max(rate, 0.05)
        self.burst = max(burst, 1)
        self.clock = clock
        self._tokens = float(self.burst)
        self._last = clock()
        self._lock = asyncio.Lock()
        self.backoff_until = 0.0

    def _refill(self) -> None:
        now = self.clock()
        self._tokens = min(self.burst, self._tokens + (now - self._last) * self.rate)
        self._last = now

    def wait_time(self) -> float:
        self._refill()
        backoff = max(0.0, self.backoff_until - self.clock())
        if self._tokens >= 1:
            return backoff
        return max(backoff, (1 - self._tokens) / self.rate)

    async def acquire(self) -> None:
        async with self._lock:
            while (delay := self.wait_time()) > 0:
                await asyncio.sleep(delay)
            self._tokens -= 1

    def slow_down(self, seconds: float = 5.0) -> None:
        """O servidor pediu calma: segura tudo por alguns segundos."""
        self.backoff_until = max(self.backoff_until, self.clock() + seconds)
