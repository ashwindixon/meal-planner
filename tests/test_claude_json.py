import copy
import json

import pytest

from planner import claude_cli, mealplan, prices


def test_extract_plain_object():
    assert claude_cli.extract_json('{"a": 1}') == {"a": 1}


def test_extract_fenced_block_with_prose():
    text = 'Here is your plan:\n```json\n{"a": [1, 2]}\n```\nEnjoy!'
    assert claude_cli.extract_json(text) == {"a": [1, 2]}


def test_extract_braces_inside_strings_and_leading_junk():
    text = 'Note {not json}. Result: {"s": "a } tricky { \\" string", "n": [1, {"x": 2}]} trailing'
    assert claude_cli.extract_json(text) == {"s": 'a } tricky { " string', "n": [1, {"x": 2}]}


def test_extract_array():
    assert claude_cli.extract_json('prices: [{"price": 1.5}]') == [{"price": 1.5}]


def test_extract_none():
    with pytest.raises(ValueError):
        claude_cli.extract_json("sorry, no idea")


def test_local_guard(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("PLANNER_ALLOW_LOCAL", raising=False)
    with pytest.raises(claude_cli.ClaudeError, match="outside GitHub Actions"):
        claude_cli.run("hi")


def test_sample_plan_is_valid(sample_plan, prefs):
    errors, warnings = mealplan.validate(sample_plan, prefs)
    assert errors == []
    assert warnings == []


def test_validate_catches_problems(sample_plan, prefs):
    plan = copy.deepcopy(sample_plan)
    plan["days"][0]["meals"] = plan["days"][0]["meals"][:2]            # missing dinner
    plan["days"][1]["meals"][0]["recipe_id"] = "nope"                  # unknown recipe
    plan["recipes"][0]["ingredients"][0]["unit"] = "cups"              # bad unit
    plan["days"][4]["meals"][2]["note"] = ""                           # null recipe without note
    errors, _ = mealplan.validate(plan, prefs)
    text = "\n".join(errors)
    assert "monday: missing meal slot 'dinner'" in text
    assert "'nope' is not in recipes" in text
    assert "unit must be g, ml or count" in text
    assert "note explaining why" in text


def test_extra_slots_allowed_but_regular_slots_still_required(sample_plan, prefs):
    plan = copy.deepcopy(sample_plan)
    plan["days"][0]["meals"].append({"slot": " Snack ", "recipe_id": "overnight-oats", "note": "requested"})
    plan["recipes"][0]["servings"] = 12
    errors, _ = mealplan.validate(plan, prefs)
    assert errors == []
    assert plan["days"][0]["meals"][-1]["slot"] == "snack"

    plan["days"][0]["meals"].append({"slot": "snack", "recipe_id": None, "note": "dup"})
    plan["days"][1]["meals"] = [m for m in plan["days"][1]["meals"] if m["slot"] != "lunch"]
    text = "\n".join(mealplan.validate(plan, prefs)[0])
    assert "slot 'snack' appears twice" in text
    assert "tuesday: missing meal slot 'lunch'" in text


def test_prompt_includes_requests(prefs, pantry):
    prefs.requests = ["A small dessert on Friday"]
    prompt = mealplan.build_prompt(prefs, pantry, [], "2026-12-07", feedback=["add snacks this week"])
    assert "- A small dessert on Friday" in prompt
    assert "- add snacks this week" in prompt
    assert "extra slot" in prompt


def test_requests_parsing():
    from planner import settings
    base = {"people": ["A"], "stores": ["Walmart"], "meal_slots": ["dinner"]}
    assert settings.Preferences.from_dict({**base, "requests": "one dessert"}).requests == ["one dessert"]
    assert settings.Preferences.from_dict({**base, "requests": ["x", " ", None]}).requests == ["x"]
    assert settings.Preferences.from_dict(base).requests == []


def test_validate_warns_on_short_servings(sample_plan, prefs):
    plan = copy.deepcopy(sample_plan)
    plan["recipes"][0]["servings"] = 4  # oats fill 5 slots x 2
    errors, warnings = mealplan.validate(plan, prefs)
    assert not errors and any("fills 5 slots" in w for w in warnings)


def test_generate_retries_once_with_errors(sample_plan, prefs, pantry):
    prompts = []

    def runner(prompt, **kw):
        prompts.append(prompt)
        return "oops not json" if len(prompts) == 1 else "```json\n" + json.dumps(sample_plan) + "\n```"

    plan, _ = mealplan.generate(prefs, pantry, [], "2026-12-07", runner=runner)
    assert len(prompts) == 2 and "rejected" in prompts[1]
    assert plan["summary"]


def test_generate_gives_up_after_two(prefs, pantry):
    with pytest.raises(mealplan.PlanError):
        mealplan.generate(prefs, pantry, [], "2026-12-07", runner=lambda p, **kw: '{"summary": ""}')


def test_price_parse_filters_and_normalizes(prefs):
    data = [
        {"store": "walmart", "item": "Milk", "package_qty": 1, "unit": "gallon", "price": 3.12, "source_url": "u"},
        {"store": "Target", "item": "milk", "package_qty": 1, "unit": "gallon", "price": 3},      # not our store
        {"store": "H-E-B", "item": "milk", "package_qty": 1, "unit": "count", "price": 3},        # wrong unit
        {"store": "Costco", "item": "caviar", "package_qty": 1, "unit": "oz", "price": 99},       # not asked
        {"store": "Costco", "item": "milk", "package_qty": "x", "unit": "ml", "price": 3},        # junk
    ]
    [e] = prices.parse_results(data, [("milk", "ml")], prefs, "2026-12-01")
    assert (e.store, e.item, e.unit, e.price, e.updated) == ("Walmart", "milk", "ml", 3.12, "2026-12-01")
    assert e.package_qty == pytest.approx(3785.411, abs=0.01)
