import json
from pathlib import Path

import pytest

from planner import settings
from planner.pricebook import PriceBook

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def prefs():
    return settings.Preferences.from_dict({
        "people": ["Alex", "Sam"], "servings": 2, "zip": "78701",
        "stores": ["Walmart", "H-E-B", "Costco"], "monthly_budget": 520,
        "meal_slots": ["breakfast", "lunch", "dinner"],
    })


@pytest.fixture
def pantry():
    return settings.Pantry.from_dict({
        "staples": ["salt", "Olive Oil", "cumin", "chili powder"],
        "items": [{"item": "rice", "quantity": 1, "unit": "kg"}, {"item": "eggs", "quantity": 6, "unit": "count"}],
    })


@pytest.fixture
def sample_plan():
    return json.loads((ROOT / "samples" / "sample_plan.json").read_text(encoding="utf-8"))


@pytest.fixture
def sample_book():
    return PriceBook.load(ROOT / "samples" / "sample_prices.csv")
