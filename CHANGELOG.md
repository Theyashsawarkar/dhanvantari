# Changelog

Newest first. Releases are tags (`vX.Y.Z`).

## Unreleased

- `dhanvantari bar --no-icon`: only the count, for a bar that draws its own icon.

## v0.1.2 -- 2026-12-19

- **A tool with two kosha findings showed up as a tool named "├".** `kosha
  doctor` lists several findings of one package as a tree (`├ ...` then
  `╰ ...`); each line is now read as that package's finding.

## v0.1.1 -- 2026-12-19

- **The sweep's timer skipped kosha and vayu-verify without a word.** systemd
  starts user units with a bare PATH, so commands in `~/.local/bin` looked
  missing and their checks were left out. Dhanvantari now puts
  `~/.local/bin` (and `/usr/local/bin`) on its own PATH when they aren't there.

## v0.1.0 -- 2026-12-19

The first release: the desktop's health tracker.

- **The watcher** (`dhanvantari watch`, the user service `dhanvantari-watch.service`): one `journalctl --follow` over the system and user journals, for lines at `err` or worse and systemd's unit-failure and coredump lines. A blocking read: with nothing happening, nothing wakes.
- **Crash loops**: 3 failures of one unit within 10 minutes, told once, even when `Restart=` brings it back each time and it never shows as failed.
- **New error signatures per tool**: numbers, hex, ids and paths taken out of the message; told once, then quiet for 6 hours. Errors arriving within 30 seconds make one notification. The counts are kept.
- **The sweep** (`dhanvantari check`, on `dhanvantari-check.timer`: 10 minutes after login and every 6 hours, `Persistent=true`): failed and restarting units, `kosha doctor` and `vayu-verify`, disk use, Docker's reclaimable space (untagged and unused images, build cache, containers stopped over 30 days ago; volumes reported, never removed), pacman's and yay's caches, big untouched `~/.cache` folders, the journal and core dumps, idle memory hogs, memory pressure, swap, duplicate daemons, and every tool's errors and warnings per day (14 days, read incrementally with `--cursor-file`).
- **Fixes you approve**: `dhanvantari fix ID` shows the exact commands and sends them to dvarapala; nothing runs until you approve it. Never automatic.
- **Notifications** with Fix, Ignore and Details, from a detached child so nothing waits on them; only new or worse findings notify.
- `dhanvantari bar` for a waybar module (hidden when all is well), refreshed by `pkill -RTMIN+9 waybar`, not an interval.
- `status`, `logs`, `ignore`, `unignore`, `doctor`, `install` / `uninstall`, and `mcp` (an MCP server: status, findings, logs, check, fix).
- **The Vyom panel**: Now, Logs (a 14-day chart and recent lines per tool) and Resources; vim keys, normal mode first, every fix asked twice (here, then in dvarapala), every ignore undone with `u`.
- `DHANVANTARI_DEMO=1`: made-up data for screenshots and trying it out.
