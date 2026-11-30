"""The price book: data/prices.csv (store,item,package_qty,unit,price,updated,source_url)."""
from __future__ import annotations

import csv
from dataclasses import asdict, dataclass
from pathlib import Path

from . import units
from .settings import PRICES_CSV, norm_name

FIELDS = ["store", "item", "package_qty", "unit", "price", "updated", "source_url"]


@dataclass
class PriceEntry:
    store: str
    item: str
    package_qty: float  # base unit
    unit: str           # g, ml or count
    price: float
    updated: str = ""   # ISO date
    source_url: str = ""

    @property
    def key(self) -> str:
        return norm_name(self.item)


class PriceBook:
    def __init__(self, entries: list[PriceEntry] | None = None, path: Path | None = None):
        self.entries: list[PriceEntry] = entries or []
        self.path = path

    @classmethod
    def load(cls, path: Path | None = None) -> "PriceBook":
        path = path or PRICES_CSV
        entries: list[PriceEntry] = []
        if path.exists():
            with open(path, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    try:
                        qty, unit = units.normalize(float(row["package_qty"]), row["unit"])
                        price = float(row["price"])
                    except (ValueError, KeyError, TypeError):
                        continue  # skip malformed hand edits rather than crash
                    if qty <= 0 or price < 0 or not row.get("item") or not row.get("store"):
                        continue
                    entries.append(PriceEntry(
                        store=row["store"].strip(), item=row["item"].strip(), package_qty=qty,
                        unit=unit, price=price, updated=(row.get("updated") or "").strip(),
                        source_url=(row.get("source_url") or "").strip(),
                    ))
        return cls(entries, path)

    def save(self, path: Path | None = None) -> None:
        path = path or self.path or PRICES_CSV
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = sorted(self.entries, key=lambda e: (e.key, e.store.lower(), e.package_qty))
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            for e in rows:
                d = asdict(e)
                d["package_qty"] = f"{e.package_qty:g}"
                d["price"] = f"{e.price:.2f}"
                w.writerow(d)

    def item_names(self) -> list[str]:
        seen: dict[str, str] = {}
        for e in self.entries:
            seen.setdefault(e.key, e.item)
        return sorted(seen.values(), key=str.lower)

    def for_item(self, item: str, unit: str | None = None, stores: list[str] | None = None) -> list[PriceEntry]:
        key = norm_name(item)
        store_keys = {s.lower() for s in stores} if stores else None
        return [
            e for e in self.entries
            if e.key == key and (unit is None or e.unit == unit)
            and (store_keys is None or e.store.lower() in store_keys)
        ]

    def has_price(self, item: str, unit: str, stores: list[str] | None = None) -> bool:
        return bool(self.for_item(item, unit, stores))

    def upsert(self, new_entries: list[PriceEntry]) -> None:
        """Replace all rows for each (store, item) present in new_entries."""
        replaced = {(e.store.lower(), e.key) for e in new_entries}
        self.entries = [e for e in self.entries if (e.store.lower(), e.key) not in replaced]
        self.entries.extend(new_entries)

    def oldest_items(self, limit: int) -> list[tuple[str, str]]:
        """(item, unit) pairs ordered by their oldest `updated` date, oldest first."""
        oldest: dict[tuple[str, str], tuple[str, str]] = {}  # (key, unit) -> (date, display)
        for e in self.entries:
            k = (e.key, e.unit)
            cur = oldest.get(k)
            if cur is None or (e.updated or "") < cur[0]:
                oldest[k] = (e.updated or "", e.item)
        ordered = sorted(oldest.items(), key=lambda kv: (kv[1][0], kv[0][0]))
        return [(disp, unit) for (key, unit), (_, disp) in ordered[:limit]]
