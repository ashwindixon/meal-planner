"""Price lookup through `claude -p` with WebSearch/WebFetch. Store sites are never scraped by our code."""
from __future__ import annotations

import datetime as dt
import sys

from . import claude_cli, units
from .pricebook import PriceBook, PriceEntry
from .settings import Preferences, norm_name

BATCH_SIZE = 15
REFRESH_CAP = 60


def build_prompt(items: list[tuple[str, str]], prefs: Preferences) -> str:
    lines = "\n".join(f"- {item} (we measure it in {unit})" for item, unit in items)
    return f"""Find current grocery prices near ZIP {prefs.zip} at these stores: {', '.join(prefs.stores)}.

Use web search (and fetch pages from search results if useful) to find the typical shelf price for
each item below at each store. Pick the package size most people would buy; you may list two sizes
for an item at one store if both are common (e.g. a Costco bulk pack). Skip a store if you cannot
find a reasonable price there. Prefer the store's own listing or a recent price aggregator.

Items:
{lines}

Reply with ONLY a JSON array, no prose. One object per (store, item, package size):
[{{"store": "<exactly one of: {', '.join(prefs.stores)}>", "item": "<item name exactly as given above>",
  "package_qty": 32, "unit": "oz", "price": 4.98, "source_url": "https://..."}}]

The unit must match how we measure the item: for 'g' use g, kg, oz or lb; for 'ml' use ml, l, fl oz or
gallon; for 'count' use count or dozen. price is the package price in USD."""


def parse_results(data, items: list[tuple[str, str]], prefs: Preferences, today: str) -> list[PriceEntry]:
    if not isinstance(data, list):
        raise ValueError("expected a JSON array of prices")
    wanted = {norm_name(i): (i, u) for i, u in items}
    stores = {s.lower(): s for s in prefs.stores}
    out = []
    for row in data:
        if not isinstance(row, dict):
            continue
        key = norm_name(row.get("item", ""))
        store = stores.get(str(row.get("store", "")).strip().lower())
        if key not in wanted or store is None:
            continue
        item, want_unit = wanted[key]
        try:
            qty, unit = units.normalize(float(row["package_qty"]), row.get("unit"))
            price = float(row["price"])
        except (KeyError, TypeError, ValueError):
            continue
        if unit != want_unit or qty <= 0 or price <= 0:
            continue
        out.append(PriceEntry(store, item, round(qty, 3), unit, round(price, 2), today,
                              str(row.get("source_url") or "")))
    return out


def lookup(items: list[tuple[str, str]], prefs: Preferences, book: PriceBook, *,
           model: str | None = None, runner=claude_cli.run) -> int:
    """Look up prices in batches, upsert into the book. Returns number of rows added.

    A failed batch is logged and skipped; the plan still goes out with those items unpriced.
    """
    today = dt.date.today().isoformat()
    added = 0
    for i in range(0, len(items), BATCH_SIZE):
        batch = items[i:i + BATCH_SIZE]
        try:
            text = runner(build_prompt(batch, prefs), allowed_tools=["WebSearch", "WebFetch"], model=model or None)
            entries = parse_results(claude_cli.extract_json(text), batch, prefs, today)
        except (claude_cli.ClaudeError, ValueError) as e:
            print(f"price lookup batch {i // BATCH_SIZE + 1} failed: {e}", file=sys.stderr)
            continue
        book.upsert(entries)
        added += len(entries)
        print(f"price lookup batch {i // BATCH_SIZE + 1}: {len(entries)} prices for {len(batch)} items")
    return added


def refresh(prefs: Preferences, book: PriceBook, *, limit: int = REFRESH_CAP, model: str | None = None,
            runner=claude_cli.run) -> int:
    return lookup(book.oldest_items(limit), prefs, book, model=model, runner=runner)
