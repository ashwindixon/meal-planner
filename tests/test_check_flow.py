"""End-to-end `check` state machine with ntfy, email and Claude mocked out."""
import json

import pytest

from planner import __main__ as cli
from planner import grocery, notify, settings


@pytest.fixture
def env(tmp_path, monkeypatch, prefs, sample_plan):
    monkeypatch.setattr(settings, "ROOT", tmp_path)
    monkeypatch.setattr(settings, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(settings, "STATE_FILE", tmp_path / "state" / "state.json")
    monkeypatch.setattr(settings, "PLANS_DIR", tmp_path / "plans")
    monkeypatch.setattr(settings, "load_preferences", lambda: prefs)

    sent = {"push": [], "email": [], "replies": [], "builds": []}
    monkeypatch.setattr(notify, "publish", lambda env, title, msg, **kw: sent["push"].append((title, kw)))
    monkeypatch.setattr(notify, "send_email", lambda env, subj, body, att=None: sent["email"].append(subj))
    monkeypatch.setattr(notify, "poll_replies", lambda env, since: [m for m in sent["replies"]])

    def fake_build(plan_id, revision, feedback, previous):
        sent["builds"].append((revision, list(feedback)))
        d = tmp_path / "plans" / plan_id
        d.mkdir(parents=True, exist_ok=True)
        (d / f"plan-r{revision}.json").write_text(json.dumps({"plan": sample_plan}))
        (d / f"plan-r{revision}.pdf").write_bytes(b"%PDF fake")
        g = grocery.GroceryList([], prefs.weekly_budget, [], [])
        return {"plan": sample_plan, "grocery": g, "pdf": d / f"plan-r{revision}.pdf",
                "json": d / f"plan-r{revision}.json", "prefs": prefs, "env": settings.load_env()}

    monkeypatch.setattr(cli, "build_revision", fake_build)
    return sent


def reply(i, text):
    return {"id": f"m{i}", "time": 2_000_000_000 + i, "event": "message", "message": text}


def state():
    return json.loads(settings.STATE_FILE.read_text())


def test_full_flow(env, monkeypatch):
    monkeypatch.setattr(cli.time, "time", lambda: 2_000_000_000)
    cli.main(["generate", "--week", "2026-12-07"])
    assert state()["revision"] == 1 and state()["status"] == "awaiting_approval"
    assert env["push"][-1][1]["actions"][0]["body"] == "approve|Alex|2026-12-07|r1"

    # Alex approves r1, then Sam asks for a change -> r2, approvals cleared
    env["replies"] = [reply(1, "approve|Alex|2026-12-07|r1"), reply(2, "no fish please")]
    cli.main(["check"])
    s = state()
    assert s["revision"] == 2 and s["approvals"] == [] and s["feedback"] == ["no fish please"]
    assert env["builds"][-1] == (2, ["no fish please"])

    # Same messages again (ntfy re-sends) must not trigger anything
    cli.main(["check"])
    assert len(env["builds"]) == 2

    # Stale r1 button press is ignored; r2 approvals finalise
    env["replies"] += [reply(3, "approve|Sam|2026-12-07|r1")]
    cli.main(["check"])
    assert state()["approvals"] == []
    env["replies"] += [reply(4, "approve|Sam|2026-12-07|r2"), reply(5, "approve alex")]
    cli.main(["check"])
    assert state()["status"] == "final"
    assert env["email"] == ["Meal plan for week of 2026-12-07 (final)"]
    assert "final" in env["push"][-1][0]

    # Once final, check does nothing
    env["replies"] += [reply(6, "change everything")]
    cli.main(["check"])
    assert len(env["builds"]) == 2


def test_generate_skips_existing_week_unless_forced(env, monkeypatch):
    monkeypatch.setattr(cli.time, "time", lambda: 2_000_000_000)
    cli.main(["generate", "--week", "2026-12-07"])
    env["replies"] = [reply(1, "more soup")]
    cli.main(["check"])
    assert state()["revision"] == 2

    cli.main(["generate", "--week", "2026-12-07"])     # duplicate trigger: plan under review is kept
    assert state()["revision"] == 2 and len(env["builds"]) == 2

    cli.main(["generate", "--week", "2026-12-07", "--force"])
    s = state()
    assert s["revision"] == 1 and s["feedback"] == [] and s["status"] == "awaiting_approval"
    assert len(env["builds"]) == 3

    cli.main(["generate", "--week", "2026-12-14"])     # next week is unaffected
    assert state()["plan_id"] == "2026-12-14"


def test_failed_regeneration_keeps_request_for_retry(env, monkeypatch):
    monkeypatch.setattr(cli.time, "time", lambda: 2_000_000_000)
    cli.main(["generate", "--week", "2026-12-07"])
    good_build = cli.build_revision

    def boom(*a, **kw):
        raise RuntimeError("claude down")

    monkeypatch.setattr(cli, "build_revision", boom)
    env["replies"] = [reply(1, "more veg")]
    with pytest.raises(RuntimeError):
        cli.main(["check"])
    assert state()["pending_changes"] == ["more veg"]
    assert "failed" in env["push"][-1][0]

    monkeypatch.setattr(cli, "build_revision", good_build)
    cli.main(["check"])  # no new messages, but the pending change is retried
    s = state()
    assert s["revision"] == 2 and s["feedback"] == ["more veg"] and "pending_changes" not in s
