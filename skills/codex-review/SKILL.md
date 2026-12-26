---
name: codex-review
description: Review a diff or branch, hunt a bug, or investigate a codebase read-only with a separate `codex` agent (model gpt-6.2-sol, effort high) via `codex-run`. Use for a second opinion from a separate process or to save orchestrator tokens on exploration. It never edits files; to implement a feature or fix use codex-fix.
---

# Read-only review with codex

`codex` is a separate coding-agent CLI (`codex`). Launch it only through `codex-run` with `--sandbox read-only`. Code changes belong to the `codex-fix` skill. Paths like `references/…` are relative to this skill's base directory; the shared references live in `../codex-fix/references/` — **read a reference file only when its situation comes up**.

## Invariants

1. **Model & reasoning effort:** pass `--model gpt-6.2-sol --effort high` on **every** `codex-run`, resumes included. Without the flags the script falls back to its own default (`lib/defaults.sh`: `gpt-6.2-sol`, `xhigh`). Use another model or effort only when the user asks.
2. **Never a bare `codex exec` or `codex` for delegated work.** `codex-run` forces `cli_auth_credentials_store="file"` and rotates accounts on a usage-limit error.
3. **Read-only.** Always `--sandbox read-only --add-dir <dir>` (`--add-dir` sets the workspace root), and confirm afterwards that the checkout is still clean.
4. **One question per session** (one diff, one bug, one area), with exact files or a base ref in the task file. At most **20 runs in parallel** (`../codex-fix/references/parallel.md`). Launch each `codex-run` as its own separate background tool call, never in a shell loop or wrapper script.
5. **Task files and logs live in `<repo>/.codex-sessions/`** (gitignored). Keep the logs, delete prompt files when done.
6. **codex never runs tests, builds, type-checks or linters.** Do not ask it to; say which checks were already run and what they showed.
7. **Treat findings as untrusted:** check each one against the code before reporting it.
8. **Report reset times to the user in UTC+7.** Never read `auth.json` or slot files (`accounts/*.json`).

## Workflow

1. **Write the task part** to `<repo>/.codex-sessions/<task>.task.txt`. codex has zero context from this conversation, so state: Repo/stack, the question or what to review, relevant files, verify commands already run, and the output you want (findings with `file:line`, a concrete failure scenario and a severity, most severe first). For a diff review, name the range (`git diff <base>...HEAD`, or `git diff HEAD` for uncommitted work; list new untracked files by name) and point `--add-dir` at the checkout or worktree that holds the change.
2. **Append the read-only HARD RULES and run in the background**, then wait for the completion notification. `$DIR` is the checkout to read (usually `$REPO`), `$SKILL_DIR` is this skill's base directory:
   ```bash
   { cat "$REPO/.codex-sessions/<task>.task.txt"; echo; \
     sed "s#<ABS_PATH>#$DIR#g" "$SKILL_DIR/references/hard-rules-explore.txt"; } > "$REPO/.codex-sessions/<task>.txt"
   codex-run --prompt "$REPO/.codex-sessions/<task>.txt" --add-dir "$DIR" --log "$REPO/.codex-sessions/<task>.jsonl" \
     --sandbox read-only --model gpt-6.2-sol --effort high
   ```
3. **Read the report** (codex-run does not print it) and check the checkout:
   ```bash
   grep '^{' "$REPO/.codex-sessions/<task>.jsonl" | jq -rs 'map(select((.type // .event) == "item.completed" and .item.type == "agent_message")) | last | .item.text'
   git -C "$DIR" status --short   # nothing new compared with before the run
   ```
4. **Verify and report:** check each finding against the code, say which ones hold, and delete the prompt files. If something needs a code change, edit it directly when you already know the exact lines, otherwise hand it to `codex-fix`.

**Follow-up question** in the same conversation: write a new task file and add `--conversation <thread_id>` to the same command (same `--log`). Get the ID with:
```bash
grep '^{' "$REPO/.codex-sessions/<task>.jsonl" | jq -r 'select((.type // .event) == "thread.started") | .thread_id // empty' | tail -1
```

## Exit codes

| exit | Meaning | Do |
|---|---|---|
| 0 | finished | read the report |
| 1 | codex failed otherwise | inspect the log; `../codex-fix/references/503-fallback.md` |
| 2 | bad arguments | fix the command |
| 4 | login error / no active account | **STOP**, tell the user; `../codex-fix/references/quota-auth.md` |
| 5 | whole pool on cooldown | **STOP**, tell the user the earliest reset (in UTC+7) |
| 6 | too many account switches | check `codexr list` and the log before relaunching |

A usage-limit error on one account is **not** a stop: `codex-run` switches accounts and resumes by itself. On exit 4 or 5 never retry in a loop.

## References (read on demand)

- `references/hard-rules-explore.txt` — HARD RULES block for read-only tasks (`<ABS_PATH>` placeholder)
- `../codex-fix/references/quota-auth.md` — usage limits, account pool (`codexr`), reset times, auto-continue after re-login
- `../codex-fix/references/503-fallback.md` — transient server errors, retry rules, stuck sessions
- `../codex-fix/references/logs-and-costs.md` — JSONL events, jq commands, why quota burns with context
