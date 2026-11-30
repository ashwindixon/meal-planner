"""PDF rendering with fpdf2 core fonts (latin-1 only, so all text is cleaned first)."""
from __future__ import annotations

import datetime as dt
import unicodedata
from pathlib import Path
from urllib.parse import quote_plus

from fpdf import FPDF
from fpdf.fonts import FontFace

from . import units
from .grocery import UNPRICED, GroceryList
from .mealplan import DAYS
from .settings import Preferences

_REPLACEMENTS = {
    "‘": "'", "’": "'", "‚": "'", "“": '"', "”": '"', "„": '"',
    "–": "-", "—": "-", "−": "-", "…": "...", "•": "-", " ": " ",
    "⅓": "1/3", "⅔": "2/3", "⅛": "1/8", " ": " ", " ": " ",
    "→": "->", "≤": "<=", "≥": ">=", "≈": "~", "×": "x",
}


def clean(text) -> str:
    """Make any text safe for latin-1 core fonts."""
    s = str(text if text is not None else "")
    for k, v in _REPLACEMENTS.items():
        s = s.replace(k, v)
    out = []
    for ch in s:
        try:
            ch.encode("latin-1")
            out.append(ch)
        except UnicodeEncodeError:
            decomposed = unicodedata.normalize("NFKD", ch).encode("latin-1", "ignore").decode("latin-1")
            out.append(decomposed or "?")
    return "".join(out)


def image_link(name: str) -> str:
    return f"https://www.google.com/search?tbm=isch&q={quote_plus(name + ' recipe')}"


def money(v: float) -> str:
    return f"${v:,.2f}"


class _PDF(FPDF):
    title_text = ""

    def header(self):
        if self.page_no() > 1:
            self.set_font("Helvetica", "I", 8)
            self.set_text_color(120)
            self.cell(0, 6, clean(self.title_text), align="R", new_x="LMARGIN", new_y="NEXT")
            self.set_text_color(0)

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(120)
        self.cell(0, 6, f"Page {self.page_no()}/{{nb}}", align="C")
        self.set_text_color(0)

    def h1(self, text):
        self.set_font("Helvetica", "B", 18)
        self.multi_cell(0, 9, clean(text), new_x="LMARGIN", new_y="NEXT")
        self.ln(1)

    def h2(self, text):
        self.ln(3)
        self.set_font("Helvetica", "B", 14)
        self.set_fill_color(235, 242, 235)
        self.cell(0, 8, clean(text), fill=True, new_x="LMARGIN", new_y="NEXT")
        self.ln(2)

    def h3(self, text):
        self.set_font("Helvetica", "B", 11)
        self.multi_cell(0, 6, clean(text), new_x="LMARGIN", new_y="NEXT")

    def para(self, text, size=10, style=""):
        self.set_font("Helvetica", style, size)
        self.multi_cell(0, 5, clean(text), new_x="LMARGIN", new_y="NEXT")

    def bullet(self, text, size=10, indent=4):
        self.set_font("Helvetica", "", size)
        self.set_x(self.l_margin + indent)
        self.multi_cell(0, 5, clean("- " + text), new_x="LMARGIN", new_y="NEXT")


def render(plan: dict, grocery: GroceryList, prefs: Preferences, out_path: Path, *,
           plan_id: str, revision: int, warnings: list[str] | None = None,
           feedback: list[str] | None = None) -> Path:
    recipes = {r["id"]: r for r in plan.get("recipes", [])}
    pdf = _PDF(format="Letter")
    pdf.title_text = f"Meal plan - week of {plan_id} - revision {revision}"
    pdf.set_title(clean(pdf.title_text))
    pdf.set_auto_page_break(True, margin=15)
    pdf.add_page()

    # --- Overview
    pdf.h1(f"Meal plan: week of {_pretty_date(plan_id)}")
    pdf.para(f"Revision {revision}  |  For {', '.join(prefs.people)}  |  Generated {dt.date.today().isoformat()}",
             size=9, style="I")
    pdf.ln(2)
    pdf.para(plan.get("summary", ""))

    pdf.h2("Budget")
    total, target = grocery.total, grocery.weekly_budget
    status = "UNDER" if total <= target else "OVER"
    pdf.para(f"Estimated groceries: {money(total)}   Weekly target: {money(target)} "
             f"(monthly {money(prefs.monthly_budget)} x 12 / 52)   -> {status} by {money(abs(target - total))}",
             style="B")
    for store, amt in grocery.store_totals().items():
        pdf.bullet(f"{store}: {money(amt)}")
    if grocery.unpriced:
        pdf.para(f"{len(grocery.unpriced)} item(s) have no price yet and are not in the total.", size=9, style="I")

    if feedback:
        pdf.h2("Changes requested")
        for f in feedback:
            pdf.bullet(f)
    if warnings:
        pdf.h2("Notes from validation")
        for w in warnings:
            pdf.bullet(w, size=9)

    # --- Week grid
    pdf.h2("The week")
    slots = list(prefs.meal_slots)
    for day in plan.get("days", []):  # extra slots (e.g. snack) after the regular ones, in first-seen order
        for m in day.get("meals", []):
            s = str(m.get("slot", ""))
            if s and s.lower() not in {x.lower() for x in slots}:
                slots.append(s)
    width = pdf.epw
    day_w = 24
    slot_w = (width - day_w) / len(slots)
    pdf.set_font("Helvetica", "", 8)
    with pdf.table(col_widths=(day_w, *[slot_w] * len(slots)), text_align="LEFT", line_height=4.5,
                   headings_style=FontFace(emphasis="BOLD", fill_color=(220, 230, 220))) as table:
        row = table.row()
        row.cell("Day")
        for s in slots:
            row.cell(clean(s.title()))
        for i, day in enumerate(plan.get("days", [])):
            row = table.row()
            row.cell(clean(DAYS[i].title() if i < 7 else day.get("day", "")))
            by_slot: dict[str, list[dict]] = {}
            for m in day.get("meals", []):
                by_slot.setdefault(str(m.get("slot", "")).lower(), []).append(m)
            for s in slots:
                parts = []
                for m in by_slot.get(s.lower(), []):
                    r = recipes.get(m.get("recipe_id"))
                    text = r["name"] if r else "-"
                    if m.get("for"):  # per-person meal
                        text = f"{', '.join(m['for'])}: {text}"
                    if m.get("note"):
                        text += f" ({m['note']})"
                    parts.append(text)
                row.cell(clean("\n".join(parts)))

    # --- Prep plan
    if plan.get("prep_plan"):
        pdf.h2("Prep plan")
        for step in plan["prep_plan"]:
            pdf.bullet(step)

    # --- Grocery list
    pdf.add_page()
    pdf.h2(f"Grocery list  ({money(grocery.total)})")
    if grocery.skipped_staples:
        pdf.para("Staples skipped: " + ", ".join(grocery.skipped_staples), size=8, style="I")
    if grocery.from_pantry:
        pdf.para("Covered by pantry: " + ", ".join(grocery.from_pantry), size=8, style="I")
    totals = grocery.store_totals()
    for store, lines in grocery.by_store(prefs.stores).items():
        pdf.ln(2)
        label = store if store == UNPRICED else f"{store}  ({money(totals.get(store, 0))})"
        pdf.h3(label)
        pdf.set_font("Helvetica", "", 9)
        with pdf.table(col_widths=(60, 25, 45, 20, 20), text_align=("LEFT", "RIGHT", "LEFT", "RIGHT", "RIGHT"),
                       line_height=5, headings_style=FontFace(emphasis="BOLD", fill_color=(235, 235, 235))) as t:
            h = t.row()
            for c in ("Item", "Need", "Buy", "Each", "Cost"):
                h.cell(c)
            for l in lines:
                r = t.row()
                r.cell(clean(l.item))
                r.cell(clean(units.fmt_qty(l.need, l.unit)))
                if l.cost is None:
                    r.cell("price unknown")
                    r.cell("")
                    r.cell("")
                else:
                    r.cell(clean(f"{l.packages} x {units.fmt_qty(l.package_qty, l.unit)}"))
                    r.cell(money(l.unit_price))
                    r.cell(money(l.cost))

    # --- Recipes
    for r in plan.get("recipes", []):
        pdf.add_page()
        pdf.h1(r.get("name", r["id"]))
        pdf.set_font("Helvetica", "", 9)
        pdf.cell(0, 5, clean(f"Serves {r.get('servings')}  |  Prep {r.get('prep_minutes')} min  |  "
                             f"Cook {r.get('cook_minutes')} min"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(30, 80, 200)
        pdf.set_font("Helvetica", "U", 9)
        pdf.cell(0, 5, "Photos (Google Images)", link=image_link(r.get("name", "")), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0)
        pdf.h3("Ingredients")
        for ing in r.get("ingredients", []):
            pdf.bullet(ing.get("display") or f"{ing['quantity']} {ing['unit']} {ing['item']}")
        pdf.ln(1)
        pdf.h3("Steps")
        for n, step in enumerate(r.get("steps", []), 1):
            pdf.set_font("Helvetica", "", 10)
            pdf.multi_cell(0, 5, clean(f"{n}. {step}"), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(0.5)
        if r.get("storage"):
            pdf.ln(1)
            pdf.h3("Storage")
            pdf.para(r["storage"])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(out_path))
    return out_path


def _pretty_date(plan_id: str) -> str:
    try:
        return dt.date.fromisoformat(plan_id).strftime("%a %b %d, %Y").replace(" 0", " ")
    except ValueError:
        return plan_id
