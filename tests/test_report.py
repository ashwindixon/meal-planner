from planner import grocery, report


def test_clean_handles_unicode():
    assert report.clean("“Café” – 425°F … ½ cup → 🍳") == '"Café" - 425°F ... ½ cup -> ?'
    report.clean("anything").encode("latin-1")


def test_render_sample_pdf(tmp_path, sample_plan, prefs, pantry, sample_book):
    g = grocery.build(sample_plan, prefs, pantry, sample_book)
    out = report.render(sample_plan, g, prefs, tmp_path / "plan-r1.pdf", plan_id="2026-12-07", revision=1,
                        warnings=["a warning with ✓ unicode"], feedback=["less spicy — please"])
    data = out.read_bytes()
    assert data.startswith(b"%PDF")
    assert len(data) > 5000
    assert b"google.com/search" in data  # photo links


def test_render_with_per_person_lunch(tmp_path, sample_plan, prefs, pantry, sample_book):
    day = sample_plan["days"][1]
    day["meals"] = [m for m in day["meals"] if m["slot"] != "lunch"] + [
        {"slot": "lunch", "for": ["Alex"], "recipe_id": "chicken-burrito-bowls", "note": "at home"},
        {"slot": "lunch", "for": ["Sam"], "recipe_id": "beef-stir-fry", "note": "lunch box"},
    ]
    g = grocery.build(sample_plan, prefs, pantry, sample_book)
    out = report.render(sample_plan, g, prefs, tmp_path / "p.pdf", plan_id="2026-12-07", revision=1)
    from pypdf import PdfReader
    text = PdfReader(str(out)).pages[0].extract_text()
    assert "Alex: Chicken Burrito Bowls" in text and "Sam: Beef & Broccoli Stir Fry" in text


def test_render_with_extra_snack_slot(tmp_path, sample_plan, prefs, pantry, sample_book):
    sample_plan["days"][2]["meals"].append({"slot": "snack", "recipe_id": "overnight-oats", "note": "requested"})
    g = grocery.build(sample_plan, prefs, pantry, sample_book)
    out = report.render(sample_plan, g, prefs, tmp_path / "p.pdf", plan_id="2026-12-07", revision=2)
    assert out.read_bytes().startswith(b"%PDF")
