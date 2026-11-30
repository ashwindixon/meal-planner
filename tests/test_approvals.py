from planner import approvals

PEOPLE = ["Alex", "Sam"]


def p(text, plan_id="2026-12-07", rev=2):
    return approvals.parse(text, PEOPLE, plan_id, rev)


def test_button_approval_current_revision():
    r = p("approve|Alex|2026-12-07|r2")
    assert (r.kind, r.person) == ("approve", "Alex")


def test_button_approval_stale_revision_or_plan_ignored():
    assert p("approve|Alex|2026-12-07|r1").kind == "ignore"
    assert p("approve|Alex|2026-11-30|r2").kind == "ignore"


def test_button_unknown_person_or_malformed_ignored():
    assert p("approve|Bob|2026-12-07|r2").kind == "ignore"
    assert p("approve|Alex|2026-12-07").kind == "ignore"


def test_typed_approval_case_insensitive():
    for text in ("approve sam", "Approve Sam", "approved: SAM!", "  approve  Sam. "):
        r = p(text)
        assert (r.kind, r.person) == ("approve", "Sam"), text


def test_typed_approval_unknown_name_becomes_change():
    r = p("approve the salmon idea but swap Tuesday")
    assert r.kind == "change"


def test_change_requests():
    assert p("No mushrooms please").text == "No mushrooms please"
    assert p("change: swap Thursday for tacos").text == "swap Thursday for tacos"
    assert p("   ").kind == "ignore"


def msgs(*texts):
    return [{"id": str(i), "time": i, "message": t} for i, t in enumerate(texts)]


def test_apply_collects_approvals_without_duplicates():
    out = approvals.apply(msgs("approve|Alex|2026-12-07|r2", "approve alex"), [], PEOPLE, "2026-12-07", 2)
    assert out.approvals == ["Alex"] and not out.changes
    assert not approvals.all_approved(out.approvals, PEOPLE)
    out = approvals.apply(msgs("approve|Sam|2026-12-07|r2"), out.approvals, PEOPLE, "2026-12-07", 2)
    assert approvals.all_approved(out.approvals, PEOPLE)


def test_apply_change_clears_approvals_and_drops_later_approvals():
    out = approvals.apply(msgs("approve|Alex|2026-12-07|r2", "more veg", "approve sam"),
                          ["Sam"], PEOPLE, "2026-12-07", 2)
    assert out.changes == ["more veg"]
    assert out.approvals == []
    assert any("after a change" in i for i in out.ignored)
