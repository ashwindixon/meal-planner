"""Turn a validated plan into a priced, store-split grocery list."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field

from . import units
from .pricebook import PriceBook
from .settings import Pantry, Preferences, norm_name

UNPRICED = "Unpriced"


@dataclass
class Need:
    item: str      # display name (first seen)
    unit: str      # base unit
    quantity: float
    recipes: list[str] = field(default_factory=list)


@dataclass
class GroceryLine:
    item: str
    unit: str
    need: float
    store: str
    packages: int = 0
    package_qty: float = 0.0
    unit_price: float = 0.0       # price per package
    cost: float | None = None     # None when unpriced
    updated: str = ""
    source_url: str = ""


@dataclass
class GroceryList:
    lines: list[GroceryLine]
    weekly_budget: float
    skipped_staples: list[str]
    from_pantry: list[str]

    @property
    def total(self) -> float:
        return round(sum(l.cost for l in self.lines if l.cost is not None), 2)

    @property
    def unpriced(self) -> list[GroceryLine]:
        return [l for l in self.lines if l.cost is None]

    @property
    def over_budget(self) -> bool:
        return self.total > self.weekly_budget

    def by_store(self, store_order: list[str]) -> dict[str, list[GroceryLine]]:
        groups: dict[str, list[GroceryLine]] = {}
        order = [*store_order, UNPRICED]
        for line in sorted(self.lines, key=lambda l: l.item.lower()):
            groups.setdefault(line.store, []).append(line)
        return {s: groups[s] for s in sorted(groups, key=lambda s: order.index(s) if s in order else len(order))}

    def store_totals(self) -> dict[str, float]:
        totals: Counter[str] = Counter()
        for l in self.lines:
            if l.cost is not None:
                totals[l.store] += l.cost
        return {k: round(v, 2) for k, v in totals.items()}

    def to_dict(self) -> dict:
        return {
            "total": self.total,
            "weekly_budget": round(self.weekly_budget, 2),
            "lines": [asdict(l) for l in self.lines],
            "skipped_staples": self.skipped_staples,
            "from_pantry": self.from_pantry,
        }


def aggregate_needs(plan: dict) -> list[Need]:
    """Sum ingredients over every recipe used in the plan.

    Each recipe's quantities are totals for the whole batch, and a recipe is
    cooked once per week however many meal slots (leftovers) it fills.
    """
    used = {m.get("recipe_id") for d in plan.get("days", []) for m in d.get("meals", []) if m.get("recipe_id")}
    needs: dict[tuple[str, str], Need] = {}
    for r in plan.get("recipes", []):
        if r.get("id") not in used:
            continue
        for ing in r.get("ingredients", []):
            qty, unit = units.normalize(float(ing["quantity"]), ing["unit"])
            k = (norm_name(ing["item"]), unit)
            n = needs.get(k)
            if n is None:
                n = needs[k] = Need(item=str(ing["item"]).strip(), unit=unit, quantity=0.0)
            n.quantity += qty
            if r.get("name") and r["name"] not in n.recipes:
                n.recipes.append(r["name"])
    return list(needs.values())


def apply_pantry(needs: list[Need], pantry: Pantry) -> tuple[list[Need], list[str], list[str]]:
    """Drop staples and subtract what is already on hand.

    Returns (remaining needs, skipped staple names, items fully covered by pantry).
    """
    staples = pantry.staple_keys()
    on_hand: dict[tuple[str, str], float] = {}
    for p in pantry.items:
        k = (norm_name(p.item), p.unit)
        on_hand[k] = on_hand.get(k, 0.0) + p.quantity

    remaining, skipped, covered = [], [], []
    for n in needs:
        key = norm_name(n.item)
        if key in staples:
            skipped.append(n.item)
            continue
        have = on_hand.get((key, n.unit), 0.0)
        left = n.quantity - have
        if left <= 1e-9:
            covered.append(n.item)
            continue
        remaining.append(Need(n.item, n.unit, left, list(n.recipes)))
    return remaining, skipped, covered


def price_needs(needs: list[Need], book: PriceBook, stores: list[str]) -> list[GroceryLine]:
    """Pick, per item, the store and package with the cheapest total cost."""
    lines = []
    for n in needs:
        best: GroceryLine | None = None
        for e in book.for_item(n.item, n.unit, stores):
            pk = units.packages_needed(n.quantity, e.package_qty)
            cost = round(pk * e.price, 2)
            cand = GroceryLine(n.item, n.unit, n.quantity, e.store, pk, e.package_qty, e.price, cost,
                               e.updated, e.source_url)
            if best is None or cost < best.cost or (
                cost == best.cost and _store_rank(e.store, stores) < _store_rank(best.store, stores)
            ):
                best = cand
        lines.append(best or GroceryLine(n.item, n.unit, n.quantity, UNPRICED))
    return lines


def _store_rank(store: str, stores: list[str]) -> int:
    lowered = [s.lower() for s in stores]
    return lowered.index(store.lower()) if store.lower() in lowered else len(stores)


def build(plan: dict, prefs: Preferences, pantry: Pantry, book: PriceBook) -> GroceryList:
    remaining, skipped, covered = apply_pantry(aggregate_needs(plan), pantry)
    lines = price_needs(remaining, book, prefs.stores)
    return GroceryList(lines, prefs.weekly_budget, sorted(set(skipped)), sorted(set(covered)))


def unpriced_needs(plan: dict, prefs: Preferences, pantry: Pantry, book: PriceBook) -> list[tuple[str, str]]:
    """(item, unit) pairs on the list that have no usable price yet."""
    remaining, _, _ = apply_pantry(aggregate_needs(plan), pantry)
    return [(n.item, n.unit) for n in remaining if not book.has_price(n.item, n.unit, prefs.stores)]
