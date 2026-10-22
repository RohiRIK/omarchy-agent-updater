#!/usr/bin/env python3
"""Offline tests for backend.py.

Nothing here runs mise, git, pacman, notify-send or omarchy: every external
command is stubbed, so the suite is safe on a machine with no agents
installed and never reaches the network.

Run: python3 test/backend.test.py -v
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import backend  # noqa: E402


class Proc:
    """Small stand-in for subprocess.CompletedProcess."""

    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


def capture(fn, *args, **kwargs):
    """Call fn, capture its single JSON document and SystemExit code."""
    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            fn(*args, **kwargs)
            code = 0
        except SystemExit as exc:
            code = exc.code or 0
    text = buf.getvalue()
    return code, json.loads(text) if text.strip() else None


def run_cli(argv):
    with mock.patch.object(sys, "argv", ["backend.py", *argv]):
        return capture(backend.main)


class KnownAgentTests(unittest.TestCase):
    def test_every_agent_has_display_url_and_known_type(self):
        for name, meta in backend.KNOWN_AGENTS.items():
            with self.subTest(agent=name):
                self.assertTrue(meta["display"])
                self.assertTrue(meta["url"])
                self.assertIn(meta["type"], ("mise", "git", "system", "bin"))

    def test_names_are_unique_and_the_common_agents_are_present(self):
        for name in ("claude", "codex", "gemini", "opencode", "copilot", "crush"):
            self.assertIn(name, backend.KNOWN_AGENTS)
        self.assertEqual(len(backend.KNOWN_AGENTS),
                         len(set(backend.KNOWN_AGENTS)))


class MiseEnvTests(unittest.TestCase):
    def test_defaults_are_non_interactive_and_colourless(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            env = backend.mise_env()
        self.assertEqual(env["MISE_MINIMUM_RELEASE_AGE"], "0")
        self.assertEqual(env["MISE_YES"], "1")
        self.assertEqual(env["NO_COLOR"], "1")
        self.assertNotIn("MISE_FETCH_REMOTE_VERSIONS_CACHE", env)

    def test_refresh_disables_the_remote_version_cache(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            env = backend.mise_env(refresh=True)
        self.assertEqual(env["MISE_FETCH_REMOTE_VERSIONS_CACHE"], "0s")

    def test_an_explicit_release_age_is_respected(self):
        with mock.patch.dict(os.environ, {"MISE_MINIMUM_RELEASE_AGE": "7"}, clear=True):
            env = backend.mise_env()
        self.assertEqual(env["MISE_MINIMUM_RELEASE_AGE"], "7")


class DefaultAgentTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.file = Path(self._tmp.name) / "defaults/agent"

    def test_the_config_file_wins_over_the_command(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text(" claude \n")
        with mock.patch.object(backend, "DEFAULT_AGENT_FILE", self.file), \
                mock.patch.object(backend.subprocess, "run") as run:
            self.assertEqual(backend.get_default_agent(), "claude")
        run.assert_not_called()

    def test_an_empty_file_falls_back_to_omarchy(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text("\n")
        with mock.patch.object(backend, "DEFAULT_AGENT_FILE", self.file), \
                mock.patch.object(backend.subprocess, "run", return_value=Proc("codex\n")) as run:
            self.assertEqual(backend.get_default_agent(), "codex")
        self.assertEqual(run.call_args.args[0], ["omarchy-default-agent"])

    def test_a_missing_omarchy_command_falls_back_to_pi(self):
        with mock.patch.object(backend, "DEFAULT_AGENT_FILE", self.file), \
                mock.patch.object(backend.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(backend.get_default_agent(), "pi")

    def test_a_failing_command_falls_back_to_pi(self):
        with mock.patch.object(backend, "DEFAULT_AGENT_FILE", self.file), \
                mock.patch.object(backend.subprocess, "run", side_effect=RuntimeError("boom")):
            self.assertEqual(backend.get_default_agent(), "pi")

    def test_set_default_writes_a_clean_name_and_reports_it(self):
        with mock.patch.object(backend, "DEFAULT_AGENT_FILE", self.file), \
                mock.patch.object(backend, "notify") as notify:
            code, payload = capture(backend.set_default_agent_cmd, " Claude ")
        self.assertEqual(code, 0)
        self.assertEqual(self.file.read_text(), "claude\n")
        self.assertEqual(payload["defaultAgent"], "claude")
        self.assertEqual(payload["displayName"], "Claude Code")
        self.assertTrue(payload["ok"])
        notify.assert_called_once()

    def test_set_default_rejects_unknown_agents_without_writing(self):
        with mock.patch.object(backend, "DEFAULT_AGENT_FILE", self.file), \
                mock.patch.object(backend, "notify") as notify:
            code, payload = capture(backend.set_default_agent_cmd, "not-an-agent")
        self.assertEqual(code, 0)
        self.assertFalse(payload["ok"])
        self.assertIn("Unknown agent", payload["error"])
        self.assertFalse(self.file.exists())
        notify.assert_not_called()


class FixedDirMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)


class HermesTests(FixedDirMixin, unittest.TestCase):
    def fake_git(self, tag="v1.2.3+canary", behind="3", head="abcdef1234567890",
                 remote="1234567890abcdef"):
        def run(cmd, **kwargs):
            action = cmd[3]
            if action == "fetch":
                return Proc()
            if action == "rev-parse":
                return Proc(head + "\n" if cmd[4] == "HEAD" else remote + "\n")
            if action == "rev-list":
                return Proc(behind + "\n")
            if action == "describe":
                return Proc(tag + "\n")
            raise AssertionError(f"unexpected git command: {cmd}")

        return run

    def test_a_missing_checkout_is_not_reported(self):
        with mock.patch.object(backend, "HERMES_DIR", self.dir / "missing"), \
                mock.patch.object(backend.subprocess, "run") as run:
            self.assertIsNone(backend.check_hermes())
        run.assert_not_called()

    def test_a_behind_checkout_reports_the_commit_count(self):
        with mock.patch.object(backend, "HERMES_DIR", self.dir), \
                mock.patch.object(backend.subprocess, "run", side_effect=self.fake_git()) as run:
            info = backend.check_hermes(fetch=True)
        self.assertTrue(info["outdated"])
        self.assertEqual(info["behindCount"], 3)
        self.assertEqual(info["current"], "v1.2.3 (abcdef1)")
        self.assertEqual(info["latest"], "+3 commits (1234567)")
        self.assertEqual(info["type"], "git")
        self.assertIn("fetch", [call.args[0][3] for call in run.call_args_list])

    def test_a_current_checkout_shows_the_same_version_twice(self):
        with mock.patch.object(backend, "HERMES_DIR", self.dir), \
                mock.patch.object(backend.subprocess, "run", side_effect=self.fake_git(behind="0")):
            info = backend.check_hermes()
        self.assertFalse(info["outdated"])
        self.assertEqual(info["latest"], info["current"])
        self.assertEqual(info["behindCount"], 0)

    def test_a_broken_checkout_does_not_break_status(self):
        with mock.patch.object(backend, "HERMES_DIR", self.dir), \
                mock.patch.object(backend.subprocess, "run", side_effect=OSError("gone")):
            self.assertIsNone(backend.check_hermes())


class OpenclawTests(unittest.TestCase):
    def test_a_missing_binary_is_not_reported(self):
        with mock.patch.object(backend.shutil, "which", return_value=None):
            self.assertIsNone(backend.check_openclaw())

    def test_pacman_metadata_is_used_when_available(self):
        def run(cmd, **kwargs):
            if cmd == ["pacman", "-Q", "openclaw"]:
                return Proc("openclaw 1.2.3-1\n")
            raise AssertionError(f"unexpected command: {cmd}")

        with mock.patch.object(backend.shutil, "which", return_value="/usr/bin/openclaw"), \
                mock.patch.object(backend.subprocess, "run", side_effect=run):
            info = backend.check_openclaw()
        self.assertEqual(info["current"], "1.2.3-1")
        self.assertFalse(info["outdated"])
        self.assertEqual(info["type"], "system")

    def test_checkupdates_marks_a_newer_package_outdated(self):
        def run(cmd, **kwargs):
            if cmd == ["pacman", "-Q", "openclaw"]:
                return Proc("openclaw 1.2.3-1\n")
            if cmd == ["checkupdates", "--nocolor"]:
                return Proc("openclaw 1.2.3-1 -> 1.4.0-1\n")
            raise AssertionError(f"unexpected command: {cmd}")

        with mock.patch.object(backend.shutil, "which", return_value="/usr/bin/openclaw"), \
                mock.patch.object(backend.subprocess, "run", side_effect=run):
            info = backend.check_openclaw(check_remote=True)
        self.assertTrue(info["outdated"])
        self.assertEqual(info["current"], "1.2.3-1")
        self.assertEqual(info["latest"], "1.4.0-1")

    def test_a_non_pacman_install_falls_back_to_version_output(self):
        def run(cmd, **kwargs):
            if cmd == ["pacman", "-Q", "openclaw"]:
                return Proc("", "error: package 'openclaw' was not found\n", 1)
            if cmd == ["openclaw", "--version"]:
                return Proc("openclaw 0.9.0\n")
            raise AssertionError(f"unexpected command: {cmd}")

        with mock.patch.object(backend.shutil, "which", return_value="/usr/bin/openclaw"), \
                mock.patch.object(backend.subprocess, "run", side_effect=run):
            info = backend.check_openclaw()
        self.assertEqual(info["current"], "0.9.0")

    def test_failure_to_read_the_version_is_not_reported(self):
        with mock.patch.object(backend.shutil, "which", return_value="/usr/bin/openclaw"), \
                mock.patch.object(backend.subprocess, "run", side_effect=OSError("nope")):
            self.assertIsNone(backend.check_openclaw())


class AgyTests(unittest.TestCase):
    def test_a_missing_binary_is_not_reported(self):
        with mock.patch.object(backend.shutil, "which", return_value=None):
            self.assertIsNone(backend.check_agy())

    def test_a_binary_reports_its_version(self):
        with mock.patch.object(backend.shutil, "which", return_value="/usr/bin/agy"), \
                mock.patch.object(backend.subprocess, "run", return_value=Proc("1.0.0\n")):
            info = backend.check_agy()
        self.assertEqual(info["current"], "1.0.0")
        self.assertFalse(info["outdated"])
        self.assertEqual(info["type"], "bin")

    def test_a_binary_without_version_output_still_reports(self):
        with mock.patch.object(backend.shutil, "which", return_value="/usr/bin/agy"), \
                mock.patch.object(backend.subprocess, "run", return_value=Proc("")):
            info = backend.check_agy()
        self.assertEqual(info["current"], "installed")


class StatusTests(unittest.TestCase):
    def installed(self):
        return {
            "claude": [{"version": "2.0.0", "requested_version": "2",
                        "installed": True, "active": True}],
            "codex": [
                {"version": "0.9.0", "requested_version": "latest",
                 "installed": True, "active": True},
                {"version": "0.8.0", "requested_version": "latest",
                 "installed": True, "active": False},
            ],
            "gemini": [{"version": "1.2.3", "installed": True, "active": True}],
            "not-an-agent": [{"version": "9.9.9", "installed": True, "active": True}],
        }

    def fake_mise_json(self, args, refresh=False, timeout=60):
        if args[:2] == ["ls", "--json"]:
            return self.installed()
        if args[0] == "outdated":
            return {
                "claude": {
                    "current": "2.0.0",
                    "latest": "2.1.0",
                    "release_url": "https://example.test/claude",
                }
            }
        raise AssertionError(f"unexpected mise call: {args}")

    def status(self, default="claude", args=None):
        with mock.patch.object(backend, "get_default_agent", return_value=default), \
                mock.patch.object(backend, "mise_json", side_effect=self.fake_mise_json), \
                mock.patch.object(backend, "check_hermes", return_value=None), \
                mock.patch.object(backend, "check_openclaw", return_value=None), \
                mock.patch.object(backend, "check_agy", return_value=None), \
                mock.patch.object(backend, "read_last_run", return_value=None), \
                mock.patch.object(backend, "is_locked", return_value=False):
            return capture(backend.cmd_status, args or [])[1]

    def test_only_known_installed_agents_are_listed(self):
        payload = self.status()
        self.assertEqual([row["name"] for row in payload["agents"]],
                         ["claude", "codex", "gemini"])

    def test_outdated_agents_sort_first_and_carry_their_release_url(self):
        payload = self.status()
        rows = {row["name"]: row for row in payload["agents"]}
        self.assertEqual(payload["agents"][0]["name"], "claude")
        self.assertTrue(rows["claude"]["outdated"])
        self.assertEqual(rows["claude"]["latest"], "2.1.0")
        self.assertEqual(rows["claude"]["releaseUrl"], "https://example.test/claude")
        self.assertEqual(payload["outdatedCount"], 1)

    def test_current_agents_use_the_known_release_url(self):
        rows = {row["name"]: row for row in self.status()["agents"]}
        self.assertEqual(rows["codex"]["releaseUrl"], backend.KNOWN_AGENTS["codex"]["url"])

    def test_the_active_version_and_install_count_are_reported(self):
        rows = {row["name"]: row for row in self.status()["agents"]}
        self.assertEqual(rows["codex"]["current"], "0.9.0")
        self.assertEqual(rows["codex"]["installedCount"], 2)
        self.assertEqual(rows["claude"]["installedCount"], 1)

    def test_the_agents_filter_limits_the_report(self):
        payload = self.status(args=["--agents", "codex"])
        self.assertEqual([row["name"] for row in payload["agents"]], ["codex"])

    def test_an_empty_agents_filter_reports_nothing(self):
        payload = self.status(args=["--agents", ""])
        self.assertEqual(payload["agents"], [])
        self.assertEqual(payload["outdatedCount"], 0)

    def test_the_default_agent_is_marked_and_sorted_before_other_current_agents(self):
        payload = self.status(default="codex")
        self.assertEqual(payload["defaultAgent"], "codex")
        self.assertEqual([row["name"] for row in payload["agents"]],
                         ["claude", "codex", "gemini"])
        self.assertTrue(payload["agents"][1]["isDefault"])
        self.assertFalse(payload["agents"][0]["isDefault"])

    def test_git_system_and_binary_agents_are_included(self):
        rows = [
            {"name": "hermes", "displayName": "Hermes", "type": "git",
             "current": "v1", "latest": "v1", "outdated": False,
             "releaseUrl": "https://example.test/hermes", "installedCount": 1,
             "installed": True},
            {"name": "openclaw", "displayName": "OpenClaw", "type": "system",
             "current": "1.0", "latest": "1.0", "outdated": False,
             "releaseUrl": "https://example.test/openclaw", "installedCount": 1,
             "installed": True},
            {"name": "agy", "displayName": "Antigravity", "type": "bin",
             "current": "1.0", "latest": "1.0", "outdated": False,
             "releaseUrl": "https://example.test/agy", "installedCount": 1,
             "installed": True},
        ]
        with mock.patch.object(backend, "get_default_agent", return_value="hermes"), \
                mock.patch.object(backend, "mise_json", return_value={}), \
                mock.patch.object(backend, "check_hermes", return_value=rows[0]), \
                mock.patch.object(backend, "check_openclaw", return_value=rows[1]), \
                mock.patch.object(backend, "check_agy", return_value=rows[2]), \
                mock.patch.object(backend, "read_last_run", return_value=None), \
                mock.patch.object(backend, "is_locked", return_value=False):
            payload = capture(backend.cmd_status, [])[1]
        self.assertEqual([row["name"] for row in payload["agents"]],
                         ["hermes", "agy", "openclaw"])
        self.assertTrue(payload["agents"][0]["isDefault"])


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state = Path(self._tmp.name) / "state"
        self.state.mkdir()
        self.last_run = self.state / "last-run.json"
        self.log = self.state / "last-run.log"
        self.lock = self.state / "lock"
        patcher = mock.patch.multiple(
            backend, STATE_DIR=self.state, LAST_RUN=self.last_run,
            LOG_FILE=self.log, LOCK_FILE=self.lock,
            check_hermes=mock.DEFAULT, fcntl=mock.DEFAULT,
        )
        patched = patcher.start()
        self.addCleanup(patcher.stop)
        patched["check_hermes"].return_value = None
        patched["fcntl"].flock.return_value = None
        self.check_hermes = patched["check_hermes"]

    def mise_json(self, installed=None, before=None, after=None):
        installed = installed if installed is not None else {
            "claude": [{"version": "1.0", "installed": True, "active": True}],
            "not-an-agent": [{"version": "9.9", "installed": True, "active": True}],
        }
        before = before if before is not None else {
            "claude": {"current": "1.0", "latest": "1.1"},
        }
        after = after if after is not None else {}

        def call(args, refresh=False, timeout=60):
            if args[:2] == ["ls", "--json"]:
                return installed
            if args[0] == "outdated":
                return after if not refresh else before
            raise AssertionError(f"unexpected mise call: {args}")

        return call

    def upgrade(self, args=None, mise_json=None, mise=None, notify=None):
        mise_json = mise_json or self.mise_json()
        mise = mise or mock.Mock(return_value=Proc())
        notify = notify or mock.Mock()
        with mock.patch.object(backend, "mise_json", side_effect=mise_json), \
                mock.patch.object(backend, "mise", mise), \
                mock.patch.object(backend, "notify", notify):
            code, payload = capture(backend.cmd_upgrade, args or [])
        return code, payload, mise, notify

    def test_a_successful_upgrade_is_recorded(self):
        code, payload, mise, notify = self.upgrade()
        self.assertEqual(code, 0)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["upgraded"],
                         [{"name": "claude", "from": "1.0", "to": "1.1"}])
        self.assertEqual(payload["failed"], [])
        mise.assert_called_once_with(["upgrade", "--no-prune", "claude"], timeout=1800)
        self.assertFalse(payload["pruned"])
        notify.assert_not_called()
        self.assertEqual(json.loads(self.last_run.read_text())["upgraded"],
                         [{"name": "claude", "from": "1.0", "to": "1.1"}])
        self.assertIn("$ mise upgrade claude", self.log.read_text())

    def test_a_failed_upgrade_names_the_agent(self):
        failed = {"claude": {"current": "1.0", "latest": "1.1"}}
        code, payload, mise, _ = self.upgrade(
            mise_json=self.mise_json(after=failed),
            mise=mock.Mock(return_value=Proc(
                "", "mise ERROR Failed to install claude\n", 1)),
        )
        self.assertEqual(code, 0)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["failed"],
                         [{"name": "claude", "from": "1.0", "to": "1.1"}])
        self.assertEqual(payload["error"], "Failed to install claude")

    def test_prune_runs_only_when_requested(self):
        code, payload, mise, _ = self.upgrade(args=["--prune"])
        self.assertTrue(payload["pruned"])
        mise.assert_any_call(["prune", "--tools", "claude"], timeout=300)

    def test_notification_is_sent_only_when_requested(self):
        _, _, _, notify = self.upgrade(args=["--notify"])
        notify.assert_called_once()
        title, body = notify.call_args.args[:2]
        self.assertEqual(title, "AI agents updated")
        self.assertIn("claude  1.0 → 1.1", body)

    def test_a_requested_agent_narrows_the_mise_targets(self):
        code, payload, mise, _ = self.upgrade(args=["not-an-agent"])
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["upgraded"], [])
        mise.assert_not_called()

    def test_hermes_is_pulled_when_requested(self):
        old = {"name": "hermes", "current": "v1 (aaaaaaa)", "outdated": True}
        new = {"name": "hermes", "current": "v2 (bbbbbbb)", "outdated": False}
        self.check_hermes.side_effect = [old, new]
        with mock.patch.object(backend.subprocess, "run",
                               return_value=Proc("Fast-forward\n")) as run:
            code, payload, mise, _ = self.upgrade(
                args=["hermes"], mise_json=self.mise_json(installed={}, before={}))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["upgraded"],
                         [{"name": "hermes", "from": "v1 (aaaaaaa)", "to": "v2 (bbbbbbb)"}])
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][3], "pull")

    def test_a_failed_hermes_pull_is_reported(self):
        old = {"name": "hermes", "current": "v1 (aaaaaaa)", "outdated": True}
        self.check_hermes.return_value = old
        with mock.patch.object(backend.subprocess, "run",
                               return_value=Proc("", "not a fast-forward\n", 1)):
            code, payload, _, _ = self.upgrade(
                args=["hermes"], mise_json=self.mise_json(installed={}, before={}))
        self.assertFalse(payload["ok"])
        self.assertEqual(len(payload["failed"]), 1)

    def test_a_second_update_is_refused_while_the_lock_is_held(self):
        with mock.patch.object(backend.fcntl, "flock", side_effect=BlockingIOError):
            code, payload = capture(backend.cmd_upgrade, [])
        self.assertEqual(code, 0)
        self.assertFalse(payload["ok"])
        self.assertIn("already running", payload["error"])
        self.assertFalse(self.last_run.exists())


class PruneTests(unittest.TestCase):
    def test_old_versions_of_known_agents_are_removed(self):
        installed = {
            "claude": [{}, {}],
            "codex": [{}],
            "not-an-agent": [{}, {}],
        }
        after = {"claude": [{}], "codex": [{}], "not-an-agent": [{}, {}]}
        calls = []

        def mise_json(args, refresh=False, timeout=60):
            calls.append(args)
            return installed if len(calls) == 1 else after

        with mock.patch.object(backend, "mise_json", side_effect=mise_json), \
                mock.patch.object(backend, "mise", return_value=Proc()) as mise:
            code, payload = capture(backend.cmd_prune, [])
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["removed"], 1)
        mise.assert_called_once_with(["prune", "--tools", "claude", "codex"], timeout=300)

    def test_an_explicit_tool_list_is_honoured(self):
        installed = {"claude": [{}, {}], "codex": [{}]}
        calls = []

        def mise_json(args, refresh=False, timeout=60):
            calls.append(args)
            return installed if len(calls) == 1 else {"claude": [{}, {}], "codex": [{}]}

        with mock.patch.object(backend, "mise_json", side_effect=mise_json), \
                mock.patch.object(backend, "mise", return_value=Proc()) as mise:
            code, payload = capture(backend.cmd_prune, ["codex"])
        self.assertEqual(payload["removed"], 0)
        mise.assert_called_once_with(["prune", "--tools", "codex"], timeout=300)

    def test_nothing_to_prune_does_not_call_mise(self):
        with mock.patch.object(backend, "mise_json",
                               return_value={"not-an-agent": [{}, {}]}), \
                mock.patch.object(backend, "mise") as mise:
            code, payload = capture(backend.cmd_prune, [])
        self.assertEqual(payload, {"ok": True, "removed": 0})
        mise.assert_not_called()


class InterfaceTests(unittest.TestCase):
    def test_no_arguments_is_a_usage_error(self):
        code, payload = run_cli([])
        self.assertEqual(code, 0)
        self.assertIn("usage", payload["error"])

    def test_an_unknown_command_is_a_usage_error(self):
        code, payload = run_cli(["frobnicate"])
        self.assertEqual(code, 0)
        self.assertIn("unknown command", payload["error"])

    def test_set_default_without_a_name_is_rejected(self):
        code, payload = run_cli(["set-default"])
        self.assertEqual(code, 0)
        self.assertEqual(payload["error"], "agent name required")


class CliIntegrationTests(unittest.TestCase):
    """Exercise backend.py as the panel does, with a fake mise on PATH."""

    def run_backend(self, args, home, state):
        return subprocess.run(
            [sys.executable, str(ROOT / "backend.py"), *args],
            env={"HOME": str(home), "PATH": str(home / "bin"),
                 "XDG_STATE_HOME": str(state)},
            capture_output=True, text=True, timeout=30,
        )

    def setup_fake_mise(self, tmp, outdated=True):
        home = Path(tmp) / "home"
        bindir = home / "bin"
        bindir.mkdir(parents=True)
        mise = bindir / "mise"
        before = '{"claude":{"current":"1.0","latest":"1.1"}}' if outdated else "{}"
        mise.write_text(f"""#!/bin/sh
case "$*" in
  "ls --json")
    printf '%s\\n' '{{"claude":[{{"version":"1.0","installed":true,"active":true}}]}}'
    ;;
  outdated\\ --json*)
    if [ -f "$HOME/upgraded" ]; then printf '%s\\n' '{{}}'; else printf '%s\\n' '{before}'; fi
    ;;
  upgrade\\ --no-prune*)
    : > "$HOME/upgraded"
    ;;
  prune\\ --tools*)
    ;;
  *)
    exit 1
    ;;
esac
""")
        mise.chmod(0o755)
        return home

    def test_status_runs_against_a_fake_mise(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = self.setup_fake_mise(tmp)
            result = self.run_backend(["status"], home, Path(tmp) / "state")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["defaultAgent"], "pi")
        self.assertEqual(payload["outdatedCount"], 1)
        self.assertEqual(payload["agents"][0]["name"], "claude")
        self.assertEqual(payload["agents"][0]["latest"], "1.1")

    def test_upgrade_runs_against_a_fake_mise(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = self.setup_fake_mise(tmp)
            state = Path(tmp) / "state"
            result = self.run_backend(["upgrade", "--prune"], home, state)
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertTrue(payload["ok"])
            self.assertTrue(payload["pruned"])
            self.assertEqual(payload["upgraded"],
                             [{"name": "claude", "from": "1.0", "to": "1.1"}])
            self.assertTrue((state / backend.PLUGIN_ID / "last-run.json").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
