"""O que o Market do NPC vende (bolas, poções, revives), com preço e ícone.

Fontes, na mesma ordem do cliente do jogo:
- bolas: `catalogoBolas` do welcome (só as `compravel`), ícones de SPRITE_BOLA;
- poções e revives: /assets/items.json, `category` 'heal' ou 'revive' com `npcPrice > 0`,
  ícones de /assets/items-icons.json.
Sem rede e antes do primeiro login valem as tabelas de reserva abaixo (lidas do jogo em 02/12/2026).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass

from game.assets import AssetCache, asset_path

MAX_PER_ORDER = 9999  # o cliente limita cada compra a 9.999 unidades

# SPRITE_BOLA do cliente (app.js)
BALL_SPRITES = {
    1: "site/assets/ui/ball-poke.png",
    2: "site/assets/ui/ball-great.png",
    3: "/img/ball-super.png",
    4: "site/assets/ui/ball-ultra.png",
    5: "/img/ball-beast.png",
}

DEFAULT_BALLS = [
    {"id": 1, "nome": "Poke Ball", "catchRate": 1, "priceGold": 5, "compravel": True},
    {"id": 2, "nome": "Great Ball", "catchRate": 2, "priceGold": 20, "compravel": True},
    {"id": 3, "nome": "Super Ball", "catchRate": 3, "priceGold": 50, "compravel": True},
    {"id": 4, "nome": "Ultra Ball", "catchRate": 4, "priceGold": 130, "compravel": True},
]

DEFAULT_ITEMS = [
    {"id": 200, "name": "Small Potion", "category": "heal", "npcPrice": 50, "icon_rel": "site/assets/markitems/small_potion.png"},
    {"id": 201, "name": "Great Potion", "category": "heal", "npcPrice": 150, "icon_rel": "site/assets/markitems/great_potion.png"},
    {"id": 202, "name": "Ultra Potion", "category": "heal", "npcPrice": 400, "icon_rel": "site/assets/markitems/ultra_potion.png"},
    {"id": 203, "name": "Hyper Potion", "category": "heal", "npcPrice": 800, "icon_rel": "site/assets/markitems/hyper_potion.png"},
    {"id": 204, "name": "Ultimate Potion", "category": "heal", "npcPrice": 1500, "icon_rel": "site/assets/markitems/ultimate_potion.png"},
    {"id": 205, "name": "Revive", "category": "revive", "npcPrice": 600, "icon_rel": "site/assets/markitems/revive.png"},
    {"id": 206, "name": "Max Revive", "category": "revive", "npcPrice": 2500, "icon_rel": "site/assets/markitems/max_revive.png"},
]

# Ovos da chocadeira (/shared/chocadeira.mjs): item da mochila -> id que vai em chocadeira.colocar
EGGS = (
    {"item": 70094, "ovo": "shiny", "nome": "Shiny Egg"},
    {"item": 70093, "ovo": "p4", "nome": "Mystery Egg P4"},
    {"item": 70092, "ovo": "p3", "nome": "Mystery Egg P3"},
    {"item": 70091, "ovo": "p2", "nome": "Mystery Egg P2"},
)

CATEGORY_TITLES = {"ball": "Pokebolas", "heal": "Poções", "revive": "Revives"}


@dataclass(frozen=True)
class ShopEntry:
    kind: str       # 'ball' | 'item' — o campo `kind` do shop.buy
    id: int
    name: str
    price: int      # ouro por unidade
    category: str   # 'ball' | 'heal' | 'revive'
    icon: str | None  # caminho no site, ex.: /assets/site/assets/ui/ball-poke.png

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.id}"


class ItemDB:
    """Nomes, preços e ícones dos itens comuns. Carrega uma vez (thread-safe)."""

    def __init__(self, cache: AssetCache | None = None) -> None:
        self.cache = cache or AssetCache()
        self._lock = threading.Lock()
        self._loaded = False
        self.items: dict[int, dict] = {}
        self.icons: dict[int, str] = {}
        self._use_defaults()

    def _use_defaults(self) -> None:
        self.items = {i["id"]: dict(i) for i in DEFAULT_ITEMS}
        self.icons = {i["id"]: i["icon_rel"] for i in DEFAULT_ITEMS}

    def ensure_loaded(self) -> bool:
        """Baixa (ou lê do cache) items.json e items-icons.json. Devolve True se veio do jogo."""
        with self._lock:
            if self._loaded:
                return True
        raw = self.cache.json("/assets/items.json")
        icons = self.cache.json("/assets/items-icons.json")
        if not raw:
            return False
        lst = raw.get("items", raw) if isinstance(raw, dict) else raw
        items = {int(i["id"]): i for i in lst if isinstance(i, dict) and "id" in i}
        with self._lock:
            if items:
                self.items = items
            if isinstance(icons, dict):
                self.icons = {int(k): v for k, v in icons.items() if str(k).isdigit()}
            self._loaded = True
        return True

    def name(self, item_id: int) -> str:
        it = self.items.get(int(item_id))
        return (it or {}).get("name") or f"Item {item_id}"

    def icon(self, item_id: int) -> str | None:
        return asset_path(self.icons.get(int(item_id)))

    def npc_items(self, category: str) -> list[dict]:
        out = [i for i in self.items.values() if i.get("category") == category and (i.get("npcPrice") or 0) > 0]
        return sorted(out, key=lambda i: (i["npcPrice"], i["id"]))


def build_shop(catalogo_bolas: list[dict] | None, db: ItemDB) -> list[ShopEntry]:
    """Tudo que dá para comprar com ouro no Market do NPC, na ordem da loja."""
    balls = [b for b in (catalogo_bolas or DEFAULT_BALLS) if b.get("compravel") and (b.get("priceGold") or 0) > 0]
    out = [
        ShopEntry("ball", int(b["id"]), b.get("nome") or f"Bola {b['id']}", int(b["priceGold"]), "ball",
                  asset_path(BALL_SPRITES.get(int(b["id"])) or b.get("icone")))
        for b in sorted(balls, key=lambda b: (b["priceGold"], b["id"]))
    ]
    for cat in ("heal", "revive"):
        for it in db.npc_items(cat):
            out.append(ShopEntry("item", int(it["id"]), it.get("name") or f"Item {it['id']}",
                                 int(it["npcPrice"]), cat, db.icon(it["id"])))
    return out


def egg_for_item(item_id: int, shiny_item_id: int | None = None) -> str | None:
    if shiny_item_id is not None and int(item_id) == int(shiny_item_id):
        return "shiny"
    return next((e["ovo"] for e in EGGS if e["item"] == int(item_id)), None)


# Um ItemDB por processo: interface e motor leem o mesmo.
ITEM_DB = ItemDB()
