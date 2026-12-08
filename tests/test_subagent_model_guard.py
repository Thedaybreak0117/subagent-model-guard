#!/usr/bin/env python3
"""Tests for subagent_model_guard.py.

Run: python3 tests/test_subagent_model_guard.py
Each case feeds a PreToolUse payload on stdin and checks the exit code:
0 = allow, 2 = deny. The guard's log file is redirected to a temp dir by
copying the script there, so the real log is never touched.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "subagent_model_guard.py"


def run(payload, env_extra=None, raw=None, files=None):
    with tempfile.TemporaryDirectory() as td:
        script = Path(td) / "subagent_model_guard.py"
        shutil.copy(SRC, script)
        for name, content in (files or {}).items():
            (Path(td) / name).write_text(content, encoding="utf-8")
        env = dict(os.environ)
        env.pop("SUBAGENT_GUARD_EXEMPT_TYPES", None)
        if env_extra:
            env.update(env_extra)
        data = raw if raw is not None else json.dumps(payload)
        p = subprocess.run([sys.executable, str(script)], input=data,
                           capture_output=True, text=True, env=env)
        return p.returncode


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
]


def main():
    failed = 0
    for name, pl, env_extra, raw, files, want in CASES:
        got = run(pl, env_extra, raw, files)
        ok = got == want
        failed += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'}: {name} (exit {got}, want {want})")
    print(f"\n{len(CASES) - failed}/{len(CASES)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
