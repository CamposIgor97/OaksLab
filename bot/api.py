"""Ações do jogo com o formato exato que o cliente envia (confirmado na gravação de 02/12/2026).

Cada método só monta a mensagem e chama `send`, que passa pela lista de permitidas e
pelo limite de ritmo da instância. Nada aqui decide *quando* agir: isso é das tarefas.
"""
from __future__ import annotations

from typing import Awaitable, Callable

# Campos que o cliente manda em todo auto.set (/shared/auto-set.mjs, CAMPOS_AUTO_SET)
AUTO_SET_FIELDS = (
    "autoBallAteCapturar", "autoBallSemParar", "autoBall",
    "ballIds",
    "autoRevive", "reviveIds",
    "autoPotion", "potionIds",
    "hpLimiar",
    "autoVoltarHunt",
    "pvpAutoFila",
)

PREY_FREE_ROLL = "tudo"  # PREY_ROLETADA_INTEIRA: a roletada grátis do dia


def auto_set_packet(automation: dict | None, patch: dict) -> dict:
    """Igual ao pacoteAutoSet do jogo: valores atuais + a mudança, sempre o pacote completo."""
    auto = automation if isinstance(automation, dict) else {}
    fields = {f: auto[f] for f in AUTO_SET_FIELDS if f in auto}
    return {"t": "auto.set", **fields, **patch}


class GameApi:
    def __init__(self, send: Callable[[dict], Awaitable[bool]]) -> None:
        self._send = send

    # ---- loja do NPC ----
    async def buy(self, kind: str, item_id: int, qty: int) -> bool:
        return await self._send({"t": "shop.buy", "kind": kind, "id": int(item_id), "qty": int(qty)})

    # ---- automações do próprio jogo ----
    async def set_automation(self, current: dict | None, patch: dict) -> bool:
        return await self._send(auto_set_packet(current, patch))

    # ---- bônus diários ----
    async def claim_passe(self) -> bool:
        return await self._send({"t": "passe.resgatar"})

    async def prey_roll_free(self, cartela: int, dia: str) -> bool:
        return await self._send({"t": "prey.roletar", "cartela": cartela, "categoria": PREY_FREE_ROLL, "dia": dia, "n": 0})

    async def prey_choose(self, cartela: int, dia: str, pk: int) -> bool:
        return await self._send({"t": "prey.escolher", "cartela": cartela, "dia": dia, "pk": int(pk)})

    async def place_egg(self, slot: int, ovo: str) -> bool:
        return await self._send({"t": "chocadeira.colocar", "slot": int(slot), "ovo": ovo})

    # ---- captura (o mesmo envio do botão "arremessar" num corpo caído) ----
    async def throw_ball(self, ball_id: int, slot: int) -> bool:
        return await self._send({"t": "ball.throw", "ballId": int(ball_id), "slot": int(slot)})

    # ---- hunt, equipe e Centro (usadas pelos modos da fase 3) ----
    async def select_hunt(self, slug: str) -> bool:
        return await self._send({"t": "hunt.select", "slug": slug})

    async def set_active(self, pokemon_id: int) -> bool:
        return await self._send({"t": "team.active", "pokemonId": pokemon_id})

    async def go_center(self) -> bool:
        """Ir ao Centro sem perder XP (o botão da hunt). Nunca usar centro.desistir."""
        return await self._send({"t": "centro.ir"})

    async def heal(self) -> bool:
        return await self._send({"t": "centro.curar"})
