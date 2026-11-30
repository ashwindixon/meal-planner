"""python -m planner {generate,check,refresh-prices,render-sample}"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import sys
import time
from pathlib import Path

from . import approvals, grocery, mealplan, notify, prices, report, settings
from .pricebook import PriceBook

MAX_SEEN_IDS = 200
MAX_REGEN_ATTEMPTS = 3


# ---------------------------------------------------------------- state

def load_state() -> dict:
    if settings.STATE_FILE.exists():
        return json.loads(settings.STATE_FILE.read_text(encoding="utf-8"))
    return {}


def save_state(state: dict) -> None:
    settings.STATE_DIR.mkdir(parents=True, exist_ok=True)
    settings.STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def next_monday(today: dt.date | None = None) -> dt.date:
    today = today or dt.date.today()
    return today + dt.timedelta(days=(7 - today.weekday()) % 7 or 7)


def plan_dir(plan_id: str) -> Path:
    return settings.PLANS_DIR / plan_id


def rel(path: Path) -> str:
    return path.resolve().relative_to(settings.ROOT.resolve()).as_posix()


# ---------------------------------------------------------------- building a revision

def build_revision(plan_id: str, revision: int, feedback: list[str], previous_plan: dict | None) -> dict:
    """Generate, price, save and render one revision. Returns info for state/notification."""
    env = settings.load_env()
    prefs = settings.load_preferences()
    pantry = settings.load_pantry()
    book = PriceBook.load()

    plan, warnings = mealplan.generate(prefs, pantry, book.item_names(), plan_id, model=env.claude_model,
                                       feedback=feedback, previous_plan=previous_plan)

    missing = grocery.unpriced_needs(plan, prefs, pantry, book)
    if missing:
        print(f"looking up prices for {len(missing)} new item(s)")
        if prices.lookup(missing, prefs, book, model=env.claude_model):
            book.save()

    groc = grocery.build(plan, prefs, pantry, book)
    d = plan_dir(plan_id)
    d.mkdir(parents=True, exist_ok=True)
    json_path = d / f"plan-r{revision}.json"
    json_path.write_text(json.dumps({
        "plan_id": plan_id, "revision": revision, "feedback": feedback, "warnings": warnings,
        "plan": plan, "grocery": groc.to_dict(),
    }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    pdf_path = report.render(plan, groc, prefs, d / f"plan-r{revision}.pdf", plan_id=plan_id,
                             revision=revision, warnings=warnings, feedback=feedback)
    return {"plan": plan, "grocery": groc, "pdf": pdf_path, "json": json_path, "prefs": prefs, "env": env}


def push_draft(info: dict, plan_id: str, revision: int) -> None:
    env, prefs, groc = info["env"], info["prefs"], info["grocery"]
    msg = (f"{info['plan'].get('summary', '')}\n\n"
           f"Estimated {report.money(groc.total)} vs target {report.money(groc.weekly_budget)}")
    if groc.unpriced:
        msg += f" ({len(groc.unpriced)} item(s) unpriced)"
    msg += "\nTap to open the PDF. Approve below, or request a change."
    notify.publish(env, f"Meal plan for week of {plan_id} (r{revision})", msg,
                   click=env.pdf_url(rel(info["pdf"])),
                   actions=notify.approval_actions(env, prefs.people, plan_id, revision),
                   tags=["fork_and_knife"])


def new_state(plan_id: str, revision: int, info: dict, feedback: list[str], prev: dict | None) -> dict:
    return {
        "plan_id": plan_id,
        "revision": revision,
        "status": "awaiting_approval",
        "approvals": [],
        "feedback": feedback,
        "pdf": rel(info["pdf"]),
        "plan_json": rel(info["json"]),
        "estimated_total": info["grocery"].total,
        "weekly_budget": round(info["grocery"].weekly_budget, 2),
        "created_at": int(time.time()) if prev is None else prev.get("created_at", int(time.time())),
        "revised_at": int(time.time()),
        "last_message_id": (prev or {}).get("last_message_id"),
        "seen_ids": (prev or {}).get("seen_ids", []),
    }


# ---------------------------------------------------------------- commands

def cmd_generate(args) -> int:
    state = load_state()
    plan_id = args.week or next_monday().isoformat()
    # Skip if this week's plan already exists (final or awaiting approval), so a duplicate trigger
    # (GitHub schedule + cron-job.org) can't replace a plan that is being reviewed.
    if state.get("plan_id") == plan_id and not args.force:
        print(f"plan {plan_id} already exists (r{state.get('revision')}, {state.get('status')}); "
              "use --force (the 'force' checkbox in Actions) to regenerate")
        return 0
    info = build_revision(plan_id, 1, [], None)
    state = new_state(plan_id, 1, info, [], None)
    # Replies sent before this plan existed must not count.
    state["last_message_id"] = None
    state["seen_ids"] = []
    save_state(state)
    push_draft(info, plan_id, 1)
    print(f"generated {state['pdf']} (est. {report.money(info['grocery'].total)})")
    return 0


def cmd_check(args) -> int:
    state = load_state()
    if state.get("status") != "awaiting_approval":
        print(f"nothing awaiting approval (status: {state.get('status', 'none')})")
        return 0
    env = settings.load_env()
    prefs = settings.load_preferences()
    plan_id, revision = state["plan_id"], state["revision"]

    since = state.get("last_message_id") or str(state["created_at"])
    seen = set(state.get("seen_ids", []))
    msgs = [m for m in notify.poll_replies(env, since)
            if m.get("id") not in seen and m.get("time", 0) >= state["created_at"]]
    pending = state.get("pending_changes", [])
    if not msgs and not pending:
        print("no new replies")
        return 0
    if msgs:
        state["last_message_id"] = msgs[-1]["id"]
        state["seen_ids"] = (state.get("seen_ids", []) + [m["id"] for m in msgs])[-MAX_SEEN_IDS:]

    outcome = approvals.apply(msgs, state.get("approvals", []), prefs.people, plan_id, revision)
    for why in outcome.ignored:
        print(f"ignored reply: {why}")

    changes = pending + outcome.changes
    if changes:
        # Persist the requests before the (slow, fallible) regeneration so they survive a failure
        # and are retried on the next check, up to MAX_REGEN_ATTEMPTS times.
        state["pending_changes"] = changes
        state["regen_attempts"] = state.get("regen_attempts", 0) + 1
        state["approvals"] = []
        if state["regen_attempts"] > MAX_REGEN_ATTEMPTS:
            state["pending_changes"], state["regen_attempts"] = [], 0
            save_state(state)
            notify.publish(env, "Meal plan change failed",
                           f"Gave up after {MAX_REGEN_ATTEMPTS} tries. Dropped request(s): {'; '.join(changes)}",
                           tags=["warning"], priority=4)
            return 1
        save_state(state)
        feedback = state.get("feedback", []) + changes
        prev_plan = json.loads((settings.ROOT / state["plan_json"]).read_text(encoding="utf-8"))["plan"]
        info = build_revision(plan_id, revision + 1, feedback, prev_plan)
        state = new_state(plan_id, revision + 1, info, feedback, state)
        save_state(state)
        push_draft(info, plan_id, revision + 1)
        print(f"regenerated as r{revision + 1} with {len(changes)} change request(s)")
        return 0

    state["approvals"] = outcome.approvals
    if approvals.all_approved(outcome.approvals, prefs.people):
        pdf = settings.ROOT / state["pdf"]
        notify.send_email(
            env, f"Meal plan for week of {plan_id} (final)",
            f"Approved by {', '.join(outcome.approvals)}.\n\n"
            f"Estimated groceries: {report.money(state['estimated_total'])} "
            f"(weekly target {report.money(state['weekly_budget'])}).\n\n"
            f"PDF attached; also at {env.pdf_url(state['pdf'])}\n", pdf)
        state["status"] = "final"
        state["finalized_at"] = int(time.time())
        save_state(state)
        notify.publish(env, f"Meal plan for {plan_id} is final", "Everyone approved. The PDF has been emailed.",
                       click=env.pdf_url(state["pdf"]), tags=["white_check_mark"])
        print("plan is final; emailed")
    else:
        save_state(state)
        waiting = [p for p in prefs.people if p not in outcome.approvals]
        print(f"approved by {outcome.approvals or 'nobody'}; waiting on {waiting}")
    return 0


def cmd_refresh_prices(args) -> int:
    env = settings.load_env()
    prefs = settings.load_preferences()
    book = PriceBook.load()
    n = prices.refresh(prefs, book, limit=args.limit, model=env.claude_model)
    if n:
        book.save()
    print(f"refreshed {n} price rows")
    return 0


def cmd_render_sample(args) -> int:
    prefs = settings.load_preferences()
    pantry = settings.load_pantry()
    book = PriceBook.load(settings.SAMPLES_DIR / "sample_prices.csv")
    plan = json.loads((settings.SAMPLES_DIR / "sample_plan.json").read_text(encoding="utf-8"))
    # The sample has its own fixed slots; don't fail just because preferences.yaml uses different ones.
    sample_slots = list(dict.fromkeys(m["slot"] for d in plan["days"] for m in d["meals"]))
    prefs = dataclasses.replace(prefs, meal_slots=sample_slots)
    errors, warnings = mealplan.validate(plan, prefs)
    if errors:
        print("sample plan is invalid:\n" + "\n".join(errors), file=sys.stderr)
        return 1
    groc = grocery.build(plan, prefs, pantry, book)
    out = Path(args.out) if args.out else settings.SAMPLES_DIR / "sample.pdf"
    report.render(plan, groc, prefs, out, plan_id=next_monday().isoformat(), revision=1, warnings=warnings)
    print(f"wrote {out} (est. {report.money(groc.total)} vs {report.money(groc.weekly_budget)})")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="planner")
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate", help="draft next week's plan and push it for approval")
    g.add_argument("--week", help="Monday date (YYYY-MM-DD); default next Monday")
    g.add_argument("--force", action="store_true", help="regenerate even if the plan is already final")
    sub.add_parser("check", help="read replies; regenerate, record approvals, or finalise")
    r = sub.add_parser("refresh-prices", help="refresh the oldest prices in the price book")
    r.add_argument("--limit", type=int, default=prices.REFRESH_CAP)
    s = sub.add_parser("render-sample", help="render samples/sample_plan.json to a PDF (no Claude)")
    s.add_argument("--out")
    args = p.parse_args(argv)

    handlers = {"generate": cmd_generate, "check": cmd_check, "refresh-prices": cmd_refresh_prices,
                "render-sample": cmd_render_sample}
    try:
        return handlers[args.cmd](args)
    except Exception as e:
        if args.cmd in ("generate", "check"):
            try:
                notify.publish(settings.load_env(), f"Meal planner {args.cmd} failed",
                               f"{type(e).__name__}: {e}"[:1000], tags=["warning"], priority=4)
            except Exception as push_err:  # never hide the original error
                print(f"could not push failure notice: {push_err}", file=sys.stderr)
        raise


if __name__ == "__main__":
    sys.exit(main())
