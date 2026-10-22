# Agent Updater

An Omarchy bar widget for keeping your AI coding agents current. It asks
[`mise`](https://mise.jdx.dev/) which installed agents have new releases, then
updates them from the panel. It also tracks Hermes (git), OpenClaw (system
package), and Antigravity (`agy`), and lets you switch Omarchy's default coding
agent.

![Agent Updater panel](preview.png)

## Features

- One row per installed agent, with the active version and the version mise
  would install.
- Updates a single agent, or everything outdated in one run.
- Optional automatic updates, automatic pruning of old versions, and desktop
  notifications.
- Tracks the Omarchy default agent and can switch it from the panel.
- Opens the log of the last update run.
- Checks every hour by default; the check interval is configurable.

## Requirements

- Omarchy Quattro with its Quickshell shell.
- Python 3 (standard library only).
- `mise` for mise-managed agents. Hermes, OpenClaw, and Antigravity are only
  shown when they are installed.

The plugin runs no background service and sends no telemetry. A status check
runs `mise ls`, `mise outdated`, and (for a managed checkout) `git fetch`.
Updates run `mise upgrade`, `git pull --ff-only`, or `omarchy-pkg-add`, depending
on the agent.

## Install

```sh
omarchy plugin add https://github.com/RohiRIK/omarchy-agent-updater.git --enable
```

Plugin ID: `rohirik.agent-updater`. To enable an already installed copy:

```sh
omarchy plugin enable rohirik.agent-updater right
```

## Use

Click the agent icon in the bar. Click an agent's update button to update just
that one, or use **Update all** for every outdated agent.

| Input | Action |
|---|---|
| left-click the bar icon | open / close the panel |
| right-click the bar icon | check for updates now |
| middle-click the bar icon | update all outdated agents |
| `r` | check now |
| `u` | update all |
| `l` | show the last update log |
| `☆` | set that agent as Omarchy's default |

The panel shows a blue dot for an agent with an update, a check mark for an
agent that is current, and a star on the default agent.

## Settings

Set these on the widget's entry in `~/.config/omarchy/shell.json`, or with
`omarchy bar set`:

```sh
omarchy bar set rohirik.agent-updater checkIntervalSec 1800 --json
```

| Key | Default | Meaning |
|---|---|---|
| `checkIntervalSec` | 3600 | Seconds between automatic checks (minimum 300) |
| `autoUpdate` | `false` | Install new versions as soon as a check finds them |
| `autoPrune` | `false` | Run `mise prune` after an update run |
| `notify` | `true` | Send desktop notifications for updates and failures |
| `hideWhenCurrent` | `false` | Hide the bar icon while every agent is current |
| `agents` | see `manifest.json` | Declarative list of agent names the widget is built for; the backend reports the ones it can detect |

## How it works

`backend.py` is the only file that talks to the system. It prints one JSON
document on stdout and never writes to the bar directly.

- **mise agents:** `mise ls --json` finds installed tools and
  `mise outdated --json` finds new releases. `mise upgrade` installs them.
- **Hermes:** reads the checkout at `~/.hermes/hermes-agent`, counts commits
  behind `origin/main`, and updates with `git pull --ff-only`.
- **OpenClaw:** reads the pacman package or the CLI version and refreshes it
  with `omarchy-pkg-add`.
- **Antigravity (`agy`):** reports the version from `agy --version`.
- **Default agent:** reads `~/.config/omarchy/defaults/agent`, falling back to
  `omarchy-default-agent`, and writes the same file when you pick a new one.

State lives in `~/.local/state/rohirik.agent-updater/`:

| File | What |
|---|---|
| `last-run.json` | result of the last update run |
| `last-run.log` | output of the commands from that run |
| `lock` | prevents two update runs at once |

### Backend commands

```sh
python3 backend.py status [--refresh]
python3 backend.py upgrade [--notify] [--prune] [agent...]
python3 backend.py set-default <agent>
python3 backend.py prune [tool...]
```

`status` also accepts `--agents a,b,c`, but the panel currently uses the
built-in agent list.

## Tests

```sh
bash test/run
```

The suite needs Python 3 and nothing else. It stubs every external command, so
it never runs `mise`, `git`, `pacman`, or `notify-send`, and its CLI
integration test uses a fake `mise` in a throwaway `HOME`. The manifest test
also runs `omarchy plugin validate` when Omarchy is installed.

The properties it pins down are the ones that would otherwise fail silently:

- only installed, known agents appear, with outdated agents sorted first
- a failed Hermes or OpenClaw update marks the run failed, not successful
- an update lock refuses a second concurrent run
- `--prune` and `--notify` only do their work when asked
- the panel's settings and the manifest's defaults stay in sync
- the manifest passes Omarchy's own plugin validator

## Files

| File | What |
|---|---|
| `manifest.json` | plugin manifest and settings schema |
| `Panel.qml` | bar button and agent panel |
| `backend.py` | mise, git, package, and default-agent adapter |
| `preview.png` | marketplace / repository preview image |
| `test/backend.test.py` | backend behavior, fully stubbed |
| `test/manifest.test.py` | manifest schema and panel contract |
| `test/run` | aggregated test runner |

## License

MIT. See [LICENSE](LICENSE).
