"""Session economics from confirmed server events; no input attempt is a cost.

Cash flow uses observed gold balances. Operating profit values consumed supplies
at their NPC replacement price; buying that stock is NOT subtracted a second time.
Missing prices/IDs remain explicitly unknown, rather than becoming free supplies.
"""
from __future__ import annotations

import math
import time
from collections import Counter
from typing import Callable


def natural(value) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return int(number) if math.isfinite(number) and number >= 0 and number.is_integer() else None


def consumed_supply(event: dict) -> tuple[str, int | None, str] | None:
    """One confirmed use, including failed catches. Safari uses separate supplies."""
    if event.get("safari"):
        return None
    category = {"bola": "ball", "cura": "potion", "revive": "revive"}.get(event.get("k"))
    if category is None:
        return None
    kind = "ball" if category == "ball" else "item"
    return kind, natural(event.get("ballId" if kind == "ball" else "itemId")), category


class SessionEconomy:
    def __init__(self, price_of: Callable[[str, int], int | None],
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.price_of, self.clock = price_of, clock
        self.start_gold: int | None = None
        self.current_gold: int | None = None
        self.gross_gold = 0
        self.purchase_gold = 0
        self.purchase_count = 0
        self.unknown_purchases = 0
        self.used: Counter[str] = Counter()
        self.cost: Counter[str] = Counter()
        self.unpriced: Counter[str] = Counter()
        self.captures = 0
        self.online_seconds = 0.0
        self.gaps = 0
        self._last: float | None = None

    def observe_balance(self, gold) -> None:
        self.tick()
        self._last = self.clock()
        amount = natural(gold)
        if amount is not None:
            if self.start_gold is None:
                self.start_gold = amount
            self.current_gold = amount

    def tick(self) -> None:
        now = self.clock()
        if self._last is not None:
            self.online_seconds += max(0, now - self._last)
            self._last = now

    def pause(self, count_gap: bool = True) -> None:
        if self._last is not None:
            self.tick()
            self.gaps += int(count_gap)
        self._last = None

    def on_events(self, events: list[dict]) -> None:
        for event in events or []:
            if not isinstance(event, dict):
                continue
            kind = event.get("k")
            if kind == "morte" and event.get("quem") == "selvagem" and not event.get("safari"):
                self.gross_gold += natural(event.get("ouro")) or 0
            elif kind == "compra":
                amount = natural(event.get("gasto"))
                self.purchase_count += 1
                if amount is None:
                    self.unknown_purchases += 1
                else:
                    self.purchase_gold += amount
            supply = consumed_supply(event)
            if supply is None:
                continue
            item_kind, item_id, category = supply
            self.used[category] += 1
            if category == "ball" and event.get("sucesso") is True:
                self.captures += 1
            price = natural(self.price_of(item_kind, item_id)) if item_id is not None else None
            if price is None:
                self.unpriced[category] += 1
            else:
                self.cost[category] += price

    def snapshot(self) -> dict:
        self.tick()
        known_cost = sum(self.cost.values())
        unknown = sum(self.unpriced.values())
        profit = self.gross_gold - known_cost if not unknown else None
        cash = (self.current_gold - self.start_gold
                if self.current_gold is not None and self.start_gold is not None else None)
        attempts = self.used["ball"]
        return {
            "start_gold": self.start_gold, "current_gold": self.current_gold,
            "online_seconds": round(self.online_seconds, 2), "observation_gaps": self.gaps,
            "gross_gold": self.gross_gold, "purchase_gold": self.purchase_gold,
            "purchase_count": self.purchase_count, "unknown_purchases": self.unknown_purchases,
            "cash_change": cash,
            "other_cash_change": (cash - self.gross_gold + self.purchase_gold
                                  if cash is not None and not self.unknown_purchases else None),
            "consumable_gold": known_cost, "unpriced_uses": unknown,
            "ball_gold": self.cost["ball"], "potion_gold": self.cost["potion"],
            "revive_gold": self.cost["revive"],
            "balls_used": attempts, "potions_used": self.used["potion"], "revives_used": self.used["revive"],
            "captures": self.captures,
            "capture_rate_pct": round(100 * self.captures / attempts, 2) if attempts else None,
            "ball_gold_per_capture": (round(self.cost["ball"] / self.captures, 2)
                                      if self.captures and not self.unpriced["ball"] else None),
            "operating_profit": profit,
            "profit_per_hour": (round(profit * 3600 / self.online_seconds, 2)
                                if profit is not None and self.online_seconds >= 1 else None),
        }
