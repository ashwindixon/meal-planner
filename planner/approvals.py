"""Interpreting replies on the ntfy reply topic."""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Reply:
    kind: str          # "approve", "change" or "ignore"
    person: str = ""
    text: str = ""
    reason: str = ""


def _match_person(name: str, people: list[str]) -> str | None:
    n = name.strip().lower()
    for p in people:
        if p.lower() == n:
            return p
    return None


def parse(text: str, people: list[str], plan_id: str, revision: int) -> Reply:
    t = (text or "").strip()
    if not t:
        return Reply("ignore", reason="empty")

    # Button: approve|<person>|<plan_id>|r<rev>
    if t.lower().startswith("approve|"):
        parts = t.split("|")
        if len(parts) != 4:
            return Reply("ignore", reason=f"malformed approval {t!r}")
        _, name, pid, rev = parts
        person = _match_person(name, people)
        if person is None:
            return Reply("ignore", reason=f"unknown person {name!r}")
        if pid != plan_id or rev.strip().lower() != f"r{revision}":
            return Reply("ignore", reason=f"stale approval for {pid} {rev}")
        return Reply("approve", person=person)

    # Typed: "approve <name>" (also "approved", optional punctuation)
    m = re.fullmatch(r"approved?\s*[:,-]?\s*(.+?)[.!]*", t, re.I)
    if m:
        person = _match_person(m.group(1), people)
        if person:
            return Reply("approve", person=person)

    # Anything else is a change request. Allow an optional "change:" prefix.
    body = re.sub(r"^(request\s+)?change[s]?\s*[:\-]\s*", "", t, flags=re.I).strip()
    return Reply("change", text=body or t)


@dataclass
class Outcome:
    approvals: list[str]
    changes: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)


def apply(messages: list[dict], approvals: list[str], people: list[str], plan_id: str,
          revision: int) -> Outcome:
    """Fold a batch of reply messages into the current approvals.

    Once a change request appears, later typed approvals in the same batch are
    dropped: they refer to a plan that is about to be replaced.
    """
    out = Outcome(approvals=list(approvals))
    for msg in messages:
        r = parse(msg.get("message", ""), people, plan_id, revision)
        if r.kind == "change":
            out.changes.append(r.text)
        elif r.kind == "approve":
            if out.changes:
                out.ignored.append(f"approval by {r.person} after a change request")
            elif r.person not in out.approvals:
                out.approvals.append(r.person)
        else:
            out.ignored.append(r.reason)
    if out.changes:
        out.approvals = []
    return out


def all_approved(approvals: list[str], people: list[str]) -> bool:
    return set(people) <= set(approvals)
