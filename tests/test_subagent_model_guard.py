#!/usr/bin/env python3
"""Tests for subagent_model_guard.py.

Run: python3 tests/test_subagent_model_guard.py
Each case feeds a PreToolUse payload on stdin and checks the exit code:
0 = allow, 2 = deny. The guard's log file is redirected to a temp dir by
copying the script there, so the real log is never touched.

The payload travels as UTF-8 bytes unless a case names a payload encoding.
UTF-8 is what Claude Code is expected to send; that has not been checked on
a real Windows machine, so a third table sends the payload in the locale's
own encoding instead. Cases that name a stdin encoding run the guard with
that encoding as its locale default for stdin (PYTHONIOENCODING), which
stands in for a non-UTF-8 Windows locale. A last table checks what gets
logged.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "subagent_model_guard.py"


LOG_NAME = "subagent_model_guard.log.jsonl"


def run_full(payload, env_extra=None, raw=None, files=None,
             stdin_encoding=None, payload_encoding="utf-8"):
    """Run the guard once; return (exit code, parsed log entries, raw log)."""
    with tempfile.TemporaryDirectory() as td:
        script = Path(td) / "subagent_model_guard.py"
        shutil.copy(SRC, script)
        for name, content in (files or {}).items():
            (Path(td) / name).write_text(content, encoding="utf-8")
        env = dict(os.environ)
        env.pop("SUBAGENT_GUARD_EXEMPT_TYPES", None)
        env.pop("PYTHONUTF8", None)
        env.pop("PYTHONIOENCODING", None)
        if stdin_encoding:
            env["PYTHONIOENCODING"] = stdin_encoding
        if env_extra:
            env.update(env_extra)
        data = raw if raw is not None else json.dumps(payload,
                                                      ensure_ascii=False)
        p = subprocess.run([sys.executable, str(script)],
                           input=data.encode(payload_encoding),
                           capture_output=True, env=env)
        log_path = Path(td) / LOG_NAME
        log_text = (log_path.read_text(encoding="utf-8")
                    if log_path.exists() else "")
        entries = [json.loads(line) for line in log_text.splitlines()]
        return p.returncode, entries, log_text


def run(payload, env_extra=None, raw=None, files=None, stdin_encoding=None,
        payload_encoding="utf-8"):
    return run_full(payload, env_extra, raw, files, stdin_encoding,
                    payload_encoding)[0]


def payload(model=None, subagent_type="", prompt="", description=""):
    ti = {"subagent_type": subagent_type, "prompt": prompt,
          "description": description}
    if model is not None:
        ti["model"] = model
    return {"tool_input": ti}


CASES = [
    ("explicit opus, no reason -> deny",
     payload(model="opus", prompt="do the work"), None, None, None, 2),
    ("explicit opus, reason line -> allow",
     payload(model="opus", prompt="Opus reason: cross-cutting design\nwork"),
     None, None, None, 0),
    ("explicit fable, reason line -> allow",
     payload(model="fable", description="Fable reason: final judgement"),
     None, None, None, 0),
    ("exempt subagent type via env var -> allow",
     payload(model="opus", subagent_type="my-judge", prompt="work"),
     {"SUBAGENT_GUARD_EXEMPT_TYPES": "my-judge,my-architect"}, None, None, 0),
    ("sonnet -> allow",
     payload(model="sonnet", prompt="work"), None, None, None, 0),
    ("no explicit model -> allow",
     payload(prompt="work"), None, None, None, 0),
    ("inherit, no reason -> deny (defensive: alias-only per current docs)",
     payload(model="inherit", prompt="work"), None, None, None, 2),
    ("inherit, with reason -> allow (defensive)",
     payload(model="inherit", prompt="Opus reason: needs parent context"),
     None, None, None, 0),
    ("malformed input -> allow (fail-open)",
     None, None, "{not json", None, 0),
    ("full opus model id, no reason -> deny (defensive)",
     payload(model="claude-opus-4-5-20251101", prompt="work"),
     None, None, None, 2),
    ("empty reason after the colon -> deny",
     payload(model="opus", prompt="Opus reason:"), None, None, None, 2),
    ("reason split across lines -> deny",
     payload(model="opus", prompt="Opus\nreason: split"), None, None, None, 2),
    ("exempt subagent type via exempt_types.txt -> allow",
     payload(model="opus", subagent_type="my-judge", prompt="work"),
     None, None,
     {"exempt_types.txt": "# comment\n\n  # indented comment\nmy-judge\n"},
     0),
    ("full-width colon in the reason line -> allow",
     payload(model="opus", prompt="Opus reason\uff1a\u8a2d\u8a08\u306e\u78ba\u8a8d"),
     None, None, None, 0),
    ("top-level JSON is not an object -> allow (fail-open)",
     None, None, "[]", None, 0),
]

# (name, payload, stdin encoding of the guard process, want)
# The prompts are non-ASCII on purpose: decoded with the wrong encoding
# they are invalid input, and fail-open would then allow the launch.
NON_ASCII_PROMPT = "\u65e5\u672c\u8a9e\u306e\u4f9d\u982c\u3067\u3059\u3002\n\u96c6\u8a08\u3057\u3066\u3002"
ENCODING_CASES = [
    ("non-ASCII prompt, cp932 stdin locale, no reason -> deny",
     payload(model="opus", prompt=NON_ASCII_PROMPT), "cp932", 2),
    ("non-ASCII prompt, cp1252 stdin locale, no reason -> deny",
     payload(model="opus", prompt=NON_ASCII_PROMPT), "cp1252", 2),
    ("non-ASCII prompt, ascii stdin locale, no reason -> deny",
     payload(model="fable", prompt=NON_ASCII_PROMPT), "ascii", 2),
    ("non-ASCII reason line, cp932 stdin locale -> allow",
     payload(model="opus",
             prompt="Opus reason: \u8a2d\u8a08\u306e\u6a2a\u65ad\u30ec\u30d3\u30e5\u30fc\n" + NON_ASCII_PROMPT),
     "cp932", 0),
    ("non-ASCII prompt, cp932 stdin locale, sonnet -> allow",
     payload(model="sonnet", prompt=NON_ASCII_PROMPT), "cp932", 0),
]

# (name, payload, payload encoding, stdin encoding of the guard process, want)
# The opposite direction: the JSON itself is written in the locale's
# encoding. Those bytes are not valid UTF-8, so the guard falls back to the
# locale's encoding. Bytes it cannot read either way stay fail-open.
LATIN_PROMPT = "caf\u00e9 r\u00e9sum\u00e9 summary"
LOCALE_ENCODED_CASES = [
    ("cp932-encoded payload, cp932 stdin locale, no reason -> deny",
     payload(model="opus", prompt=NON_ASCII_PROMPT), "cp932", "cp932", 2),
    ("cp1252-encoded payload, cp1252 stdin locale, no reason -> deny",
     payload(model="opus", prompt=LATIN_PROMPT), "cp1252", "cp1252", 2),
    ("cp932-encoded payload, ascii stdin locale -> allow (fail-open)",
     payload(model="opus", prompt=NON_ASCII_PROMPT), "cp932", "ascii", 0),
]

SECRET = "prompt-text-that-must-not-be-logged"
LOG_KEYS = {"ts", "model", "subagent_type", "verdict", "reason"}


def log_checks():
    """Yield (name, ok, detail) for what the guard writes to its log."""
    rc, entries, text = run_full(
        payload(model="opus", subagent_type="worker", prompt=SECRET))
    yield ("deny is logged once, without prompt text",
           rc == 2 and len(entries) == 1
           and set(entries[0]) == LOG_KEYS
           and entries[0]["verdict"] == "deny"
           and entries[0]["reason"] == "missing-reason-line"
           and entries[0]["model"] == "opus"
           and entries[0]["subagent_type"] == "worker"
           and SECRET not in text,
           f"exit {rc}, log {entries}")

    rc, entries, text = run_full(
        payload(model="fable", prompt=f"Fable reason: {SECRET}\nwork"))
    yield ("allow by reason line is logged once, without the reason text",
           rc == 0 and len(entries) == 1
           and set(entries[0]) == LOG_KEYS
           and entries[0]["verdict"] == "allow"
           and entries[0]["reason"] == "reason-line-present"
           and SECRET not in text,
           f"exit {rc}, log {entries}")

    rc, entries, text = run_full(
        payload(model="opus", prompt="Opus reason: \u8a2d\u8a08\u306e\u78ba\u8a8d\n" + NON_ASCII_PROMPT),
        stdin_encoding="cp932")
    yield ("allow by a non-ASCII reason line is logged on a cp932 stdin locale",
           rc == 0 and len(entries) == 1 and entries[0]["verdict"] == "allow",
           f"exit {rc}, log {entries}")

    rc, entries, text = run_full(
        payload(model="opus", subagent_type="worker", prompt=NON_ASCII_PROMPT),
        stdin_encoding="cp932", payload_encoding="cp932")
    yield ("deny of a cp932-encoded payload is logged once on a cp932 stdin locale",
           rc == 2 and len(entries) == 1
           and set(entries[0]) == LOG_KEYS
           and entries[0]["verdict"] == "deny"
           and entries[0]["reason"] == "missing-reason-line"
           and entries[0]["model"] == "opus"
           and entries[0]["subagent_type"] == "worker",
           f"exit {rc}, log {entries}")

    rc, entries, text = run_full(
        payload(model="opus", prompt="Opus reason\uff1a\u8a2d\u8a08\u306e\u78ba\u8a8d\n" + NON_ASCII_PROMPT),
        stdin_encoding="cp932", payload_encoding="cp932")
    yield ("allow by a full-width-colon reason line in a cp932-encoded payload is logged",
           rc == 0 and len(entries) == 1
           and set(entries[0]) == LOG_KEYS
           and entries[0]["verdict"] == "allow"
           and entries[0]["reason"] == "reason-line-present",
           f"exit {rc}, log {entries}")

    rc, entries, text = run_full(
        payload(model="opus", subagent_type="my-judge", prompt="work"),
        env_extra={"SUBAGENT_GUARD_EXEMPT_TYPES": "my-judge"})
    yield ("exempt launch is not logged",
           rc == 0 and text == "", f"exit {rc}, log {entries}")

    rc, entries, text = run_full(payload(model="sonnet", prompt="work"))
    yield ("light model is not logged",
           rc == 0 and text == "", f"exit {rc}, log {entries}")

    rc, entries, text = run_full(payload(prompt="work"))
    yield ("unset model is not logged",
           rc == 0 and text == "", f"exit {rc}, log {entries}")


def main():
    failed = 0
    total = 0
    for name, pl, env_extra, raw, files, want in CASES:
        got = run(pl, env_extra, raw, files)
        ok = got == want
        total += 1
        failed += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'}: {name} (exit {got}, want {want})")
    for name, pl, stdin_encoding, want in ENCODING_CASES:
        got = run(pl, stdin_encoding=stdin_encoding)
        ok = got == want
        total += 1
        failed += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'}: {name} (exit {got}, want {want})")
    for name, pl, payload_encoding, stdin_encoding, want in LOCALE_ENCODED_CASES:
        got = run(pl, stdin_encoding=stdin_encoding,
                  payload_encoding=payload_encoding)
        ok = got == want
        total += 1
        failed += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'}: {name} (exit {got}, want {want})")
    for name, ok, detail in log_checks():
        total += 1
        failed += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'}: {name} ({detail})")
    print(f"\n{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
