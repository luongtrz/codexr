# auto5h

Event-driven 5-hour window renewal hook shared by `agyr` and `codexr`.

Instead of polling every 60 seconds, `acct-reset-hook`:

1. Reads reset timestamps from `agyr` (`~/.gemini/antigravity-cli/accounts/state.json`) and `codexr` (`~/.codex/accounts/state.json`).
2. Schedules a one-shot `systemd --user` timer (`acct-reset-hook.timer`) `90s` (`ACCT_HOOK_GRACE`) after the next reset, clustering slots due within `5 minutes` (`ACCT_HOOK_BATCH_CLUSTER=300`) into a single wakeup.
3. Watches both `state.json` files with `acct-reset-hook-watch.path` (`PathChanged=`) and reconciles on user-manager start via `acct-reset-hook-startup.service` (`default.target`), so manual usage or account additions re-aim the timer with 0 tokens and no polling.
4. Refreshes quota via `list` (0 tokens) before running `agyr test` (Gemini only, never `-w`, including locked accounts) and `codexr test`, skipping active `< 100%` windows, cooldowns, and exhausted weekly windows, and applying exponential backoff on failures, stale post-test snapshots, or non-advancing resets.

### Idle accounts

An idle `codexr` account shows `100%` and a reset of "now + 5h" that moves on every `list`: its 5-hour window has not started. A window that just started looks the same in a single measurement but keeps its reset (`agyr` accounts have been seen in this state right after a reset, without a test). The hook therefore wakes up within seconds for any such account and refreshes it with `list`: if the reset stayed the same, it remembers the window and sends nothing; if the reset moved, it runs the test. Running `list` right after a reset no longer postpones the renewal by 5 hours. If a test does not start the window, it is not repeated for 30 minutes.

## Usage

Activate or manage from either `agyr` or `codexr`:

```bash
agyr auto5h              # install/enable systemd user units & arm timer (same as `on`)
agyr auto5h status       # show live timer, unit states, and per-account next action
agyr auto5h run --dry-run
agyr auto5h schedule     # recompute timer manually
agyr auto5h off          # stop & disable units
agyr auto5h uninstall    # disable and remove units + ~/.local/bin/acct-reset-hook
```

(`codexr auto5h ...` manages the same shared units and preserves each tool's configured home/binary path in `~/.config/acct-reset-hook/paths.json`.)

Logs live at `~/.local/state/acct-reset-hook/hook.log` (rotated at 2 MB).
On Linux, `Persistent=true` catches up automatically after sleep or reboot. Windows is not supported (no `systemd --user`).

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `ACCT_HOOK_GRACE` | `90` | Seconds to wait after a reset timestamp before firing |
| `ACCT_HOOK_BATCH_CLUSTER` | `300` | Cluster slots due within this many seconds of the earliest due slot |
| `ACCT_HOOK_REFRESH_TIMEOUT` | `60` | Timeout in seconds for pre-test `list` refresh |
| `ACCT_HOOK_TEST_TIMEOUT` | `180` | Timeout in seconds for `test` |
| `ACCT_HOOK_NOTIFY` | `always` | Desktop notification mode: `always`, `on-error`, or `never` |
| `ACCT_HOOK_USE_SCOPE` | `auto` | Contain child commands inside `systemd-run --user --scope` (`0` to disable) |
| `ACCT_HOOK_AGYR_BIN` | `~/.local/bin/agyr` | Override `agyr` wrapper path (does not collide with `AGY_BIN`) |
| `ACCT_HOOK_CODEXR_BIN` | `~/.local/bin/codexr` | Override `codexr` wrapper path (does not collide with `CODEXR_BIN`) |

## Tests

```bash
python3 -B auto5h/test_acct_reset_hook.py   # also part of: bash test/run.sh linux
```
