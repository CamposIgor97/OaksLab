"""Estado do jogo de uma conta, montado a partir das mensagens do WebSocket.

O servidor manda o estado do jogador em `welcome` (cheio) e depois em `estado`
(deltas). A mesclagem abaixo é a mesma do módulo do próprio jogo
(/shared/estado-delta.mjs, função criarMescladorDeEstado).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable


class StateMerger:
    """Porta em Python de criarMescladorDeEstado() do jogo."""

    def __init__(self) -> None:
        self._fields: dict[str, Any] | None = None
        self._pokemons: dict[Any, dict] = {}

    def merge(self, partial: dict | None) -> dict | None:
        if not partial:
            return self._build() if self._fields is not None else None
        partial = dict(partial)
        cheio = partial.pop("cheio", None)
        lista = partial.pop("pokemons", None)
        pk_mud = partial.pop("pkMud", None)
        pk_fora = partial.pop("pkFora", None)
        dex_mud = partial.pop("dexMud", None)
        dex_fora = partial.pop("dexFora", None)

        if cheio or self._fields is None:
            self._fields = partial
            self._pokemons = {p["id"]: p for p in (lista or [])}
            return self._build()

        self._fields.update(partial)
        if lista is not None:
            self._pokemons = {p["id"]: p for p in lista}
        for p in pk_mud or []:
            self._pokemons[p["id"]] = p
        for pid in pk_fora or []:
            self._pokemons.pop(pid, None)
        if dex_mud or dex_fora:
            dex = {**(self._fields.get("pokedex") or {}), **(dex_mud or {})}
            for chave in dex_fora or []:
                dex.pop(chave, None)
            self._fields["pokedex"] = dex
        return self._build()

    def _build(self) -> dict:
        return {**(self._fields or {}), "pokemons": list(self._pokemons.values())}


@dataclass
class GameState:
    """Visão do jogo de uma conta. `eu` é o objeto do jogador como o cliente do jogo o vê."""

    eu: dict = field(default_factory=dict)
    hunts: list[dict] = field(default_factory=list)
    catalogs: dict[str, Any] = field(default_factory=dict)
    welcomed: bool = False
    # servidorAgora − relógio local (ms), atualizado a cada estado
    server_offset_ms: float = 0.0
    clock: Callable[[], float] = field(default=time.time, repr=False)
    _merger: StateMerger = field(default_factory=StateMerger, repr=False)
    _species_names: dict[int, str] = field(default_factory=dict, repr=False)

    # Campos do `welcome` guardados como catálogo (bolas, itens, tipos, regras de captura...).
    CATALOG_KEYS = (
        "catalogoBolas", "itensCompraveis", "itensTipos", "potencias", "tabelaTipos",
        "captura", "chanceShiny", "multShinyStats", "maxEquipe", "safariPool",
        "misticoPool", "outlandDex", "ovoShiny", "ampliacaoHunt", "multHpSelvagem",
        "multDanoSelvagem", "tiposBoost", "pedrasEvolucao", "outlandTiers", "mercado", "itensNossos",
    )

    def apply(self, msg: dict) -> bool:
        """Aplica uma mensagem recebida. Devolve True se o estado do jogador mudou."""
        t = msg.get("t")
        if t == "welcome":
            self.welcomed = True
            self.hunts = msg.get("hunts") or []
            self._species_names = {
                int(e["pokeId"]): e.get("nome") or str(e["pokeId"])
                for h in self.hunts for e in (h.get("especies") or []) if e.get("pokeId") is not None
            }
            self.catalogs = {k: msg[k] for k in self.CATALOG_KEYS if k in msg}
            self.eu = self._merger.merge(msg.get("estado")) or {}
            self._sync_clock()
            return True
        if t == "estado":
            merged = self._merger.merge(msg.get("estado"))
            if merged is not None:
                self.eu = merged
                self._sync_clock()
                return True
        return False

    def _sync_clock(self) -> None:
        server = self.eu.get("servidorAgora")
        if isinstance(server, (int, float)):
            self.server_offset_ms = server - self.clock() * 1000

    def server_now_ms(self) -> float:
        """Hora do servidor agora (ms). As viradas de dia do jogo usam esta hora."""
        return self.clock() * 1000 + self.server_offset_ms

    # ---- leitura conveniente (nomes dos campos vêm do cliente do jogo) ----
    @property
    def nick(self) -> str | None:
        return self.eu.get("nick")

    @property
    def level(self) -> int | None:
        return self.eu.get("level")

    @property
    def gold(self) -> int | None:
        return self.eu.get("gold")

    @property
    def diamonds(self) -> int | None:
        return self.eu.get("diamonds")

    @property
    def gems(self) -> int | None:
        return self.eu.get("orbs")

    @property
    def hunt_slug(self) -> str | None:
        return self.eu.get("huntSlug")

    @property
    def in_center(self) -> bool:
        return bool(self.eu.get("noCentro"))

    @property
    def pokemons(self) -> list[dict]:
        return self.eu.get("pokemons") or []

    @property
    def active_pokemon(self) -> dict | None:
        active_id = self.eu.get("activeId")
        if active_id is None:
            return None
        return next((p for p in self.pokemons if p.get("id") == active_id), None)

    @property
    def team(self) -> list[dict]:
        """Pokemon da equipe (os que têm slot 0–4), na ordem dos slots. Confirmado na gravação."""
        team = [p for p in self.pokemons if p.get("slot") is not None]
        return sorted(team, key=lambda p: p["slot"])

    @property
    def balls(self) -> dict[int, int]:
        return _int_map(self.eu.get("balls"))

    @property
    def items(self) -> dict[int, int]:
        return _int_map(self.eu.get("items"))

    @property
    def automation(self) -> dict:
        return self.eu.get("automation") or {}

    def pokemon(self, pokemon_id) -> dict | None:
        return next((p for p in self.pokemons if p.get("id") == pokemon_id), None)

    def species_name(self, species_id) -> str:
        try:
            return self._species_names.get(int(species_id)) or f"#{species_id}"
        except (TypeError, ValueError):
            return str(species_id)

    def species_id(self, name: str | None) -> int | None:
        """Id da espécie pelo nome que aparece no campo (das espécies das hunts). None se não conhecida."""
        if not name:
            return None
        wanted = name.strip().lower()
        return next((sid for sid, n in self._species_names.items() if n.strip().lower() == wanted), None)

    def species_list(self) -> list[tuple[int, str]]:
        """(id, nome) de todas as espécies das hunts, em ordem de nome."""
        return sorted(self._species_names.items(), key=lambda kv: kv[1].lower())

    def caught(self, species_id: int) -> int:
        """Quantas vezes a espécie foi capturada (Pokédex da conta: {"46": {"c": 1}})."""
        entry = (self.eu.get("pokedex") or {}).get(str(species_id)) or {}
        try:
            return int(entry.get("c") or 0)
        except (TypeError, ValueError, AttributeError):
            return 0

    # ---- hunts (campos do jogo: slug, nome, area, nivel, especies[]) ----
    def hunt(self, slug: str | None) -> dict | None:
        if not slug:
            return None
        return next((h for h in self.hunts if h.get("slug") == slug), None)

    def hunt_name(self, slug: str | None) -> str | None:
        h = self.hunt(slug)
        return (h.get("nome") or h.get("name") or slug) if h else slug

    def hunt_level(self, slug: str | None) -> int | None:
        h = self.hunt(slug)
        if not h:
            return None
        lvl = h.get("nivel", h.get("level"))
        return int(lvl) if isinstance(lvl, (int, float)) else None


def _int_map(raw) -> dict[int, int]:
    """O jogo manda {"200": 293}; o bot usa {200: 293}."""
    out: dict[int, int] = {}
    for k, v in (raw or {}).items():
        try:
            out[int(k)] = int(v or 0)
        except (TypeError, ValueError):
            continue
    return out
