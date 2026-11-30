"""Prompting Claude for a weekly plan and validating what comes back."""
from __future__ import annotations

import json
from collections import Counter

from . import claude_cli, units
from .settings import Pantry, Preferences

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

SCHEMA_TEXT = """{
  "summary": "2-4 sentence overview of the week",
  "days": [   // exactly 7, Monday first
    {"day": "monday",
     "meals": [ {"slot": "<one of the meal slots>", "recipe_id": "<id from recipes, or null if eating out/skipped>",
                 "note": "e.g. 'leftovers from Sunday prep' or 'eating out'"},
                // when people eat different things at a slot, one entry per person with "for":
                {"slot": "lunch", "for": ["<person>"], "recipe_id": "...", "note": "packed lunch box"},
                {"slot": "lunch", "for": ["<other person>"], "recipe_id": "...", "note": "at home"} ]}
  ],
  "recipes": [
    {"id": "short-kebab-id", "name": "Recipe name", "servings": 6,
     "prep_minutes": 15, "cook_minutes": 30,
     "ingredients": [ {"item": "chicken thighs", "quantity": 900, "unit": "g", "display": "2 lb chicken thighs"} ],
     "steps": ["step 1", "step 2"],
     "storage": "Fridge up to 4 days in airtight containers."}
  ],
  "prep_plan": ["Sunday: cook rice and chicken for Mon-Wed lunches", "..."]
}"""


class PlanError(RuntimeError):
    pass


def build_prompt(prefs: Preferences, pantry: Pantry, price_items: list[str], week_of: str,
                 feedback: list[str] | None = None, previous_plan: dict | None = None,
                 errors: list[str] | None = None) -> str:
    pantry_items = [f"{p.item}: {units.fmt_qty(p.quantity, p.unit)}" for p in pantry.items]
    schedule = "\n".join(f"- {d.title()}: {prefs.schedule.get(d, 'no notes')}" for d in DAYS)
    parts = [
        f"You are planning a week of home cooking (Monday {week_of} to Sunday) for "
        f"{len(prefs.people)} people: {', '.join(prefs.people)}. Each meal is {prefs.servings} servings.",
        f"Meal slots to fill every day: {', '.join(prefs.meal_slots)}. If the standing requests or "
        "requested changes ask for something extra (e.g. snacks, dessert), add it as an extra slot with a "
        "short lowercase name like 'snack' or 'dessert', only on the days it is wanted.",
        f"Schedule:\n{schedule}",
        f"Diet: {prefs.diet or 'no restrictions'}",
        f"Allergies (never use): {', '.join(prefs.allergies) or 'none'}",
        f"Dislikes (avoid): {', '.join(prefs.dislikes) or 'none'}",
        f"Likes: {', '.join(prefs.likes) or 'anything'}",
        "Standing requests (apply every week):\n" + ("\n".join(f"- {r}" for r in prefs.requests) or "- none"),
        f"Meal-prep day: {prefs.meal_prep_day.title()}. Weeknight (Mon-Fri) cooking must take at most "
        f"{prefs.max_weeknight_cook_minutes} minutes of active time; heavier cooking belongs on the prep day.",
        f"Weekly grocery budget: about ${prefs.weekly_budget:.0f} across {', '.join(prefs.stores)} near ZIP {prefs.zip}. "
        "Keep the ingredient list compact by reusing ingredients across recipes.",
        "Use meal prep and leftovers to keep weeknights easy: some recipes can be batch-cooked and reused "
        "across slots (the same recipe_id can appear in several slots). Each recipe is cooked once, so its "
        "'servings' must cover every slot that uses it (slots x servings per meal; a per-person meal "
        f"uses {prefs.servings / len(prefs.people):g} serving per person).",
        "If the schedule says people eat separately at a slot, give that slot one entry per person with a "
        f"'for' list (names: {', '.join(prefs.people)}), each with its own recipe; together the entries must "
        "cover everyone exactly once. Otherwise give one shared entry without 'for'.",
        "The standing requests and requested changes take priority over the general guidance above "
        "(e.g. a variety request limits how often a batch is reused).",
        f"Already in the pantry (use these up where sensible): {', '.join(pantry_items) or 'nothing listed'}.",
        f"Pantry staples we always have: {', '.join(pantry.staples) or 'none'}.",
        "Ingredient names: reuse these exact names when they fit, so prices can be matched: "
        + (", ".join(price_items + pantry.staples + [p.item for p in pantry.items]) or "(none yet)") + ". "
        "Otherwise use plain generic grocery names (no brands), singular/plural as commonly sold, e.g. 'eggs', 'yellow onion'.",
        "Ingredient quantity is the TOTAL for the whole recipe batch, and unit must be exactly one of "
        "'g', 'ml' or 'count'. Put the friendly measure in 'display'.",
    ]
    if previous_plan is not None:
        parts.append("This is a revision of the plan below. Apply the requested changes and keep "
                     "everything else as stable as possible.\nPrevious plan:\n"
                     + json.dumps(previous_plan, ensure_ascii=False))
    if feedback:
        parts.append("Requested changes (most recent last):\n" + "\n".join(f"- {f}" for f in feedback))
    if errors:
        parts.append("Your previous answer was rejected for these problems; fix all of them:\n"
                     + "\n".join(f"- {e}" for e in errors))
    parts.append("Reply with ONLY one JSON object, no prose, in this shape:\n" + SCHEMA_TEXT)
    return "\n\n".join(parts)


def _check_people_split(day: str, slot: str, entries: list[dict], people: list[str]) -> list[str]:
    """A slot is either one shared meal, or one meal per person/group with a 'for' list covering everyone once.

    Normalises each entry's 'for' to the names in preferences.
    """
    if len(entries) == 1 and not entries[0].get("for"):
        entries[0].pop("for", None)
        return []
    if any(not isinstance(m.get("for"), list) or not m["for"] for m in entries):
        return [f"{day} {slot}: has {len(entries)} entries, so each needs a 'for' list of people"]
    errors = []
    lookup = {p.lower(): p for p in people}
    covered: list[str] = []
    for m in entries:
        names = m["for"]
        resolved = []
        for n in names:
            p = lookup.get(str(n).strip().lower())
            if p is None:
                errors.append(f"{day} {slot}: unknown person {n!r} in 'for' (people: {', '.join(people)})")
            else:
                resolved.append(p)
        m["for"] = resolved
        covered += resolved
    if not errors:
        dupes = sorted({p for p in covered if covered.count(p) > 1})
        missing = [p for p in people if p not in covered]
        if dupes:
            errors.append(f"{day} {slot}: {', '.join(dupes)} assigned more than one meal")
        if missing:
            errors.append(f"{day} {slot}: no meal for {', '.join(missing)}")
    if len(entries) == 1 and not errors:
        entries[0].pop("for", None)  # 'for' covering everyone is just a shared meal
    return errors


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate(plan, prefs: Preferences) -> tuple[list[str], list[str]]:
    """Return (errors, warnings). Errors make the plan unusable; warnings are shown in the PDF."""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(plan, dict):
        return ["top level must be a JSON object"], warnings
    if not isinstance(plan.get("summary"), str) or not plan["summary"].strip():
        errors.append("'summary' must be a non-empty string")

    recipes = plan.get("recipes")
    recipe_by_id: dict[str, dict] = {}
    if not isinstance(recipes, list) or not recipes:
        errors.append("'recipes' must be a non-empty list")
        recipes = []
    for i, r in enumerate(recipes):
        where = f"recipes[{i}]"
        if not isinstance(r, dict):
            errors.append(f"{where} must be an object")
            continue
        rid = r.get("id")
        if not isinstance(rid, str) or not rid:
            errors.append(f"{where}.id must be a non-empty string")
            continue
        where = f"recipe '{rid}'"
        if rid in recipe_by_id:
            errors.append(f"duplicate recipe id '{rid}'")
        recipe_by_id[rid] = r
        if not isinstance(r.get("name"), str) or not r["name"].strip():
            errors.append(f"{where}: name missing")
        if not _is_num(r.get("servings")) or r["servings"] <= 0:
            errors.append(f"{where}: servings must be a positive number")
        for k in ("prep_minutes", "cook_minutes"):
            if not _is_num(r.get(k)) or r[k] < 0:
                errors.append(f"{where}: {k} must be a number >= 0")
        ings = r.get("ingredients")
        if not isinstance(ings, list) or not ings:
            errors.append(f"{where}: ingredients must be a non-empty list")
            ings = []
        for j, ing in enumerate(ings):
            w = f"{where} ingredient {j}"
            if not isinstance(ing, dict):
                errors.append(f"{w} must be an object")
                continue
            if not isinstance(ing.get("item"), str) or not ing["item"].strip():
                errors.append(f"{w}: item missing")
            if not _is_num(ing.get("quantity")) or ing["quantity"] <= 0:
                errors.append(f"{w} ({ing.get('item')}): quantity must be a positive number")
            if ing.get("unit") not in units.BASE_UNITS:
                errors.append(f"{w} ({ing.get('item')}): unit must be g, ml or count, got {ing.get('unit')!r}")
            if not isinstance(ing.get("display"), str):
                ing["display"] = f"{ing.get('quantity')} {ing.get('unit')} {ing.get('item')}"
        steps = r.get("steps")
        if not isinstance(steps, list) or not steps or not all(isinstance(s, str) for s in steps):
            errors.append(f"{where}: steps must be a non-empty list of strings")
        if not isinstance(r.get("storage"), str):
            r["storage"] = ""

    days = plan.get("days")
    uses: Counter[str] = Counter()
    if not isinstance(days, list) or len(days) != 7:
        errors.append("'days' must be a list of exactly 7 days, Monday first")
        days = days if isinstance(days, list) else []
    slots_lower = [s.lower() for s in prefs.meal_slots]
    for i, d in enumerate(days[:7]):
        day_name = DAYS[i] if i < 7 else f"day {i}"
        if not isinstance(d, dict) or not isinstance(d.get("meals"), list):
            errors.append(f"{day_name}: must be an object with a 'meals' list")
            continue
        d.setdefault("day", day_name)
        by_slot: dict[str, list[dict]] = {}
        for m in d["meals"]:
            if not isinstance(m, dict):
                errors.append(f"{day_name}: each meal must be an object")
                continue
            # Slots beyond meal_slots (e.g. "snack" from a request) are allowed as extras.
            slot = " ".join(str(m.get("slot") or "").lower().split())
            if not slot:
                errors.append(f"{day_name}: every meal needs a 'slot'")
            m["slot"] = slot
            by_slot.setdefault(slot, []).append(m)
            if not isinstance(m.get("note"), str):
                m["note"] = ""
        for slot, entries in by_slot.items():
            errors.extend(_check_people_split(day_name, slot, entries, prefs.people))
            for m in entries:
                rid = m.get("recipe_id")
                if rid in (None, ""):
                    m["recipe_id"] = None
                    if not m.get("note"):
                        errors.append(f"{day_name} {slot}: no recipe_id, so a note explaining why is required")
                elif rid not in recipe_by_id:
                    errors.append(f"{day_name} {slot}: recipe_id '{rid}' is not in recipes")
                else:
                    # A per-person meal uses only that person's share of the slot's servings.
                    uses[rid] += len(m["for"]) / len(prefs.people) if m.get("for") else 1
        for s in slots_lower:
            if s not in by_slot:
                errors.append(f"{day_name}: missing meal slot '{s}'")

    prep = plan.get("prep_plan")
    if not isinstance(prep, list) or not all(isinstance(p, str) for p in prep):
        errors.append("'prep_plan' must be a list of strings")

    if not errors:
        for rid, n in uses.items():
            needed = n * prefs.servings
            if recipe_by_id[rid]["servings"] < needed - 1e-9:
                warnings.append(f"'{recipe_by_id[rid]['name']}' makes {recipe_by_id[rid]['servings']} servings "
                                f"but fills {n:g} slots ({needed:g} servings)")
        for rid, r in recipe_by_id.items():
            if rid not in uses:
                warnings.append(f"recipe '{r.get('name')}' is not used in any meal")
    return errors, warnings


def generate(prefs: Preferences, pantry: Pantry, price_items: list[str], week_of: str, *,
             model: str | None = None, feedback: list[str] | None = None,
             previous_plan: dict | None = None, runner=claude_cli.run) -> tuple[dict, list[str]]:
    """Ask Claude for a plan; retry once with the validation errors if it is invalid."""
    errors: list[str] | None = None
    for _ in range(2):
        prompt = build_prompt(prefs, pantry, price_items, week_of, feedback, previous_plan, errors)
        text = runner(prompt, model=model or None)
        try:
            plan = claude_cli.extract_json(text)
        except ValueError as e:
            errors = [str(e)]
            continue
        errors, warnings = validate(plan, prefs)
        if not errors:
            return plan, warnings
    raise PlanError("Claude returned an invalid plan twice:\n" + "\n".join(errors or []))
