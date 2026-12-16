#!/usr/bin/env python3
"""PreToolUse guard for Claude Code's Agent tool: heavy-model subagent
launches need a stated reason.

Why: in Claude Code, a subagent launched without an explicit model inherits
the definition pin or the CLAUDE_CODE_SUBAGENT_MODEL default, but any call
can override that per invocation -- and an accidental (or habitual) Opus /
Fable override quietly multiplies cost. This hook makes the expensive
choice deliberate: a heavy launch must say why, in the request itself.

Behaviour:
- Only an explicit per-invocation `model` in the Agent tool call is gated.
  No model field means the definition pin or the settings default applies;
  those paths are governed by the definition files, not by this hook.
- Heavy = the model string names opus or fable, or is "inherit" (the
  parent session usually runs a heavy model, so inherit is heavy in
  effect).
- Subagent types you designate as heavy-by-design (their model is pinned
  in their agent definition) are exempt. Configure them with the
  SUBAGENT_GUARD_EXEMPT_TYPES environment variable (comma-separated) or
  an exempt_types.txt file next to this script (one name per line); the
  two sources are unioned. If the exempt configuration cannot be read,
  it falls back to "no exemptions" rather than failing.
- Any other heavy launch must carry a reason line in the prompt or
  description: a line starting with "Opus reason:" or "Fable reason:"
  followed by the reason itself on the same line. Without it the launch
  is denied (exit 2) before it runs, with a message telling the caller
  what to add. The reason's content is not judged -- the gate exists to
  make the expensive choice explicit and visible, not to grade it.
- Fail-open by design: this is a cost-discipline gate, not a security
  gate. Any error inside the hook allows the call, so a bug here can
  never wedge a session. (This covers the hook's own errors only: if the
  script file itself is missing or cannot be executed, Claude Code
  handles that before the hook runs.) Decisions the gate logs are heavy
  launches allowed by a reason line and all denies; exempt launches are
  not logged. The log is subagent_model_guard.log.jsonl beside this
  script.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
LOG = BASE / "subagent_model_guard.log.jsonl"

REASON_RE = re.compile(r"(?im)^[ \t]*(opus|fable)[ \t]+reason[ \t]*[:\uff1a][ \t]*\S")


def exempt_types() -> set:
    names = set()
    env = os.environ.get("SUBAGENT_GUARD_EXEMPT_TYPES", "")
    names.update(n.strip() for n in env.split(",") if n.strip())
    try:
        txt = (BASE / "exempt_types.txt").read_text(encoding="utf-8-sig")
        for line in txt.splitlines():
            name = line.strip()
            if name and not name.startswith("#"):
                names.add(name)
    except Exception:
        pass
    return names


def log(entry: dict) -> None:
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def is_heavy(model: str) -> bool:
    m = model.strip().lower()
    return m == "inherit" or "opus" in m or "fable" in m


def read_payload():
    # The payload is expected to be UTF-8 JSON. Read the bytes and try
    # UTF-8 first rather than trusting the locale's encoding for stdin: on
    # a non-UTF-8 locale (cp932, cp1252, ... on Windows) a UTF-8 prompt with
    # non-ASCII text can fail to decode (it depends on the bytes), and
    # fail-open would then allow that launch without a word and without a
    # log line.
    # Bytes that are not valid UTF-8 are decoded the way stdin's own text
    # layer would decode them (the locale's encoding), so JSON written in
    # the locale's encoding is still judged. If that fails too, the error
    # propagates and main() fails open as before.
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        return json.loads(sys.stdin.read())
    raw = stream.read()
    try:
        return json.loads(raw)
    except UnicodeDecodeError:
        text = raw.decode(getattr(sys.stdin, "encoding", None) or "utf-8",
                          getattr(sys.stdin, "errors", None) or "strict")
    return json.loads(text)


def main() -> int:
    try:
        data = read_payload()
        tool_input = data.get("tool_input") or {}
        model = tool_input.get("model")
        if not isinstance(model, str) or not model.strip():
            return 0  # no explicit model: default / definition pin governs
        if not is_heavy(model):
            return 0
        subagent_type = tool_input.get("subagent_type") or ""
        if subagent_type in exempt_types():
            return 0
        text = "\n".join(str(tool_input.get(k) or "")
                         for k in ("prompt", "description"))
        meta = {"ts": datetime.now(timezone.utc).isoformat(),
                "model": model, "subagent_type": subagent_type}
        if REASON_RE.search(text):
            log({**meta, "verdict": "allow", "reason": "reason-line-present"})
            return 0
        log({**meta, "verdict": "deny", "reason": "missing-reason-line"})
        print("subagent-model-guard: heavy-model subagent launch blocked. "
              "Add a line 'Opus reason: <why this needs the heavy model>' "
              "(or 'Fable reason: ...') to the request, or run it on "
              "sonnet/haiku instead.", file=sys.stderr)
        return 2
    except Exception:
        return 0  # fail-open


if __name__ == "__main__":
    sys.exit(main())
