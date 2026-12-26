"""Telling you: desktop notifications with Fix, Ignore and Details, and the
waybar signal.

A notification with actions has to wait for your click (notify-send
--wait), so it's sent from a detached child (`dhanvantari _notify`, started
through `setsid -f`): the watcher and the sweep never wait on it.
"""
import json
import logging
import os
import shutil
import subprocess
import sys
import time

from . import config

log = logging.getLogger("dhanvantari")

URGENCY = {"error": "critical", "warn": "normal", "info": "low"}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bin", "dhanvantari")
LOGO = os.path.join(ROOT, "assets", "logo.svg")


def in_quiet_hours(spec, now=None):
    """spec "23:00-07:00" (may wrap past midnight); "" never."""
    if not spec or "-" not in spec:
        return False
    try:
        a, b = (int(x.split(":")[0]) * 60 + int((x.split(":") + ["0"])[1]) for x in spec.split("-", 1))
    except ValueError:
        return False
    t = time.localtime(now or time.time())
    m = t.tm_hour * 60 + t.tm_min
    return a <= m < b if a <= b else (m >= a or m < b)


def payload(title, body, severity, ids, fixable):
    """What the detached child gets: what to show and what the buttons act on."""
    return {"title": title, "body": body, "severity": severity, "ids": list(ids), "fixable": bool(fixable)}


def notify_args(p, app="Dhanvantari"):
    args = ["notify-send", "-a", app, "-u", URGENCY.get(p["severity"], "normal")]
    if os.path.exists(LOGO):
        args += ["-i", LOGO]
    if p.get("fixable") and len(p["ids"]) == 1:
        args += ["-A", "fix=Fix"]
    args += ["-A", "ignore=Ignore", "-A", "open=Details", "--wait", p["title"], p["body"]]
    return args


def send(p, cfg):
    """Shows one notification without waiting for it (False when it can't or
    mustn't: off, quiet hours for anything but errors, no notify-send)."""
    n = cfg["notify"]
    if not n.get("enabled", True):
        return False
    if in_quiet_hours(n.get("quiet_hours", "")) and p["severity"] != "error":
        log.info("quiet hours: not showing %r", p["title"])
        return False
    if not shutil.which("notify-send"):
        log.warning("no notify-send: %s: %s", p["title"], p["body"])
        return False
    child = [sys.executable, BIN, "_notify", json.dumps(p)]
    if shutil.which("setsid"):
        child = ["setsid", "-f"] + child
    try:
        proc = subprocess.Popen(child, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, start_new_session=True)
        if child[0] == "setsid":
            proc.wait(timeout=5)   # setsid -f returns at once; the notification lives on in its own process
    except (OSError, subprocess.TimeoutExpired) as e:
        log.error("couldn't send a notification: %s", e)
        return False
    return True


def handle(p, cfg):
    """In the detached child: show it, wait for a click, act on it."""
    from . import store
    try:
        out = subprocess.run(notify_args(p, cfg["notify"].get("app", "Dhanvantari")), capture_output=True,
                             text=True, timeout=24 * 3600).stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        log.error("notify-send: %s", e)
        return 1
    action = out.splitlines()[-1] if out else ""
    if action == "fix" and p["ids"]:
        return subprocess.call([sys.executable, BIN, "fix", p["ids"][0]])
    if action == "ignore":
        for fid in p["ids"]:
            f = store.find(fid, cfg)
            store.ignore(fid, f["title"] if f else "")
        signal_bar(cfg)
        return 0
    if action == "open":
        if shutil.which("vyom"):
            return subprocess.call(["vyom", "dhanvantari"])
        details = subprocess.run([sys.executable, BIN, "status", "--plain"], capture_output=True, text=True).stdout
        subprocess.run(["notify-send", "-a", cfg["notify"].get("app", "Dhanvantari"), "Dhanvantari",
                        details[:1500]])
    return 0


def signal_bar(cfg):
    """Tells waybar to re-run `dhanvantari bar` (its module has signal = n
    and no interval: it changes only when something changed)."""
    n = int(cfg["bar"].get("signal") or 0)
    if n <= 0 or config.demo() or not shutil.which("pkill"):
        return
    subprocess.run(["pkill", f"-RTMIN+{n}", "-x", "waybar"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def bar(shown, icon=True):
    """The waybar module's JSON: no text (the module hides) when all is well,
    else a dot and the count, class warn or error. icon=False: only the count,
    for a bar that draws its own icon."""
    from . import findings as F
    real = [f for f in shown if f.get("severity") in ("warn", "error")]
    if not real:
        return {"text": "", "class": "ok", "tooltip": "Dhanvantari: all well", "alt": "ok"}
    sev = F.worst(real)
    lines = [f"{'●' if f['severity'] == 'error' else '○'} {f['title']}" for f in real[:10]]
    if len(real) > 10:
        lines.append(f"and {len(real) - 10} more")
    c = F.counts(real)
    head = " · ".join(x for x in (f"{c['error']} error{'s' * (c['error'] != 1)}" if c["error"] else "",
                                  f"{c['warn']} warning{'s' * (c['warn'] != 1)}" if c["warn"] else "") if x)
    return {"text": f"● {len(real)}" if icon else str(len(real)), "class": sev, "alt": sev,
            "tooltip": f"Dhanvantari: {head}\n" + "\n".join(lines)}
