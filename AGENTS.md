# dhanvantari -- notes for AI agents (same as CLAUDE.md)

The desktop's health tracker: a standard-library command (`bin/dhanvantari`), a user service that follows the journal, a sweep on a timer, and a Vyom panel. Its own repo per Vayu's plugin rule (github.com/Theyashsawarkar/vayu, CLAUDE.md "Plugins"); it must work on any systemd desktop without Vyom or Vayu.

- **Never fix or clean anything automatically** (ADR 4). A fix is data (`{why, commands: [{as, cmd}]}`) and runs only through dvarapala, after the user approves it. Docker volumes are reported, never fixed.
- **No polling, no idle wakeups** (ADR 3): the watcher blocks on `journalctl --follow`; its only timer is a pending batch. Findings expire by time when read.
- The core modules (`cli`, `watcher`, `checks`, `journal`, `store`, `fixes`, `notify`, `logs`, `mcp`, `units`, `term`, `config`, `findings`, `demo`) are stdlib only and never import vyom or gi; `dhanvantari/__init__.py` loads `panel.py` lazily (`Plugin`). In the panel, `search()` runs in a worker thread and must not touch widgets; slow work (a sweep, a fix) runs the command through `self.background()`.
- State: `~/.local/state/dhanvantari/`, written with `store.save` / `store.update` (atomic, locked). Diagnostics go to stderr (the journal), never a log file of our own.
- Terminal output: rounded corners only (`╭╮╰╯`), colour only for meaning (red error, yellow waiting on you, green fine, muted secondary).
- Keys live in `dhanvantari/vim.py`; `python3 scripts/keybinds.py` writes the `# keybind:` lines and the README's key table (CI checks them).
- Tests: `python -m unittest discover -s tests`, made-up data only (no real names, hosts or messages). `python -m py_compile dhanvantari/*.py bin/dhanvantari tests/*.py` must pass.
- Test the panel in a headless sway with its own D-Bus (`dbus-run-session`, `WLR_BACKENDS=headless`, `grim`, `wtype -s 250`), with `DHANVANTARI_DEMO=1` for screenshots. Never on the user's desktop; never `swaymsg exit`.
- Every change: a CHANGELOG.md entry; releases are tags with `VERSION` (dhanvantari/__init__.py) and `version` (plugin.toml) bumped together. The website (docs/) is generated: after changing README.md, CHANGELOG.md or docs/adr/, run `python3 scripts/build-site.py` and commit docs/. A significant design decision gets a new ADR.
