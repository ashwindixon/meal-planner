"""Paths, config files and environment."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import units

ROOT = Path(os.environ.get("PLANNER_ROOT") or Path(__file__).resolve().parent.parent)
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
STATE_DIR = ROOT / "state"
PLANS_DIR = ROOT / "plans"
SAMPLES_DIR = ROOT / "samples"

PRICES_CSV = DATA_DIR / "prices.csv"
STATE_FILE = STATE_DIR / "state.json"


def norm_name(name: str) -> str:
    """Canonical item key: lower case, single spaces."""
    return " ".join(str(name).strip().lower().split())


@dataclass
class Preferences:
    people: list[str]
    servings: int
    zip: str
    stores: list[str]
    monthly_budget: float
    meal_slots: list[str]
    schedule: dict[str, str] = field(default_factory=dict)
    diet: str = ""
    allergies: list[str] = field(default_factory=list)
    dislikes: list[str] = field(default_factory=list)
    likes: list[str] = field(default_factory=list)
    requests: list[str] = field(default_factory=list)  # standing free-text asks, e.g. "a dessert most nights"
    meal_prep_day: str = "sunday"
    max_weeknight_cook_minutes: int = 30

    @property
    def weekly_budget(self) -> float:
        return self.monthly_budget * 12 / 52

    @classmethod
    def from_dict(cls, d: dict) -> "Preferences":
        def as_list(v):
            if v is None:
                return []
            return [str(x) for x in v if x is not None] if isinstance(v, list) else [str(v)]

        people = as_list(d.get("people"))
        if not people:
            raise ValueError("preferences.yaml: 'people' must list at least one name")
        slots = as_list(d.get("meal_slots"))
        if not slots:
            raise ValueError("preferences.yaml: 'meal_slots' must not be empty")
        stores = as_list(d.get("stores"))
        if not stores:
            raise ValueError("preferences.yaml: 'stores' must not be empty")
        return cls(
            people=people,
            servings=int(d.get("servings") or len(people)),
            zip=str(d.get("zip", "")),
            stores=stores,
            monthly_budget=float(d.get("monthly_budget") or 0),
            meal_slots=slots,
            schedule={str(k).lower(): str(v) for k, v in (d.get("schedule") or {}).items()},
            diet=str(d.get("diet") or ""),
            allergies=as_list(d.get("allergies")),
            dislikes=as_list(d.get("dislikes")),
            likes=as_list(d.get("likes")),
            requests=[r.strip() for r in as_list(d.get("requests")) if r.strip()],
            meal_prep_day=str(d.get("meal_prep_day") or "sunday").lower(),
            max_weeknight_cook_minutes=int(d.get("max_weeknight_cook_minutes") or 30),
        )


@dataclass
class PantryItem:
    item: str
    quantity: float  # in base unit
    unit: str        # g, ml or count


@dataclass
class Pantry:
    staples: list[str]
    items: list[PantryItem]

    def staple_keys(self) -> set[str]:
        return {norm_name(s) for s in self.staples}

    @classmethod
    def from_dict(cls, d: dict) -> "Pantry":
        items = []
        for raw in d.get("items") or []:
            qty, unit = units.normalize(float(raw.get("quantity", 0)), raw.get("unit"))
            items.append(PantryItem(item=str(raw["item"]), quantity=qty, unit=unit))
        return cls(staples=[str(s) for s in d.get("staples") or []], items=items)


def _load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_preferences(path: Path | None = None) -> Preferences:
    return Preferences.from_dict(_load_yaml(path or CONFIG_DIR / "preferences.yaml"))


def load_pantry(path: Path | None = None) -> Pantry:
    return Pantry.from_dict(_load_yaml(path or CONFIG_DIR / "pantry.yaml"))


@dataclass
class Env:
    ntfy_server: str
    ntfy_topic: str
    ntfy_reply_topic: str
    gmail_address: str
    gmail_app_password: str
    email_to: list[str]
    claude_model: str
    github_server_url: str
    github_repository: str
    branch: str

    def pdf_url(self, rel_path: str) -> str:
        if not self.github_repository:
            return ""
        return f"{self.github_server_url}/{self.github_repository}/blob/{self.branch}/{rel_path}"


def load_env() -> Env:
    g = os.environ.get
    return Env(
        ntfy_server=(g("NTFY_SERVER") or "https://ntfy.sh").rstrip("/"),
        ntfy_topic=g("NTFY_TOPIC", ""),
        ntfy_reply_topic=g("NTFY_REPLY_TOPIC", ""),
        gmail_address=g("GMAIL_ADDRESS", ""),
        gmail_app_password=g("GMAIL_APP_PASSWORD", ""),
        email_to=[e.strip() for e in g("EMAIL_TO", "").split(",") if e.strip()],
        claude_model=g("CLAUDE_MODEL", ""),
        github_server_url=g("GITHUB_SERVER_URL", "https://github.com"),
        github_repository=g("GITHUB_REPOSITORY", ""),
        branch=g("GITHUB_REF_NAME") or "main",
    )
