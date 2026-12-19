"""State on disk: ~/.local/state/dhanvantari/, every file JSON, written
atomically (a temporary file renamed over the old one), read-modify-write
under one lock so the watcher, the sweep, the CLI and the panel never lose
each other's changes.

    findings.json   the last sweep's findings and the resources it measured
    live.json       the watcher's memory: error signatures, unit failures, crash loops
    ignores.json    what you muted: {id or signature: {"at", "title"}}
    notified.json   what was already told: {id: severity}
    trend.json      per-tool errors and warnings per day
    procs.json      each big process's CPU time at the last sweep (for idle hogs)
    journal.cursor  where the log count stopped (journalctl --cursor-file)
"""
import contextlib
import fcntl
import json
import os
import time

from . import config, findings as F


def path(name):
    return os.path.join(config.state_dir(), name)


def load(name, default=None):
    try:
        with open(path(name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {} if default is None else default


def save(name, data):
    d = config.state_dir()
    os.makedirs(d, exist_ok=True)
    tmp = path(f".{name}.{os.getpid()}.tmp")
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path(name))


@contextlib.contextmanager
def locked():
    os.makedirs(config.state_dir(), exist_ok=True)
    with open(path(".lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)


def update(name, fn, default=None):
    """Read, change and write one file under the lock; returns fn's result."""
    with locked():
        data = load(name, default)
        out = fn(data)
        save(name, data)
        return out


# ------------------------------------------------------------------ the watcher's findings
def unit_fix(scope, unit, loop):
    sc = "--user " if scope == "user" else ""
    as_ = "user" if scope == "user" else "root"
    if loop:
        return F.fix(f"Stop {unit}'s restart loop; start it again once what it needs is up "
                     f"(journalctl {sc}-u {unit} -n 50 shows why it fails)",
                     F.cmd(f"systemctl {sc}stop {unit}", as_),
                     F.cmd(f"systemctl {sc}reset-failed {unit}", as_))
    return F.fix(f"Start {unit} again (journalctl {sc}-u {unit} -n 50 shows why it failed)",
                 F.cmd(f"systemctl {sc}restart {unit}", as_))


def watcher_findings(live, cfg, now=None):
    """Findings from what the watcher saw: crash loops and unit failures in
    the last hour, error signatures first seen in the last day. They expire
    by time when read, so nothing has to wake up to clear them."""
    now = now or time.time()
    w = cfg["watch"]
    out = []
    unit_keep = w["unit_failed_hours"] * 3600
    for key, u in (live.get("units") or {}).items():
        last = u.get("last", 0)
        if now - last > unit_keep or u.get("cleared", 0) >= last:
            continue
        scope, unit = u.get("scope", "user"), u.get("unit", key)
        loop = u.get("loop") or {}
        if u.get("looping"):
            n = loop.get("count", 0)
            out.append(F.finding(
                f"crashloop:{scope}:{unit}", "error", "units", f"{unit} is in a crash loop",
                f"It failed {n} times since {time.strftime('%H:%M', time.localtime(loop.get('since', last)))} "
                f"(last result: {u.get('result') or 'unknown'}). systemd restarts it each time, so it never "
                "stays down long enough to show as failed.", unit_fix(scope, unit, True),
                unit=unit, scope=scope, at=last))
        else:
            out.append(F.finding(
                f"failed:{scope}:{unit}", "error", "units", f"{unit} failed",
                f"Result: {u.get('result') or 'unknown'} at {time.strftime('%H:%M', time.localtime(last))}.",
                unit_fix(scope, unit, False), unit=unit, scope=scope, at=last))
    new_keep = w["new_error_hours"] * 3600
    for key, s in (live.get("signatures") or {}).items():
        if now - s.get("first", 0) > new_keep or now - s.get("last", 0) > new_keep or s.get("cleared", 0) >= s.get(
                "last", 0):
            continue
        core = s.get("kind") == "coredump"
        sev = "error" if core or int(s.get("priority", 3)) <= 2 else "warn"
        what = "crashed (core dump)" if core else "a new error"
        times = s.get("count", 1)
        out.append(F.finding(
            f"sig:{key}", sev, "logs", f"{s.get('tool', '?')}: {what}",
            (s.get("sample") or s.get("sig") or "") + (f"\n\nSeen {times} times since it first appeared "
                                                         f"{F.ago(s.get('first'), now)}." if times > 1 else ""),
            None, sig=key, tool=s.get("tool"), at=s.get("last")))
    return out


# ------------------------------------------------------------------ everything together
def current(cfg, now=None):
    """(shown, ignored, meta): every finding now, the sweep's and the
    watcher's, split by your ignores. meta: when the sweep last ran, the
    resources it measured."""
    from . import demo
    if config.demo():   # made-up findings; your ignores still apply (they only touch the state folder)
        shown, hidden = F.split_ignored(demo.findings(), load("ignores.json"), cfg["ignore"]["patterns"])
        return F.ordered(shown), F.ordered(hidden), demo.meta()
    sweep = load("findings.json")
    live = load("live.json")
    ignores = load("ignores.json")
    allf = list(sweep.get("findings") or []) + watcher_findings(live, cfg, now)
    shown, hidden = F.split_ignored(allf, ignores, cfg["ignore"]["patterns"])
    meta = {"checked": sweep.get("at"), "took": sweep.get("took"), "resources": sweep.get("resources") or {},
            "watching_since": live.get("started")}
    return F.ordered(shown), F.ordered(hidden), meta


def find(fid, cfg):
    shown, hidden, _ = current(cfg)
    for f in shown + hidden:
        if f["id"] == fid or f.get("sig") == fid:
            return f
    return None


def ignore(key, title=""):
    def go(d):
        d[key] = {"at": time.time(), "title": title}
    update("ignores.json", go)


def unignore(key=None):
    """Forget one ignore (or all with key None); returns what was removed."""
    def go(d):
        keys = list(d) if key is None else [k for k in d if k == key]
        for k in keys:
            d.pop(k)
        return keys
    return update("ignores.json", go)


def cleared(fid):
    """A fix ran for it: drop it until it shows up again."""
    if config.demo():
        return
    now = time.time()
    kind, _, rest = fid.partition(":")
    if kind in ("crashloop", "failed"):
        scope, _, unit = rest.partition(":")

        def go(d):
            u = (d.get("units") or {}).get(f"{scope}:{unit}")
            if u:
                u["cleared"] = now
        update("live.json", go)
    elif kind == "sig":
        def go(d):
            s = (d.get("signatures") or {}).get(rest)
            if s:
                s["cleared"] = now
        update("live.json", go)
    else:
        def go(d):
            d["findings"] = [f for f in d.get("findings") or [] if f.get("id") != fid]
        update("findings.json", go)
