"""Turn per-hunt supply consumption into bounded stock coverage targets."""
from dataclasses import dataclass
import math

from core.config import StockConfig
from game.catalog import MAX_PER_ORDER


@dataclass(frozen=True)
class SupplyDemand:
    below: int
    target: int
    minimum_batch: int
    emergency_below: int
    rate_h: float | None = None
    source: str = 'manual'


def adaptive_demands(stock: StockConfig, rates: dict[str, float]) -> dict[str, SupplyDemand]:
    cfg = stock.adaptive
    if not cfg.enabled:
        return {}
    result = {}
    safety = 1 + cfg.safety_pct / 100
    for rule in stock.rules:
        if not rule.enabled:
            continue
        key = f'{rule.kind}:{rule.id}'
        rate = rates.get(key)
        if rate is None or not math.isfinite(rate) or rate <= 0:
            # Until measured, keep the user's quantities but wait for a useful
            # batch. With almost no inventory, the emergency budget can act.
            target = max(rule.target, rule.below)
            result[key] = SupplyDemand(rule.below, target, min(MAX_PER_ORDER, max(1, target - rule.below)),
                                       min(3, max(0, rule.below - 1)), source='manual_until_measured')
            continue
        units = lambda minutes: max(1, math.ceil(rate * minutes / 60 * safety))
        below = units(cfg.reorder_minutes)
        target = max(below + 1, units(cfg.coverage_minutes))
        result[key] = SupplyDemand(below, target, min(MAX_PER_ORDER, units(cfg.minimum_batch_minutes)),
                                   min(below - 1, units(cfg.emergency_minutes)), rate, 'measured')
    return result
