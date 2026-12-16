# subagent-model-guard

A tiny [Claude Code](https://code.claude.com/) `PreToolUse` hook that makes
heavy-model subagent launches deliberate: if an Agent call explicitly asks
for a top-tier model (Opus or Fable), it must carry a one-line reason —
otherwise the launch is blocked before it runs.

```text
subagent-model-guard: heavy-model subagent launch blocked.
Add a line 'Opus reason: <why this needs the heavy model>'
(or 'Fable reason: ...') to the request, or run it on sonnet/haiku instead.
```

## Why

Claude Code resolves a subagent's model in this order: per-invocation
`model` → the agent definition's pin → `CLAUDE_CODE_SUBAGENT_MODEL` → the
parent model. The first step is the leaky one: any single call can override
your defaults with the most expensive model in the catalogue, and nothing
asks why. Top-tier models carry the highest per-token prices and are often
overkill for routine extraction, formatting, and search work — the point is
not to ban them, but to make each use a decision someone wrote down.

This hook closes exactly that gap. It does not touch launches that leave
the model unset (your pins and defaults keep governing those), and it does
not touch light models. It only asks the heavy, explicit ones to justify
themselves — in writing, in the request, where the reason stays visible.

## How it works

- The hook reads the `PreToolUse` payload for the `Agent` tool on stdin
  as JSON. It tries UTF-8 first, whatever the locale's encoding is, and
  falls back to the locale's encoding only when the bytes are not valid
  UTF-8. (Which encoding Claude Code uses for the payload on a non-UTF-8
  Windows locale has not been verified on a real machine; the fallback
  covers both.)
- No explicit `model`, or a non-heavy model → allow (exit 0).
- Heavy = the model string names `opus` or `fable`. The hook also treats
  `inherit` and full model IDs (e.g. `claude-opus-…`) as heavy; current
  Claude Code passes only a model alias on Agent calls, so those two
  checks are defensive, in case another client or a future version
  passes them.
- A heavy launch is allowed when the prompt or description contains a
  reason line: `Opus reason: <the reason>` or `Fable reason: <the
  reason>`, with the reason itself on the same line.
- Subagent types whose heavy model is their design (pinned in their agent
  definition) can be exempted — see Configuration.
- Anything else heavy is denied (exit 2) with the message above.
- Fail-open by design: this is a cost-discipline gate, not a security
  gate. If the hook's own code errors, the call is allowed, so a bug here
  can never wedge a session. (If the script file itself is missing or
  cannot be executed, Claude Code handles that before the hook runs —
  keep the installed path correct.)
- Heavy launches allowed by a reason line, and all denies, are appended
  to `subagent_model_guard.log.jsonl` next to the script. Exempt
  launches are not logged. The log grows slowly (one small line per
  decision, no prompt text) and is safe to truncate.

## Install

1. Copy `subagent_model_guard.py` somewhere stable, e.g.
   `~/.claude/hooks/subagent_model_guard.py`, and make it executable.
2. Register it in `~/.claude/settings.json` as a `PreToolUse` hook for the
   `Agent` tool (see `settings.example.json`):

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Agent",
        "hooks": [
          {
            "type": "command",
            "command": "python3 ~/.claude/hooks/subagent_model_guard.py",
            "timeout": 10
          }
        ]
      }
    ]
  }
}
```

3. Done. The next explicit `model: "opus"` launch without a reason line
   will be blocked.

## Configuration

Exempt subagent types (agents whose definition already pins a heavy model
on purpose) can be listed in either of two ways — the two sources are
unioned:

- Environment variable, comma-separated:
  `SUBAGENT_GUARD_EXEMPT_TYPES=my-judge,my-architect`
- A file `exempt_types.txt` next to the script, one name per line
  (`#` comments allowed). See `exempt_types.example.txt`. Keep your real
  `exempt_types.txt` out of version control (the shipped `.gitignore`
  already excludes it): it names your local agents.

If the exempt configuration cannot be read, the hook falls back to "no
exemptions" rather than failing. No other configuration exists. The heavy
set and the reason-line format are fixed, deliberately: a gate with too
many knobs stops being a gate.

On Windows, if `python3` is not on your PATH, call the interpreter you
have (e.g. `py -3`) in the hook command instead.

## Tests

```sh
python3 tests/test_subagent_model_guard.py
```

Thirty-one cases: heavy with/without a reason, an empty reason, a reason
split across lines, a full-width colon, exempt types via the environment
variable and via `exempt_types.txt`, light models, unset model, `inherit`
both ways (defensive), malformed input (fail-open), and full model IDs
(defensive); UTF-8 prompts with non-ASCII text when the guard's stdin
uses a non-UTF-8 locale encoding (cp932, cp1252, ascii); payloads written
in the locale's own encoding instead of UTF-8 (cp932, cp1252), and bytes
that are unreadable either way (fail-open); and what is written to the
log (denies and reason-line allows only, never prompt text).

## Verified environment

- v0.1.0: verified with Claude Code 2.1.332 and Python 3.12.3 (tests 13/13 passed).

## Notes and limits

- The guard sees only the per-invocation `model` field. It does not audit
  agent definition files or `CLAUDE_CODE_SUBAGENT_MODEL`; review those
  separately (a periodic diff of your agent definitions is a good habit).
- The reason's content is not judged. The gate makes the expensive choice
  explicit and visible in the request; it does not grade whether the
  reason is good.
- If you want per-invocation model choices ignored entirely rather than
  justified, Claude Code has the blunter built-in for that:
  `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` forces every subagent onto
  `CLAUDE_CODE_SUBAGENT_MODEL`. This hook is for setups that want heavy
  models available — with a written reason.

## Credits

The design was inspired by a published write-up of the same idea by
@sora_biz on X:
https://x.com/sora_biz/status/2129861501284737498
This implementation is an independent reimplementation fitted to a
working environment, then generalised for release.

## License

MIT — see `LICENSE`.

---

## 日本語の概要

Claude Code のサブエージェント起動を監視する小さな `PreToolUse` フック
です。Agent 呼び出しで Opus / Fable を明示指定したら、依頼文の中に
`Opus reason: ...` のような理由の一行がない限り、起動前に止めます
（`inherit` や完全なモデル ID への判定も防御的に入っています）。モデル
未指定の起動（定義ファイルのピンや既定値に任せる経路）や軽いモデルには
触りません。「重いモデルを使うなら、理由を書いてから」というコスト規律
のための門で、フック自体のエラーでは常に通す fail-open 設計です。重い
モデルが設計そのもののエージェント種別は、環境変数か
`exempt_types.txt` で免除できます。
