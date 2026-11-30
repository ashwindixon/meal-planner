"""Calls the Claude Code CLI (`claude -p`) and extracts JSON from its answer.

Authentication comes from CLAUDE_CODE_OAUTH_TOKEN (from `claude setup-token`
on the personal account). No API key is used.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess


class ClaudeError(RuntimeError):
    pass


def _claude_executable() -> str:
    exe = shutil.which("claude")
    if exe:
        return exe
    if os.environ.get("GITHUB_ACTIONS") == "true":
        # Installed lazily so the frequent `check` runs stay fast when nothing needs Claude.
        npm = shutil.which("npm") or "npm"
        subprocess.run([npm, "i", "-g", "@anthropic-ai/claude-code"], check=True)
        exe = shutil.which("claude")
        if exe:
            return exe
    raise ClaudeError("claude CLI not found on PATH")


def run(prompt: str, *, allowed_tools: list[str] | None = None, model: str | None = None,
        timeout: int = 1200) -> str:
    """Run `claude -p --output-format json` with the prompt on stdin; return the result text."""
    if os.environ.get("GITHUB_ACTIONS") != "true" and os.environ.get("PLANNER_ALLOW_LOCAL") != "1":
        # Guard against using whatever account the local `claude` CLI happens to be signed in to.
        raise ClaudeError("refusing to call claude outside GitHub Actions "
                          "(set PLANNER_ALLOW_LOCAL=1 on a machine signed in to the personal account)")
    cmd =[_claude_executable(), "-p", "--output-format", "json"]
    if model:
        cmd += ["--model", model]
    if allowed_tools:
        cmd += ["--allowedTools", ",".join(allowed_tools)]
    env = os.environ.copy()
    if env.get("CLAUDE_CODE_OAUTH_TOKEN"):
        # A token pasted into a secret with a line break or space breaks the auth header.
        env["CLAUDE_CODE_OAUTH_TOKEN"] = "".join(env["CLAUDE_CODE_OAUTH_TOKEN"].split())
    try:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                              timeout=timeout, env=env)
    except subprocess.TimeoutExpired as e:
        raise ClaudeError(f"claude timed out after {timeout}s") from e
    if proc.returncode != 0:
        raise ClaudeError(f"claude exited {proc.returncode}: {(proc.stderr or proc.stdout)[-2000:]}")
    try:
        envelope = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise ClaudeError(f"claude output was not JSON: {proc.stdout[:500]}") from e
    if envelope.get("is_error"):
        raise ClaudeError(f"claude reported an error: {str(envelope.get('result'))[:2000]}")
    return str(envelope.get("result") or "")


def extract_json(text: str):
    """Pull the first JSON object/array out of free text.

    Prefers ```json fenced blocks, then falls back to scanning for the first
    balanced {...} or [...] that parses.
    """
    import re

    for m in re.finditer(r"```(?:json)?\s*\n(.*?)```", text, re.S):
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    for start, ch in enumerate(text):
        if ch not in "{[":
            continue
        end = _balanced_end(text, start)
        if end is None:
            continue
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            continue
    raise ValueError("no JSON found in Claude response")


def _balanced_end(text: str, start: int) -> int | None:
    stack, in_str, esc = [], False, False
    pairs = {"{": "}", "[": "]"}
    for i in range(start, len(text)):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c in pairs:
            stack.append(pairs[c])
        elif c in "}]":
            if not stack or stack.pop() != c:
                return None
            if not stack:
                return i
    return None
