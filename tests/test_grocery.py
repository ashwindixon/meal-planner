import pytest

from planner import grocery
from planner.pricebook import PriceBook, PriceEntry


def _plan(*recipes, uses=None):
    uses = uses or [r["id"] for r in recipes]
    return {"days": [{"meals": [{"slot": "dinner", "recipe_id": rid} for rid in uses]}], "recipes": list(recipes)}


def _recipe(rid, *ings):
    return {"id": rid, "name": rid.title(), "ingredients": [
        {"item": i, "quantity": q, "unit": u, "display": ""} for i, q, u in ings]}


def test_aggregate_sums_across_recipes_and_ignores_unused():
    plan = _plan(_recipe("a", ("Rice", 300, "g"), ("eggs", 2, "count")),
                 _recipe("b", ("rice ", 200, "g")),
                 _recipe("unused", ("caviar", 50, "g")),
                 uses=["a", "b", "a"])  # a used twice still counts once (one batch)
    needs = {(n.item.lower().strip(), n.unit): n.quantity for n in grocery.aggregate_needs(plan)}
    assert needs == {("rice", "g"): 500, ("eggs", "count"): 2}


def test_pantry_and_staples(pantry):
    needs = [grocery.Need("rice", "g", 1300), grocery.Need("eggs", "count", 4),
             grocery.Need("olive oil", "ml", 30), grocery.Need("milk", "ml", 500)]
    remaining, skipped, covered = grocery.apply_pantry(needs, pantry)
    assert [(n.item, n.quantity) for n in remaining] == [("rice", 300), ("milk", 500)]
    assert skipped == ["olive oil"]
    assert covered == ["eggs"]


def test_pantry_units_must_match(pantry):
    # pantry rice is in g; a need in count is not reduced by it
    remaining, _, _ = grocery.apply_pantry([grocery.Need("rice", "count", 1)], pantry)
    assert remaining[0].quantity == 1


def test_cheapest_total_cost_wins_not_unit_price():
    book = PriceBook([
        PriceEntry("Costco", "salmon", 1360, "g", 22.99),   # cheaper per gram, but 1 pack
        PriceEntry("H-E-B", "salmon", 454, "g", 9.98),      # 2 packs = 19.96
    ])
    [line] = grocery.price_needs([grocery.Need("salmon", "g", 680)], book, ["Walmart", "H-E-B", "Costco"])
    assert (line.store, line.packages, line.cost) == ("H-E-B", 2, 19.96)


def test_rounds_up_to_whole_packages_and_filters_stores():
    book = PriceBook([
        PriceEntry("Walmart", "milk", 3785, "ml", 3.12),
        PriceEntry("Target", "milk", 100, "ml", 0.01),       # not one of our stores
        PriceEntry("Walmart", "milk", 1, "count", 0.10),     # wrong unit
    ])
    [line] = grocery.price_needs([grocery.Need("Milk", "ml", 4000)], book, ["Walmart"])
    assert (line.store, line.packages, line.cost) == ("Walmart", 2, 6.24)


def test_tie_breaks_by_store_order():
    book = PriceBook([PriceEntry("Costco", "lime", 1, "count", 0.25), PriceEntry("Walmart", "lime", 1, "count", 0.25)])
    [line] = grocery.price_needs([grocery.Need("lime", "count", 2)], book, ["Walmart", "H-E-B", "Costco"])
    assert line.store == "Walmart"


def test_unpriced_items():
    [line] = grocery.price_needs([grocery.Need("saffron", "g", 1)], PriceBook([]), ["Walmart"])
    assert line.store == grocery.UNPRICED and line.cost is None


def test_build_sample(sample_plan, prefs, pantry, sample_book):
    g = grocery.build(sample_plan, prefs, pantry, sample_book)
    items = {l.item: l for l in g.lines}
    assert "cumin" not in items and "olive oil" not in items          # staples
    assert items["rice"].need == pytest.approx(300)                   # 1300 g - 1 kg pantry
    assert items["eggs"].need == 2                                     # 8 - 6 pantry
    assert items["garam masala"].cost is None
    assert g.total == pytest.approx(sum(l.cost for l in g.lines if l.cost is not None))
    assert g.weekly_budget == pytest.approx(120)                       # 520 * 12 / 52
    assert g.over_budget == (g.total > 120)
    assert list(g.by_store(prefs.stores))[-1] == grocery.UNPRICED


def test_pricebook_roundtrip_and_upsert(tmp_path):
    path = tmp_path / "prices.csv"
    book = PriceBook([PriceEntry("Walmart", "milk", 3785.4, "ml", 3.12, "2026-01-01"),
                      PriceEntry("Walmart", "milk", 1892.7, "ml", 1.98, "2026-01-01"),
                      PriceEntry("H-E-B", "milk", 3785.4, "ml", 2.98, "2026-02-01")], path)
    book.save()
    loaded = PriceBook.load(path)
    assert len(loaded.entries) == 3
    loaded.upsert([PriceEntry("Walmart", "Milk", 3785.4, "ml", 3.50, "2026-03-01")])
    walmart = loaded.for_item("milk", "ml", ["Walmart"])
    assert [e.price for e in walmart] == [3.50]                        # both old Walmart sizes replaced
    assert loaded.oldest_items(5) == [("milk", "ml")]
