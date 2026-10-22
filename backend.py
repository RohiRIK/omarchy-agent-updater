#!/usr/bin/env python3
"""rohirik.agent-updater backend -- updates all AI coding agents on Omarchy.

Supports:
  - mise-managed agents: claude, codex, copilot, crush, gemini, opencode, pi,
    cursor-agent, omp, grok, muse, etc.
  - git-managed agents: hermes (~/.hermes/hermes-agent)
  - system/package agents: openclaw (pacman / npm)
  - binary agents: agy (~/.local/bin/agy)
  - default agent management: tracks and switches Omarchy's default coding agent

Commands (print one JSON object on stdout):
  status       [--refresh] [--agents a,b,c]   check status of all agents & default agent
  upgrade      [--notify] [--prune] [agent...] upgrade outdated agents
  set-default  <agent>                        set Omarchy default coding agent
  prune        [tool...]                      delete old, unused agent versions
"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

PLUGIN_ID = "rohirik.agent-updater"
HOME = Path.home()
SHELL_JSON = HOME / ".config/omarchy/shell.json"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", HOME / ".local/state")) / PLUGIN_ID
LAST_RUN = STATE_DIR / "last-run.json"
LOG_FILE = STATE_DIR / "last-run.log"
LOCK_FILE = STATE_DIR / "lock"
DEFAULT_AGENT_FILE = HOME / ".config/omarchy/defaults/agent"
HERMES_DIR = HOME / ".hermes/hermes-agent"

# All default agents recognized by Omarchy
KNOWN_AGENTS = {
    "pi": {"display": "Pi", "type": "mise", "url": "https://github.com/earendil-works/pi/releases"},
    "claude": {"display": "Claude Code", "type": "mise", "url": "https://github.com/anthropics/claude-code/releases"},
    "codex": {"display": "Codex", "type": "mise", "url": "https://github.com/openai/codex/releases"},
    "opencode": {"display": "OpenCode", "type": "mise", "url": "https://github.com/opencode-ai/opencode/releases"},
    "gemini": {"display": "Gemini", "type": "mise", "url": "https://github.com/google-gemini/gemini-cli/releases"},
    "copilot": {"display": "GitHub Copilot", "type": "mise", "url": "https://github.com/github/copilot-cli/releases"},
    "crush": {"display": "Crush", "type": "mise", "url": "https://github.com/charmbracelet/crush/releases"},
    "cursor-agent": {"display": "Cursor CLI", "type": "mise", "url": "https://cursor.com"},
    "omp": {"display": "Oh My Pi", "type": "mise", "tool": "github:can1357/oh-my-pi", "url": "https://github.com/can1357/oh-my-pi"},
    "grok": {"display": "Grok", "type": "mise", "tool": "npm:@xai-official/grok", "url": "https://x.ai"},
    "muse": {"display": "Muse Code", "type": "mise", "url": "https://api.meta.ai/muse-code"},
    "hermes": {"display": "Hermes", "type": "git", "url": "https://github.com/NousResearch/hermes-agent/commits/main"},
    "openclaw": {"display": "OpenClaw", "type": "system", "url": "https://github.com/openclaw/openclaw/releases"},
    "agy": {"display": "Antigravity", "type": "bin", "url": "https://github.com/google-deepmind/antigravity"},
}


def out(obj):
    print(json.dumps(obj))
    sys.exit(0)


def get_default_agent():
    try:
        if DEFAULT_AGENT_FILE.is_file():
            val = DEFAULT_AGENT_FILE.read_text().strip()
            if val:
                return val
    except Exception:
        pass
    try:
        p = subprocess.run(["omarchy-default-agent"], capture_output=True, text=True, timeout=3)
        return p.stdout.strip() or "pi"
    except Exception:
        return "pi"


def set_default_agent_cmd(agent_name):
    clean = agent_name.strip().lower()
    if clean not in KNOWN_AGENTS:
        out({"ok": False, "error": f"Unknown agent: {clean}"})
    try:
        DEFAULT_AGENT_FILE.parent.mkdir(parents=True, exist_ok=True)
        DEFAULT_AGENT_FILE.write_text(f"{clean}\n")
        notify("Default Agent Updated", f"Omarchy default agent is now {KNOWN_AGENTS[clean]['display']}")
        out({"ok": True, "defaultAgent": clean, "displayName": KNOWN_AGENTS[clean]["display"]})
    except Exception as e:
        out({"ok": False, "error": str(e)})


def mise_env(refresh=False):
    env = dict(os.environ)
    env.setdefault("MISE_MINIMUM_RELEASE_AGE", "0")
    env["MISE_YES"] = "1"
    env["NO_COLOR"] = "1"
    if refresh:
        env["MISE_FETCH_REMOTE_VERSIONS_CACHE"] = "0s"
    return env


def mise(args, refresh=False, timeout=60):
    return subprocess.run(
        ["mise", *args], cwd=HOME, env=mise_env(refresh),
        capture_output=True, text=True, timeout=timeout,
    )


def mise_json(args, refresh=False, timeout=60):
    proc = mise(args, refresh=refresh, timeout=timeout)
    try:
        return json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return {}


def is_locked():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOCK_FILE, "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh, fcntl.LOCK_UN)
            return False
        except BlockingIOError:
            return True


def read_last_run():
    try:
        return json.loads(LAST_RUN.read_text())
    except Exception:
        return None


def notify(title, body, urgency="normal"):
    try:
        subprocess.Popen(
            ["notify-send", "-a", "Agent Updater", "-u", urgency, "-i", "system-software-update", title, body],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        pass


def check_hermes(fetch=False):
    if not HERMES_DIR.is_dir():
        return None
    try:
        if fetch:
            subprocess.run(["git", "-C", str(HERMES_DIR), "fetch", "--quiet"],
                           capture_output=True, text=True, timeout=15)
        head = subprocess.run(["git", "-C", str(HERMES_DIR), "rev-parse", "HEAD"],
                              capture_output=True, text=True, timeout=5).stdout.strip()
        remote = subprocess.run(["git", "-C", str(HERMES_DIR), "rev-parse", "origin/main"],
                                capture_output=True, text=True, timeout=5).stdout.strip()
        behind = int(subprocess.run(["git", "-C", str(HERMES_DIR), "rev-list", "--count", "HEAD..origin/main"],
                                    capture_output=True, text=True, timeout=5).stdout.strip() or "0")
        tag = subprocess.run(["git", "-C", str(HERMES_DIR), "describe", "--tags", "--always"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        # Clean up long canary tags for display
        base_ver = tag.split("+")[0] if "+" in tag else tag
        current_display = f"{base_ver} ({head[:7]})" if base_ver else head[:8]
        latest_display = f"+{behind} commits ({remote[:7]})" if behind > 0 else current_display
        return {
            "name": "hermes",
            "displayName": "Hermes",
            "type": "git",
            "current": current_display,
            "latest": latest_display,
            "outdated": behind > 0,
            "behindCount": behind,
            "releaseUrl": "https://github.com/NousResearch/hermes-agent/commits/main",
            "installedCount": 1,
            "installed": True,
        }
    except Exception:
        return None


def check_openclaw(check_remote=False):
    if not shutil.which("openclaw"):
        return None
    try:
        pkg_proc = subprocess.run(["pacman", "-Q", "openclaw"],
                                  capture_output=True, text=True, timeout=5)
        pkg_ver = pkg_proc.stdout.strip().replace("openclaw ", "") if pkg_proc.returncode == 0 else ""
        if not pkg_ver:
            v_proc = subprocess.run(["openclaw", "--version"], capture_output=True, text=True, timeout=5)
            pkg_ver = v_proc.stdout.strip().split()[1] if v_proc.stdout else "installed"

        latest_ver = pkg_ver
        outdated = False

        if check_remote:
            try:
                cu = subprocess.run(["checkupdates", "--nocolor"], capture_output=True, text=True, timeout=10)
                for line in cu.stdout.splitlines():
                    if line.startswith("openclaw "):
                        parts = line.split()
                        if len(parts) >= 4:
                            latest_ver = parts[3]
                            outdated = True
            except Exception:
                pass

        return {
            "name": "openclaw",
            "displayName": "OpenClaw",
            "type": "system",
            "current": pkg_ver,
            "latest": latest_ver,
            "outdated": outdated,
            "releaseUrl": "https://github.com/openclaw/openclaw/releases",
            "installedCount": 1,
            "installed": True,
        }
    except Exception:
        return None


def check_agy():
    if not shutil.which("agy"):
        return None
    try:
        v = subprocess.run(["agy", "--version"], capture_output=True, text=True, timeout=5).stdout.strip()
        return {
            "name": "agy",
            "displayName": "Antigravity",
            "type": "bin",
            "current": v or "installed",
            "latest": v or "installed",
            "outdated": False,
            "releaseUrl": "https://github.com/google-deepmind/antigravity",
            "installedCount": 1,
            "installed": True,
        }
    except Exception:
        return None


def cmd_status(args):
    refresh = "--refresh" in args
    default_agent = get_default_agent()

    # Optional allow-list, e.g. --agents claude,codex. Unknown names are
    # simply not reported.
    requested = None
    if "--agents" in args:
        idx = args.index("--agents")
        if idx + 1 < len(args):
            requested = {name.strip() for name in args[idx + 1].split(",") if name.strip()}

    # 1. Mise agents
    installed_mise = mise_json(["ls", "--json"])
    mise_tool_names = list(installed_mise.keys())
    # Query outdated for mise tools
    outdated_mise = mise_json(["outdated", "--json", *mise_tool_names], refresh=refresh, timeout=120) if mise_tool_names else {}

    rows = []

    # Process all known agents
    for name, meta in KNOWN_AGENTS.items():
        if requested is not None and name not in requested:
            continue

        if meta["type"] == "git" and name == "hermes":
            info = check_hermes(fetch=refresh)
            if info:
                info["isDefault"] = (name == default_agent)
                rows.append(info)
            continue

        if meta["type"] == "system" and name == "openclaw":
            info = check_openclaw(check_remote=refresh)
            if info:
                info["isDefault"] = (name == default_agent)
                rows.append(info)
            continue

        if meta["type"] == "bin" and name == "agy":
            info = check_agy()
            if info:
                info["isDefault"] = (name == default_agent)
                rows.append(info)
            continue

        # Mise agent
        if name in installed_mise:
            versions = installed_mise[name]
            active = next((v for v in versions if v.get("active")), versions[-1] if versions else {})
            out_info = outdated_mise.get(name) or {}
            current = out_info.get("current") or active.get("version", "")
            rows.append({
                "name": name,
                "displayName": meta["display"],
                "type": "mise",
                "current": current,
                "requested": active.get("requested_version", ""),
                "latest": out_info.get("latest") or current,
                "outdated": bool(out_info),
                "releaseUrl": out_info.get("release_url") or meta.get("url", ""),
                "installedCount": sum(1 for v in versions if v.get("installed")),
                "installed": True,
                "isDefault": (name == default_agent),
            })

    # Sort: outdated first, then default agent, then alphabetical
    rows.sort(key=lambda r: (not r["outdated"], not r.get("isDefault", False), r["name"]))

    out({
        "defaultAgent": default_agent,
        "agents": rows,
        "outdatedCount": sum(1 for r in rows if r["outdated"]),
        "checkedAt": int(time.time()),
        "lastRun": read_last_run(),
        "running": is_locked(),
    })


def cmd_upgrade(args):
    do_notify = "--notify" in args
    do_prune = "--prune" in args
    requested = [a for a in args if not a.startswith("--")]

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    lock = open(LOCK_FILE, "a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        out({"ok": False, "error": "An agent update is already running"})

    started = int(time.time())
    result = {"ok": True, "startedAt": started, "upgraded": [], "failed": [], "pruned": False}
    log_lines = []

    # Upgrade Hermes if requested or updating all
    if "hermes" in requested or not requested:
        hermes_info = check_hermes(fetch=True)
        if hermes_info and hermes_info["outdated"]:
            try:
                pull_res = subprocess.run(["git", "-C", str(HERMES_DIR), "pull", "--ff-only"],
                                          capture_output=True, text=True, timeout=60)
                if pull_res.returncode == 0:
                    new_info = check_hermes(fetch=False)
                    result["upgraded"].append({
                        "name": "hermes",
                        "from": hermes_info["current"],
                        "to": new_info["current"] if new_info else "latest"
                    })
                    log_lines.append(f"$ git pull hermes\n{pull_res.stdout}\n")
                else:
                    result["failed"].append({"name": "hermes", "from": hermes_info["current"], "to": "latest"})
                    result["ok"] = False
                    log_lines.append(f"$ git pull hermes FAILED\n{pull_res.stderr}\n")
            except Exception as e:
                result["failed"].append({"name": "hermes", "from": hermes_info["current"], "to": "latest"})
                result["ok"] = False
                log_lines.append(f"hermes update error: {e}\n")

    # Upgrade OpenClaw if requested
    if "openclaw" in requested:
        try:
            up_res = subprocess.run(["omarchy-pkg-add", "openclaw"],
                                    capture_output=True, text=True, timeout=120)
            if up_res.returncode == 0:
                result["upgraded"].append({"name": "openclaw", "from": "installed", "to": "latest"})
                log_lines.append(f"$ omarchy-pkg-add openclaw\n{up_res.stdout}\n")
            else:
                result["failed"].append({"name": "openclaw", "from": "installed", "to": "latest"})
                result["ok"] = False
                log_lines.append(f"openclaw update failed: {up_res.stderr}\n")
        except Exception as e:
            result["failed"].append({"name": "openclaw", "from": "installed", "to": "latest"})
            result["ok"] = False
            log_lines.append(f"openclaw update error: {e}\n")

    # Upgrade mise agents
    installed_mise = mise_json(["ls", "--json"])
    target_mise = [n for n in installed_mise.keys() if n in KNOWN_AGENTS]
    if requested:
        target_mise = [n for n in target_mise if n in requested]

    outdated_mise = mise_json(["outdated", "--json", *target_mise], refresh=True, timeout=120) if target_mise else {}
    targets = [n for n in target_mise if n in outdated_mise]

    if targets:
        proc = mise(["upgrade", "--no-prune", *targets], timeout=1800)
        log_lines.append(f"$ mise upgrade {' '.join(targets)}\n{proc.stdout}\n{proc.stderr}\n")
        after = mise_json(["outdated", "--json", *targets])
        for n in targets:
            entry = {"name": n, "from": outdated_mise[n].get("current"), "to": outdated_mise[n].get("latest")}
            if n in after:
                result["failed"].append(entry)
            else:
                result["upgraded"].append(entry)
        if proc.returncode != 0 or result["failed"]:
            lines = [l.strip() for l in (proc.stderr or "").splitlines() if "Failed to install" in l]
            msg = lines[0].replace("mise ERROR ", "") if lines else "mise upgrade encountered issues"
            result["error"] = msg[:300]
            result["ok"] = False

    LOG_FILE.write_text("\n".join(log_lines) or "All requested agents up to date.\n")

    if do_prune and target_mise:
        p = mise(["prune", "--tools", *target_mise], timeout=300)
        result["pruned"] = (p.returncode == 0)

    result["finishedAt"] = int(time.time())
    LAST_RUN.write_text(json.dumps(result))

    if do_notify and (result["upgraded"] or result["failed"]):
        lines = [f"{u['name']}  {u['from']} → {u['to']}" for u in result["upgraded"]]
        lines += [f"✗ {f['name']} failed" for f in result["failed"]]
        notify("AI agents updated" if result["ok"] else "Some agent updates failed",
               "\n".join(lines), "normal" if result["ok"] else "critical")

    lock.close()
    out(result)


def cmd_prune(args):
    installed_mise = mise_json(["ls", "--json"])
    names = [k for k in installed_mise.keys() if k in KNOWN_AGENTS]
    requested = [a for a in args if not a.startswith("--")]
    if requested:
        names = [n for n in names if n in requested]
    if not names:
        out({"ok": True, "removed": 0})
    before = sum(len(v) for k, v in installed_mise.items() if k in names)
    p = mise(["prune", "--tools", *names], timeout=300)
    after = sum(len(v) for k, v in mise_json(["ls", "--json"]).items() if k in names)
    out({"ok": p.returncode == 0, "removed": max(0, before - after),
         "error": (p.stderr or "").strip()[-300:] if p.returncode else ""})


def main():
    if len(sys.argv) < 2:
        out({"error": "usage: backend.py status|upgrade|set-default|prune"})
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "set-default":
        if not args:
            out({"error": "agent name required"})
        set_default_agent_cmd(args[0])
    try:
        {"status": cmd_status, "upgrade": cmd_upgrade, "prune": cmd_prune}.get(
            cmd, lambda _: out({"error": f"unknown command {cmd}"}))(args)
    except subprocess.TimeoutExpired:
        out({"ok": False, "error": "command timed out"})
    except FileNotFoundError as e:
        out({"ok": False, "error": f"missing executable: {e}"})
    except RuntimeError as e:
        out({"ok": False, "error": str(e)})


if __name__ == "__main__":
    main()
