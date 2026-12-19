"""`dhanvantari install` / `uninstall`: the three systemd user units.

    dhanvantari-watch.service   the live watcher, for the whole session
    dhanvantari-check.service   one sweep (a oneshot)
    dhanvantari-check.timer     the sweep 10 minutes after you log in and every 6 hours
"""
import os
import shlex
import subprocess

from . import config

NAMES = ("dhanvantari-watch.service", "dhanvantari-check.service", "dhanvantari-check.timer")


def unit_dir():
    return os.path.join(config.xdg("XDG_CONFIG_HOME", "~/.config"), "systemd", "user")


def texts(exe):
    """{file name: contents} for the command at `exe` (an absolute path)."""
    q = shlex.quote(exe)
    return {
        "dhanvantari-watch.service": f"""\
# Written by `dhanvantari install`; `dhanvantari uninstall` removes it.
[Unit]
Description=Dhanvantari: watch the journal for failures, crash loops and new errors
Documentation=https://github.com/Theyashsawarkar/dhanvantari
PartOf=graphical-session.target
After=graphical-session.target
StartLimitIntervalSec=0

[Service]
ExecStart={q} watch
Restart=on-failure
RestartSec=2
RestartSteps=5
RestartMaxDelaySec=60
Nice=10

[Install]
WantedBy=graphical-session.target
""",
        "dhanvantari-check.service": f"""\
# Written by `dhanvantari install`; `dhanvantari uninstall` removes it.
[Unit]
Description=Dhanvantari: one health sweep (units, Vayu, disk, Docker, caches, memory, logs)
Documentation=https://github.com/Theyashsawarkar/dhanvantari

[Service]
Type=oneshot
ExecStart={q} check --notify
Nice=19
IOSchedulingClass=idle
""",
        "dhanvantari-check.timer": """\
# Written by `dhanvantari install`; `dhanvantari uninstall` removes it.
[Unit]
Description=Dhanvantari: a health sweep 10 minutes after login and every 6 hours

[Timer]
OnStartupSec=10min
OnCalendar=*-*-* 00/6:00:00
Persistent=true
AccuracySec=5min

[Install]
WantedBy=timers.target
""",
    }


def install(exe, run=subprocess.run, dry=False):
    d = unit_dir()
    files = texts(exe)
    if dry:
        return files
    os.makedirs(d, exist_ok=True)
    for name, text in files.items():
        tmp = os.path.join(d, f".{name}.tmp")
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, os.path.join(d, name))
    run(["systemctl", "--user", "daemon-reload"], check=False)
    run(["systemctl", "--user", "enable", "--now", "dhanvantari-watch.service", "dhanvantari-check.timer"], check=False)
    return files


def uninstall(run=subprocess.run):
    run(["systemctl", "--user", "disable", "--now", "dhanvantari-watch.service", "dhanvantari-check.timer"],
        check=False)
    removed = []
    for name in NAMES:
        p = os.path.join(unit_dir(), name)
        if os.path.exists(p):
            os.remove(p)
            removed.append(p)
    run(["systemctl", "--user", "daemon-reload"], check=False)
    return removed
