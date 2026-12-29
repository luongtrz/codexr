#!/usr/bin/env python3
"""Scheduling tests for acct-reset-hook: an idle account's rolling reset must not postpone its test.

Runs the real script against a temp HOME, fake agyr/codexr wrappers and a fake systemctl. Never touches real
accounts, units or quota. Run: python3 auto5h/test_acct_reset_hook.py
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

HOOK = Path(__file__).resolve().parent / "acct-reset-hook"
H5 = 18000
T0 = 1_800_000_000

# A tiny "server": an account without a running window reports 100% and reset = now + 5h on every `list`.
FAKE_TOOL = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
tool = Path(sys.argv[0]).name
now = int(os.environ["ACCT_HOOK_NOW"])
root = Path(os.environ["FAKE_ROOT"])
server_file = root / f"{tool}.server.json"
server = json.loads(server_file.read_text())
with (root / "calls.log").open("a") as fh:
    fh.write(" ".join([tool, *sys.argv[1:]]) + "\n")
if sys.argv[1] == "test" and not os.environ.get("FAKE_TEST_NO_PIN"):
    for name in sys.argv[2:]:
        if server[name]["start"] + 18000 <= now:
            server[name]["start"] = now
    server_file.write_text(json.dumps(server))
home = Path(os.environ["AGY_HOME" if tool == "agyr" else "CODEX_HOME"])
state_file = home / "accounts/state.json"
state = json.loads(state_file.read_text())
keys = ("g5", "g5r", "gw", "gwr") if tool == "agyr" else ("p5", "r5", "pw", "rw")
for name, s in server.items():
    running = s["start"] + 18000 > now
    reset = (s["start"] if running else now) + 18000
    pct = s.get("pct", 100) if running else 100
    state["quota"][name] = dict(zip(keys, (pct, reset, 80, now + 400000)), at=now)
state_file.write_text(json.dumps(state))
'''

FAKE_SYSTEMCTL = r'''#!/usr/bin/env python3
import os, re, sys
from pathlib import Path
if "show" in sys.argv:
    conf = Path(os.environ["ACCT_HOOK_UNIT_DIR"]) / "acct-reset-hook.timer.d/next.conf"
    m = re.search(r"OnCalendar=(\d.*)", conf.read_text()) if conf.exists() else None
    print("ActiveState=" + ("active" if m else "inactive"))
    print("UnitFileState=" + ("enabled" if m else "disabled"))
    print("NextElapseUSecRealtime=" + (f"Tue {m.group(1)}" if m else ""))
'''


class HookTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.homes = {"agyr": self.root / "agy", "codexr": self.root / "codex"}
        for name, body in (("agyr", FAKE_TOOL), ("codexr", FAKE_TOOL), ("systemctl", FAKE_SYSTEMCTL)):
            path = self.root / name
            path.write_text(body)
            path.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("ACCT_HOOK_")}
        self.env.update(
            HOME=str(self.root),
            FAKE_ROOT=str(self.root),
            AGY_HOME=str(self.homes["agyr"]),
            CODEX_HOME=str(self.homes["codexr"]),
            ACCT_HOOK_AGYR_BIN=str(self.root / "agyr"),
            ACCT_HOOK_CODEXR_BIN=str(self.root / "codexr"),
            ACCT_HOOK_SYSTEMCTL=str(self.root / "systemctl"),
            ACCT_HOOK_CONFIG_DIR=str(self.root / "config"),
            ACCT_HOOK_STATE_DIR=str(self.root / "state"),
            ACCT_HOOK_UNIT_DIR=str(self.root / "units"),
            ACCT_HOOK_NOTIFY="never",
            ACCT_HOOK_USE_SCOPE="0",
            PYTHONDONTWRITEBYTECODE="1",
        )
        self.accounts("agyr", {})
        self.accounts("codexr", {})

    def accounts(self, tool, server, locked=()):
        """Create slots; server = {name: {"start": epoch the 5h window started, 0 = never, "pct": shown while running}}."""
        accts = self.homes[tool] / "accounts"
        accts.mkdir(parents=True, exist_ok=True)
        for name in server:
            (accts / (name + (".token" if tool == "agyr" else ".json"))).write_text("{}")
        (accts / "state.json").write_text(json.dumps({"quota": {}, "locked": {n: True for n in locked}}))
        (self.root / f"{tool}.server.json").write_text(json.dumps(server))

    def _exec(self, cmd, now, **extra):
        r = subprocess.run(cmd, env={**self.env, "ACCT_HOOK_NOW": str(now), **extra}, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def tool(self, tool, *args, now):
        """The user runs agyr/codexr by hand; not recorded as a hook call."""
        self._exec([str(self.root / tool), *args], now)
        (self.root / "calls.log").unlink()

    def hook(self, *args, now, **extra):
        self._exec([sys.executable, str(HOOK), *args], now, **extra)

    def next_run(self):
        text = (self.root / "units/acct-reset-hook.timer.d/next.conf").read_text()
        stamp = re.search(r"OnCalendar=(\d.*) UTC", text).group(1)
        return int(datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp())

    def sent_tests(self):
        log = self.root / "calls.log"
        return [ln for ln in log.read_text().splitlines() if " test " in ln] if log.exists() else []

    def test_list_right_after_reset_does_not_postpone(self):
        """2026-12-29 13:18: `agyr list` in the 90s grace moved the 13:19 run to 18:19 and nothing was tested."""
        self.accounts("agyr", {"a": {"start": T0 - H5, "pct": 40}, "lk": {"start": T0 - H5, "pct": 40}}, locked=["lk"])
        self.tool("agyr", "list", now=T0 - 600)
        self.hook("schedule", now=T0 - 600)
        self.assertEqual(self.next_run(), T0 + 90)

        self.tool("agyr", "list", now=T0 + 1)
        self.hook("schedule", now=T0 + 3)
        self.assertLessEqual(self.next_run(), T0 + 90)

        self.hook("run", now=self.next_run())
        self.assertEqual(self.sent_tests(), ["agyr test a lk"])
        self.assertGreater(self.next_run(), T0 + H5)

    def test_codexr_idle_account_is_due(self):
        self.accounts("codexr", {"idle": {"start": 0}, "used": {"start": T0 - 60, "pct": 92}})
        self.tool("codexr", "list", now=T0)
        self.hook("schedule", now=T0 + 2)
        self.assertLessEqual(self.next_run(), T0 + 60)
        self.hook("run", now=self.next_run())
        self.assertEqual(self.sent_tests(), ["codexr test idle"])

    def test_no_second_test_while_started_window_shows_100(self):
        self.accounts("agyr", {"a": {"start": 0}})
        self.tool("agyr", "list", now=T0)
        self.hook("run", now=T0 + 20)
        self.assertEqual(self.sent_tests(), ["agyr test a"])
        due = T0 + 20 + H5 + 90
        self.assertEqual(self.next_run(), due)
        for later in (30, 200, 2000, 9000):
            self.tool("agyr", "list", now=T0 + later)
            self.hook("schedule", now=T0 + later + 2)
            self.assertEqual(self.next_run(), due, f"list at +{later}s")
            self.hook("run", now=T0 + later + 4)
            self.assertEqual(self.sent_tests(), [], f"list at +{later}s")

    def test_window_started_by_hand_is_recognised_without_a_test(self):
        self.accounts("agyr", {"a": {"start": 0}})
        self.tool("agyr", "test", "a", now=T0)
        self.hook("schedule", now=T0 + 2)
        self.hook("run", now=self.next_run())
        self.assertEqual(self.sent_tests(), [])
        self.assertEqual(self.next_run(), T0 + H5 + 90)

    def test_ineffective_test_is_not_repeated_on_every_list(self):
        self.accounts("agyr", {"a": {"start": 0}})
        self.tool("agyr", "list", now=T0)
        self.hook("run", now=T0 + 20, FAKE_TEST_NO_PIN="1")
        self.assertEqual(self.sent_tests(), ["agyr test a"])
        self.tool("agyr", "list", now=T0 + 300)
        self.hook("run", now=T0 + 320)
        self.assertEqual(self.sent_tests(), [])
        self.assertEqual(self.next_run(), T0 + 20 + 1800)
        self.hook("run", now=self.next_run())
        self.assertEqual(self.sent_tests(), ["agyr test a"])

    def test_next_window_is_tested_again(self):
        self.accounts("agyr", {"a": {"start": 0}})
        self.tool("agyr", "list", now=T0)
        self.hook("run", now=T0 + 20)
        self.tool("agyr", "list", now=T0 + 20 + H5 + 5)
        self.hook("schedule", now=T0 + 20 + H5 + 7)
        self.hook("run", now=self.next_run())
        self.assertEqual(self.sent_tests(), ["agyr test a"])


if __name__ == "__main__":
    unittest.main()
