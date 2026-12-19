<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg">
    <img alt="dhanvantari" src="assets/banner-dark.svg" width="560">
  </picture>
</p>

<!-- identity -->
<p align="center">
  <img alt="Dhanvantari logo" src="assets/logo.svg" width="72"><br>
  <b>स वै भगवतः साक्षाद्विष्णोरंशांशसम्भवः ।<br>
  धन्वन्तरिरिति ख्यात आयुर्वेददृगिज्यभाक् ॥</b><br>
  <i>He was indeed a portion of a portion of Lord Viṣṇu himself, known as Dhanvantari, the seer of Āyurveda, the science of life, who receives a share of the offerings.</i><br>
  <sub>Bhāgavata Purāṇa 8.8.34</sub>
</p>
<!-- /identity -->

<p align="center">
  <b>The desktop's health tracker: it watches every log, sweeps units, disk, Docker, caches and memory, tells you what's out of place, and fixes only what you approve.</b><br>
  A command and a user service that work anywhere systemd does, and a panel for <a href="https://github.com/Theyashsawarkar/vyom">Vyom</a>, keyboard-driven panels for Wayland.
</p>

<p align="center">
  <a href="https://github.com/Theyashsawarkar/dhanvantari/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Theyashsawarkar/dhanvantari/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/Theyashsawarkar/dhanvantari/releases"><img alt="Release" src="https://img.shields.io/github/v/release/Theyashsawarkar/dhanvantari?color=cba6f7&label=release"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-f5e0dc"></a>
  <a href="https://github.com/Theyashsawarkar/vyom"><img alt="Vyom 0.15.0+" src="https://img.shields.io/badge/vyom-0.15.0%2B-89b4fa"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-a6e3a1">
  <img alt="systemd" src="https://img.shields.io/badge/systemd-journal-94e2d5">
</p>

<p align="center">
  <img alt="Dhanvantari's panel: one error and four warnings, a unit in a crash loop selected, its fix's exact commands on the right" src="assets/screenshots/dhanvantari.webp" width="100%">
</p>

> *Dhanvantari* (धन्वन्तरि) is the physician of the gods, who rose from the churned ocean carrying the pot of amṛta and gave the world Āyurveda: here, the one who keeps an eye on your desktop's health.

Dhanvantari keeps track of everything on your desktop that can quietly go wrong: a service that fails and restarts 118 times in two hours without anyone noticing, Docker holding 100 GB of images nothing uses, a cache nobody has touched in months, a worker idling at half a gigabyte, a new error in a tool's log. It tells you when something is out of place, once, and offers the exact commands that fix it. **It never cleans or fixes anything by itself**: every fix opens in [dvarapala](https://github.com/Theyashsawarkar/dvarapala)'s approval window, and only what you tick runs.

## Contents

- [Features](#features)
- [How it works](#how-it-works)
- [Install](#install)
- [Usage](#usage)
- [The panel](#the-panel)
- [What it checks](#what-it-checks)
- [Configuration](#configuration)
- [For AI agents](#for-ai-agents)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [License](#license)

## Features

- **Live, without polling.** One `journalctl --follow` for the system and user journals: errors, unit failures and coredumps arrive as they're written. With nothing happening, nothing wakes.
- **Crash loops caught.** A unit that fails 3 times in 10 minutes is a crash loop, even when `Restart=` brings it back each time and it never shows as failed.
- **New errors, per tool.** Each error's message is reduced to a signature (numbers, hex, ids and paths taken out) and kept per tool; a new one is told once, then it stays quiet about it for 6 hours.
- **One notification, not twenty.** Errors arriving within 30 seconds are told together; a notification has **Fix**, **Ignore** and **Details**.
- **A sweep every 6 hours.** Failed and restarting units (user and system), Vayu's drift (`vayu-verify`, `kosha doctor`), disk use, Docker's reclaimable space, pacman's and yay's caches, big untouched caches, the journal and core dumps, idle memory hogs, memory pressure, swap and duplicate daemons.
- **Every log, counted.** Each tool's errors and warnings per day for 14 days, read incrementally (only what's new since the last sweep).
- **Fixes you approve.** The exact commands, through dvarapala: as you or as root, each with its reason; you tick the ones to run.
- **A bar dot only when something's wrong.** `dhanvantari bar` for waybar, refreshed by a signal, not an interval.
- **A panel** in Vyom: Now, Logs (a 14-day chart and recent lines per tool) and Resources.
- **For agents:** `dhanvantari mcp`, so an AI agent reads the same findings and proposes the same fixes, through your approval.

## How it works

```
journalctl --follow ──▶ dhanvantari watch (user service) ─┐
                                                          ├─▶ ~/.local/state/dhanvantari ─▶ status · bar · panel · mcp
timer (10 min after login, every 6 h) ─▶ dhanvantari check ┘                  │
                                                                              ▼
                               notify-send: Fix ─▶ dhanvantari fix ID ─▶ dvarapala (you approve) ─▶ the commands run
```

- `dhanvantari watch` reads only lines at priority `err` or worse, plus systemd's unit-failure and coredump lines ([ADR 3](docs/adr/0003-follow-the-journal.md)). It keeps the counts in `live.json` and tells only what's new.
- `dhanvantari check` is a oneshot on a timer. Each check returns findings; only **new or worse** ones notify.
- A fix is never run by Dhanvantari itself ([ADR 4](docs/adr/0004-fixes-go-through-approval.md)).

## Install

Requirements: Python 3.11+, systemd (its journal), `notify-send` (libnotify) and a notification server with actions, and [dvarapala](https://github.com/Theyashsawarkar/dvarapala) for fixes. Optional: Docker, `paccache` (pacman-contrib), [kosha](https://github.com/Theyashsawarkar/kosha), `vayu-verify`, waybar, and [Vyom](https://github.com/Theyashsawarkar/vyom) for the panel.

To read system units' logs you need to be in the `systemd-journal` (or `wheel`) group; `dhanvantari doctor` says whether you can.

### On its own

```sh
git clone https://github.com/Theyashsawarkar/dhanvantari ~/.local/share/dhanvantari
ln -s ~/.local/share/dhanvantari/bin/dhanvantari ~/.local/bin/dhanvantari
dhanvantari install      # writes and starts dhanvantari-watch.service and dhanvantari-check.timer
dhanvantari doctor       # is everything in place?
```

`dhanvantari install --print` shows the three units without writing them; `dhanvantari uninstall` stops and removes them (your state stays).

### In Vayu

kosha installs it (`kosha install dhanvantari`, which runs `bin/dhanvantari install`), and Vyom finds the panel in `~/.local/share/vyom/plugins/dhanvantari`. In Vayu the watcher is started from `sway-session.sh`'s `UNITS` list with the rest of the session.

### The waybar module

```jsonc
"custom/dhanvantari": {
  "exec": "dhanvantari bar",
  "return-type": "json",
  "signal": 9,                      // no interval: it changes when Dhanvantari signals
  "on-click": "vyom dhanvantari",
  "tooltip": true
}
```

The text is empty when all is well (waybar hides the module), else a dot and the count with the class `warn` or `error`. Style `#custom-dhanvantari.warn` yellow and `.error` red.

## Usage

```
dhanvantari [status]            what's out of place now (the default)
dhanvantari check [--json] [--notify] [--only AREA,...]
                                run the sweep now; --notify tells you about new or worse findings
dhanvantari watch               follow the journal (what the user service runs)
dhanvantari logs [TOOL] [--days N]
                                errors and warnings per tool per day; one tool's days and recent lines
dhanvantari fix ID [--yes-dry-run]
                                show a finding's fix, then send it to dvarapala for your approval
                                (--yes-dry-run: only show it and the request)
dhanvantari ignore ID|SIG       mute a finding or an error signature
dhanvantari unignore [ID|--all] list what's muted, or unmute
dhanvantari bar                 one line of JSON for a waybar custom module
dhanvantari doctor [--json]     is the watcher running, the timer on, dvarapala, Docker, the journal there?
dhanvantari install [--print]   write and start the user units (--print: only show them)
dhanvantari uninstall           stop and remove them
dhanvantari mcp                 an MCP server on stdio, for AI agents
```

The areas for `--only` are `units`, `vayu`, `disk`, `docker`, `caches`, `memory` and `logs`. `status --json` and `check --json` print every finding in full. Exit codes: `status --json` 1 when there's an error; `fix` 0 when everything you approved ran, 1 otherwise; `doctor` 1 when something it needs is missing.

A finding's id says what it is: `crashloop:user:foo.service`, `failed:system:bar.service`, `sig:<signature>`, `unit:…`, `restarts:…`, `kosha:…`, `verify:…`, `disk:/`, `docker:images`, `docker:dangling`, `docker:buildcache`, `docker:containers`, `docker:volumes`, `cache:pacman`, `cache:yay`, `cache:paru`, `cache:home:<folder>`, `cache:journal`, `cache:coredumps`, `hog:<process>`, `dup:…`, `memory:pressure`, `memory:swap`.

Notifications: **Fix** runs `dhanvantari fix ID` (dvarapala's window opens), **Ignore** mutes it (`dhanvantari unignore` brings it back), **Details** opens the panel (`vyom dhanvantari`), or, without Vyom, a notification with the summary. Errors are critical, warnings normal.

## The panel

`vyom dhanvantari` (or `vyom dhanvantari logs` / `resources` for that tab). The strip at the top says **All well** in green, or the counts. It opens in normal mode: keys act, typing changes nothing; `/` types a filter.

- **Now:** the findings, worst first. The preview shows the detail and the fix's exact commands (`$` as you, `#` as root). `Enter` asks first, then dvarapala shows the commands; nothing runs until you approve them there.
- **Logs:** each tool's errors and warnings today, with a 14-day sparkline; the preview has the chart; `Enter` reads its recent lines.
- **Resources:** disk, Docker's reclaimable space, the caches and memory, each with its fix when there is one.

<p align="center">
  <img alt="The Logs tab: each tool's errors and warnings today with a sparkline, a 14-day chart and its recent lines" src="assets/screenshots/logs.webp" width="49%">
  <img alt="The Resources tab: disk use, Docker's reclaimable space, the caches and memory" src="assets/screenshots/resources.webp" width="49%">
</p>

While it's open it refreshes itself when the state changes (a file monitor, no polling). Made-up data for trying it out: `DHANVANTARI_DEMO=1 vyom daemon`.

<!-- KEYS (generated by scripts/keybinds.py from dhanvantari/vim.py) -->

Vyom's vim keys work too: `?` and `Space ?` list every key, `Space Space` is the palette, `q` closes, `Esc` steps back, `Space u f` is fullscreen, `Space r` refreshes, `j` / `k` move, `gg` / `G` jump, `/` searches.

**Now and Resources (Dhanvantari opens in normal mode; `/` types a filter)**

| Key | Action |
|---|---|
| `Enter` | Fix the selected finding (asks first; you approve the commands in dvarapala) |
| `I` | Ignore the selected finding (u brings it back) |
| `u` | Bring back the last finding you ignored |
| `c` | Check everything now (the sweep) |
| `y y` | Copy the selected finding's fix commands |
| `] e` | Jump to the next error |
| `[ e` | Jump to the previous error |

**Logs**

| Key | Action |
|---|---|
| `Enter` | Show the selected tool's recent errors and warnings |
| `y y` | Copy the selected tool's recent lines |

**Leader (Space)**

| Key | Action |
|---|---|
| `Space x x` | Fix the selected finding (asks first; you approve the commands in dvarapala) |
| `Space i i` | Ignore the selected finding (u brings it back) |
| `Space i u` | Bring back the last finding you ignored |
| `Space i a` | Bring back every ignored finding (asks first) |
| `Space u i` | Show or hide the ignored findings |
| `Space c c` | Check everything now (the sweep) |
| `Space c l` | Count the logs now (only the log sweep) |
| `Space y y` | Copy the selected finding's fix commands |
| `Space y d` | Copy the selected finding's details |
| `Space y l` | Copy the selected tool's recent lines |

<!-- END KEYS -->

## What it checks

**Live** (the watcher):

| What | When it tells you |
|---|---|
| A unit failed (user or system) | the first failure; then quiet for that unit for 6 h |
| A crash loop | 3 failures of one unit within 10 minutes; told once |
| A coredump | a new (tool, signal): an error |
| A new error signature | the first time a tool logs it (priority `err` or worse); again only after 6 h |

The tool is the user unit, else the unit, else the `SYSLOG_IDENTIFIER`. A finding from the watcher lasts an hour after a unit's last failure, a day for a new error.

**The sweep** (every 6 hours, 10 minutes after login, and `dhanvantari check`):

| Area | Check | Fix offered |
|---|---|---|
| units | failed user and system units | `systemctl [--user] restart UNIT` |
| units | running units with `NRestarts` ≥ 5 | (report) |
| vayu | `kosha doctor`'s findings | its suggestion |
| vayu | `vayu-verify`'s `FAIL` lines | its suggestion, when it has one |
| disk | `/` and `/home` over 85% (warning) or 95% (error) | (the findings below say what can go) |
| docker | untagged images | `docker image prune -f` |
| docker | unused images (reclaimable) | `docker image prune -a -f --filter until=720h` |
| docker | build cache | `docker builder prune -f` |
| docker | containers stopped over 30 days ago | `docker rm IDS` |
| docker | volumes no container uses | **never**: report only, they hold data |
| caches | pacman's cache (what `paccache` would free) | `paccache -rk2` and `paccache -ruk0`, as root |
| caches | yay / paru build folders untouched for 30 days | `find … -mtime +30 -exec rm -rf {} +` |
| caches | `~/.cache` folders over 2 GB untouched for 30 days | `rm -rf` that folder |
| caches | the journal over 1 GB | `journalctl --vacuum-size=500M`, as root |
| caches | core dumps over 1 GB | remove those older than a week, as root |
| memory | idle hogs: over 300 MB resident, under 0.1% of a CPU since the last sweep | restart its user service, when it has one |
| memory | memory pressure (`/proc/pressure/memory`) | (report) |
| memory | swap over 50% (warning) or 85% (error) | (report) |
| memory | the same daemon running twice | (report) |
| logs | each tool's errors and warnings per day | (the Logs tab and `dhanvantari logs`) |

Docker is never woken up: if `docker.service` isn't running (it's often socket-activated), Docker isn't checked.

## Configuration

Everything works without a config. `~/.config/dhanvantari/config.toml` (or `$DHANVANTARI_CONFIG`) overrides any of these:

```toml
[watch]
max_priority = 3            # journal lines at this priority or worse (3 = err)
batch_seconds = 30          # errors this close together make one notification
quiet_hours = 6             # quiet about a signature (or a unit) this long after telling
crash_failures = 3          # this many failures...
crash_window_minutes = 10   # ...within this window is a crash loop
new_error_hours = 24        # a new error stays a finding this long
unit_failed_hours = 1       # a failure or crash loop stays a finding this long after the last one
resume_minutes = 15         # on restart, read what was missed if it's this recent

[notify]
enabled = true
quiet_hours = ""            # e.g. "23:00-07:00": only errors notify then
app = "Dhanvantari"

[bar]
signal = 9                  # pkill -RTMIN+9 waybar after each change; 0: off

[units]
restart_warn = 5

[disk]
paths = ["/", "/home"]
warn_percent = 85
error_percent = 95

[docker]
enabled = true
reclaim_warn_gb = 10        # less than this is a note, not a warning
exited_days = 30
unused_image_days = 30

[caches]
big_gb = 2
untouched_days = 30
build_days = 30
build_warn_gb = 1
pacman_warn_gb = 2
journal_warn_gb = 1
coredump_warn_gb = 1
skip = []                   # ~/.cache folder names never to report

[memory]
hog_mb = 300
idle_cpu_percent = 0.1
allowlist = ["firefox", "zen", "chromium", "code", "zed", "nvim", "…"]   # replaces the default list
pressure_some_avg300 = 10.0
pressure_full_avg60 = 5.0
swap_warn_percent = 50
swap_error_percent = 85

[logs]
days = 14

[ignore]
patterns = ["^kosha:sangam:"]   # regexes on a finding's id or title: hidden like an ignore
```

State lives in `~/.local/state/dhanvantari/` (`findings.json`, `live.json`, `ignores.json`, `notified.json`, `trend.json`, `procs.json`, `journal.cursor`), every file written atomically. Diagnostics go to stderr, so the journal: `journalctl --user -u dhanvantari-watch -u dhanvantari-check` (or `vayu-logs dhanvantari-watch`).

## For AI agents

`dhanvantari mcp` is an MCP server on stdio with five tools: `status`, `findings`, `logs` (a tool's trend and recent lines), `check` (runs the sweep) and `fix` (opens the fix in dvarapala and waits for the user's answer). An agent never cleans by hand what Dhanvantari reports; it proposes the fix and the user approves it. In Vayu, vishvakarma registers it for every agent.

## Troubleshooting

- **No system units in the findings or logs.** You can't read the system journal: add yourself to `systemd-journal` (`dhanvantari doctor` says so).
- **Notifications have no buttons.** Your notification server doesn't do actions; `dhanvantari status` and the panel still have everything.
- **Fix does nothing.** `dvarapala` isn't installed, or you declined in its window: `dhanvantari fix ID` prints what happened to each command.
- **The bar doesn't change.** The module needs `"signal": 9` (or your `[bar] signal`), and waybar has to be running when Dhanvantari signals.
- **Something is reported that's fine for you.** `dhanvantari ignore ID`, or `[ignore] patterns`, or for an idle process `[memory] allowlist`.

## Development

```sh
python -m py_compile dhanvantari/*.py bin/dhanvantari tests/*.py
python -m unittest discover -s tests          # made-up data only
python3 scripts/keybinds.py                   # after changing dhanvantari/vim.py
python3 scripts/build-site.py                 # after changing README, CHANGELOG or docs/adr
DHANVANTARI_DEMO=1 bin/dhanvantari            # made-up findings
```

The core (`cli`, `watcher`, `checks`, `journal`, `store`, `fixes`, `notify`, `mcp`) is standard library only and never imports Vyom or GTK; `dhanvantari/panel.py` is the Vyom panel, loaded only by Vyom. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
