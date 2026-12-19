"""Dhanvantari (धन्वन्तरि, physician of the gods): the desktop's health
tracker. It watches every log, sweeps units, disk, Docker, caches and
memory, tells you what's out of place, and proposes fixes you approve.

The core modules (cli, watcher, checks, journal, store...) are standard
library only and import without Vyom or GTK. `Plugin`, the Vyom panel, is
loaded only when Vyom asks for it (dhanvantari/panel.py imports vyom and gi).
"""
VERSION = "0.1.1"

# KEYBINDS (generated from dhanvantari/vim.py by scripts/keybinds.py; don't edit by hand)
# keybind: Vyom/health:normal | Enter | Fix the selected finding (asks first; you approve the commands in dvarapala)
# keybind: Vyom/health:normal | I | Ignore the selected finding (u brings it back)
# keybind: Vyom/health:normal | u | Bring back the last finding you ignored
# keybind: Vyom/health:normal | c | Check everything now (the sweep)
# keybind: Vyom/health:normal | y y | Copy the selected finding's fix commands
# keybind: Vyom/health:normal | ] e | Jump to the next error
# keybind: Vyom/health:normal | [ e | Jump to the previous error
# keybind: Vyom/health logs:normal | Enter | Show the selected tool's recent errors and warnings
# keybind: Vyom/health logs:normal | y y | Copy the selected tool's recent lines
# keybind: Vyom/health leader:normal | Space x x | Fix the selected finding (asks first; you approve the commands in dvarapala)
# keybind: Vyom/health leader:normal | Space i i | Ignore the selected finding (u brings it back)
# keybind: Vyom/health leader:normal | Space i u | Bring back the last finding you ignored
# keybind: Vyom/health leader:normal | Space i a | Bring back every ignored finding (asks first)
# keybind: Vyom/health leader:normal | Space u i | Show or hide the ignored findings
# keybind: Vyom/health leader:normal | Space c c | Check everything now (the sweep)
# keybind: Vyom/health leader:normal | Space c l | Count the logs now (only the log sweep)
# keybind: Vyom/health leader:normal | Space y y | Copy the selected finding's fix commands
# keybind: Vyom/health leader:normal | Space y d | Copy the selected finding's details
# keybind: Vyom/health leader:normal | Space y l | Copy the selected tool's recent lines
# keybind-group: Vyom/health | Space x | Fix
# keybind-group: Vyom/health | Space i | Ignore
# keybind-group: Vyom/health | Space c | Check
# END KEYBINDS


def __getattr__(name):
    if name == "Plugin":
        from .panel import Plugin
        return Plugin
    raise AttributeError(name)
