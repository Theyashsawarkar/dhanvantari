"""Dhanvantari's vim keys, as data. It opens in NORMAL mode (you manage
with it; stray typing changes nothing), `/` types a filter. The modes,
counts, which-key strip, help (?) and palette (Space Space) are Vyom's
(vyom/keys.py, Vyom ADR 0008). Space groups follow Vayu's shared letters
(y copy, u toggles); x (fix), i (ignore) and c (check) are Dhanvantari's own.

An action "verb:arg" runs Plugin.v_<verb>(count, arg) in
dhanvantari/panel.py. Nothing changes without a second step: a fix asks here
first, then dvarapala asks again; an ignore is undone with u.
"""
from vyom.keys import Bind

B = Bind
GROUPS = {" x": "fix", " i": "ignore", " c": "check"}
FINDINGS = {"now", "resources"}

NOW = [
    B("<CR>", "fix", "Fix the selected finding (asks first; you approve the commands in dvarapala)", when=FINDINGS),
    B("I", "ignore", "Ignore the selected finding (u brings it back)", when=FINDINGS),
    B("u", "unignore", "Bring back the last finding you ignored", when=FINDINGS),
    B("c", "check", "Check everything now (the sweep)"),
    B("yy", "copy:fix", "Copy the selected finding's fix commands", when=FINDINGS),
    B("]e", "jump:1", "Jump to the next error", when="now"),
    B("[e", "jump:-1", "Jump to the previous error", when="now"),
]

LOGS = [
    B("<CR>", "lines", "Show the selected tool's recent errors and warnings", when="logs"),
    B("yy", "copy:lines", "Copy the selected tool's recent lines", when="logs"),
]

LEADER = [
    B(" xx", "fix", "Fix the selected finding (asks first; you approve the commands in dvarapala)", when=FINDINGS),
    B(" ii", "ignore", "Ignore the selected finding (u brings it back)", when=FINDINGS),
    B(" iu", "unignore", "Bring back the last finding you ignored", when=FINDINGS),
    B(" ia", "unignore:all", "Bring back every ignored finding (asks first)", when=FINDINGS),
    B(" ui", "show:ignored", "Show or hide the ignored findings", when=FINDINGS),
    B(" cc", "check", "Check everything now (the sweep)"),
    B(" cl", "check:logs", "Count the logs now (only the log sweep)"),
    B(" yy", "copy:fix", "Copy the selected finding's fix commands", when=FINDINGS),
    B(" yd", "copy:detail", "Copy the selected finding's details", when=FINDINGS),
    B(" yl", "copy:lines", "Copy the selected tool's recent lines", when="logs"),
]

SECTIONS = [
    ("health", "normal", "Now and Resources (Dhanvantari opens in normal mode; `/` types a filter)", NOW),
    ("health logs", "normal", "Logs", LOGS),
    ("health leader", "normal", "Leader (Space)", LEADER),
]


def keys(_tab):
    return NOW + LOGS + LEADER
