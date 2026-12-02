"""O que o bot pode enviar ao jogo, e em que ritmo.

Toda ação passa por aqui antes de sair: tipo na lista de permitidos e
limite de ritmo por conta (o servidor responde "Devagar aí" a rajadas).
A mesma lista é embutida no hook.js, então um tipo fora dela é barrado nos dois lados.
"""
from __future__ import annotations

import asyncio
import time

# Ações que as fases 1–5 usam. Acrescentar aqui conscientemente, uma a uma.
ALLOWED_TYPES: frozenset[str] = frozenset({
    # hunt e equipe
    "hunt.select", "outland.tier", "team.active", "team.move",
    "centro.ir", "centro.curar",
    # captura e automações do próprio jogo
    "ball.throw", "auto.set", "shop.autoColecao", "shop.autoVendaDepot", "colecao.mover",
    # loja do NPC (ouro)
    "shop.buy",
    # bônus diários e progressão
    "passe.resgatar", "prey.roletar", "prey.escolher", "chocadeira.colocar",
    "sacrificio.resgatar", "pokemon.evoluir", "xpshare.escolher", "topcatch.pedir",
    "raid.info", "raid.inscrever", "boss.entrar", "boss.auto", "safari.entrar",
    # mercado da comunidade (leitura e compra)
    "market.listar", "market.especies", "market.item", "market.itens",
    "market.comprar", "market.comprarLote", "market.meus",
})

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


class ActionRejected(Exception):
    pass


def check_allowed(msg: dict) -> None:
    t = msg.get("t") if isinstance(msg, dict) else None
    if not isinstance(t, str):
        raise ActionRejected("mensagem sem tipo")
    if t in BLOCKED_TYPES or t not in ALLOWED_TYPES:
        raise ActionRejected(f"ação '{t}' não está na lista de permitidas")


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
