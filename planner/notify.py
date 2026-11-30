"""ntfy.sh push notifications, reply polling, and Gmail SMTP email."""
from __future__ import annotations

import json
import smtplib
import sys
from email.message import EmailMessage
from pathlib import Path

import requests

from .settings import Env

MAX_MESSAGE = 3500  # ntfy limit is 4096 bytes; leave headroom


def publish(env: Env, title: str, message: str, *, click: str = "", actions: list[dict] | None = None,
            tags: list[str] | None = None, priority: int = 3) -> None:
    payload = {
        "topic": env.ntfy_topic,
        "title": title,
        "message": message.encode("utf-8")[:MAX_MESSAGE].decode("utf-8", "ignore"),
        "priority": priority,
    }
    if click:
        payload["click"] = click
    if actions:
        payload["actions"] = actions[:3]  # ntfy allows at most 3
    if tags:
        payload["tags"] = tags
    if not env.ntfy_topic:
        print("NTFY_TOPIC not set; would have pushed:\n" + json.dumps(payload, indent=2))
        return
    r = requests.post(env.ntfy_server, data=json.dumps(payload).encode("utf-8"), timeout=30)
    r.raise_for_status()


def approval_actions(env: Env, people: list[str], plan_id: str, revision: int) -> list[dict]:
    reply_url = f"{env.ntfy_server}/{env.ntfy_reply_topic}"
    actions = [
        {"action": "http", "label": f"Approve: {p}", "url": reply_url, "method": "POST",
         "body": f"approve|{p}|{plan_id}|r{revision}", "clear": True}
        for p in people
    ][:2]  # leave room for "Request change"
    actions.append({"action": "view", "label": "Request change", "url": reply_url})
    return actions


def poll_replies(env: Env, since: str) -> list[dict]:
    """Messages on the reply topic since `since` (a message id, unix timestamp, or 'all')."""
    if not env.ntfy_reply_topic:
        print("NTFY_REPLY_TOPIC not set; nothing to poll", file=sys.stderr)
        return []
    url = f"{env.ntfy_server}/{env.ntfy_reply_topic}/json"
    r = requests.get(url, params={"poll": "1", "since": since}, timeout=30)
    r.raise_for_status()
    out = []
    for line in r.text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if msg.get("event") == "message":
            out.append(msg)
    out.sort(key=lambda m: (m.get("time", 0), m.get("id", "")))
    return out


def send_email(env: Env, subject: str, body: str, attachment: Path | None = None) -> None:
    if not (env.gmail_address and env.gmail_app_password and env.email_to):
        print(f"Gmail settings missing; would have emailed {env.email_to or '(nobody)'}: {subject}")
        return
    msg = EmailMessage()
    msg["From"] = env.gmail_address
    msg["To"] = ", ".join(env.email_to)
    msg["Subject"] = subject
    msg.set_content(body)
    if attachment is not None:
        msg.add_attachment(attachment.read_bytes(), maintype="application", subtype="pdf",
                           filename=attachment.name)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
        s.login(env.gmail_address, env.gmail_app_password)
        s.send_message(msg)
