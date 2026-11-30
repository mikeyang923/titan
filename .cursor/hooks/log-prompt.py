#!/usr/bin/env python3
"""Append user prompts and final assistant responses to prompt-log.md.

Append-only. Failures are printed to stderr and, for a prompt submission,
returned as user_message so they show up in Cursor. Chat is not blocked.
"""

import fcntl
import json
import os
import sys
from datetime import datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_LOG_PATH = os.path.join(ROOT, "prompt-log.md")
HEADER = (
    "# Prompt log\n\n"
    "Each prompt sent in this project is appended here automatically.\n"
)


def emit(event, error=None):
    payload = {"continue": True}
    if error:
        print(f"prompt-log: {error}", file=sys.stderr, flush=True)
        if event == "beforeSubmitPrompt":
            payload["user_message"] = f"Prompt log failed: {error}"
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def entry_from_payload(data):
    event = data.get("hook_event_name")
    if event == "beforeSubmitPrompt":
        text = data.get("prompt")
        role = "user"
    elif event == "afterAgentResponse":
        text = data.get("text")
        role = "assistant"
    elif isinstance(data.get("prompt"), str):
        text = data.get("prompt")
        role = "user"
    else:
        return None
    if not isinstance(text, str) or not text.strip():
        return None
    return role, text


def append_entry(path, role, text):
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    block = f"\n## {stamp} — {role}\n\n{text.rstrip()}\n"
    with open(path, "a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0)
            if handle.read() == "":
                handle.write(HEADER)
            handle.write(block)
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def main():
    event = None
    raw = sys.stdin.read()
    try:
        data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError as exc:
        emit(None, f"invalid hook JSON: {exc}")
        return
    if not isinstance(data, dict):
        emit(None, "hook payload was not a JSON object")
        return
    event = data.get("hook_event_name")
    parsed = entry_from_payload(data)
    if parsed is None:
        emit(event)
        return
    path = os.environ.get("PROMPT_LOG_PATH", DEFAULT_LOG_PATH)
    try:
        append_entry(path, parsed[0], parsed[1])
    except OSError as exc:
        emit(event, f"could not write {path}: {exc}")
        return
    emit(event)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        emit(None, f"{type(exc).__name__}: {exc}")
        sys.exit(0)
