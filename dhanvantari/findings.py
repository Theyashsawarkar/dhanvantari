"""Findings: what Dhanvantari tells you about.

A finding is a plain dict, the same in the state files, the CLI's --json,
the MCP server and the panel:

    {"id": "docker:images", "severity": "warn", "area": "disk",
     "title": "Docker can free 36.2 GB", "detail": "...",
     "fix": {"why": "...", "commands": [{"as": "user", "cmd": "docker image prune -f"}]}}

severity is error, warn or info; fix is optional (some things are only
reported, like Docker volumes, which hold data).
"""
import hashlib
import re
import time

SEVERITIES = ("info", "warn", "error")
RANK = {s: i for i, s in enumerate(SEVERITIES)}
AREAS = ("units", "logs", "vayu", "disk", "memory", "dhanvantari")


def finding(fid, severity, area, title, detail="", fix=None, **extra):
    assert severity in RANK, severity
    f = {"id": fid, "severity": severity, "area": area, "title": title, "detail": detail}
    if fix:
        f["fix"] = fix
    f.update(extra)
    return f


def cmd(command, as_="user", cwd=None, why=""):
    c = {"as": as_, "cmd": command}
    if cwd:
        c["cwd"] = cwd
    if why:
        c["why"] = why
    return c


def fix(why, *commands):
    return {"why": why, "commands": list(commands)}


def short_hash(*parts, n=10):
    return hashlib.sha1("\0".join(parts).encode()).hexdigest()[:n]


def worst(findings):
    """The worst severity among them, or "" when there are none."""
    best = -1
    for f in findings:
        best = max(best, RANK.get(f.get("severity"), 0))
    return SEVERITIES[best] if best >= 0 else ""


def counts(findings):
    c = {s: 0 for s in SEVERITIES}
    for f in findings:
        c[f.get("severity", "info")] = c.get(f.get("severity", "info"), 0) + 1
    return c


def ordered(findings):
    """Worst first, then by area and title (a stable order for every view)."""
    return sorted(findings, key=lambda f: (-RANK.get(f.get("severity"), 0), f.get("area", ""), f.get("title", "")))


def is_ignored(f, ignores, patterns=()):
    if f.get("id") in ignores or (f.get("sig") and f["sig"] in ignores):
        return True
    for p in patterns:
        try:
            if re.search(p, f.get("id", "")) or re.search(p, f.get("title", "")):
                return True
        except re.error:
            continue
    return False


def split_ignored(findings, ignores, patterns=()):
    shown, hidden = [], []
    for f in findings:
        (hidden if is_ignored(f, ignores, patterns) else shown).append(f)
    return shown, hidden


def to_notify(current, notified, min_severity="warn"):
    """Which findings deserve a notification: new ones and ones that got
    worse since they were last told, never the same one twice.

    current: [finding] (ignored ones already left out); notified: {id:
    severity} from the last time. Returns (to_tell, new_notified): a finding
    that went away is forgotten, so if it comes back it's news again."""
    floor = RANK[min_severity]
    tell, after = [], {}
    for f in current:
        sev = f.get("severity", "info")
        before = notified.get(f["id"])
        if RANK[sev] < floor:
            if before is not None:      # it eased below the floor: keep what was told, so it can't flap
                after[f["id"]] = before
            continue
        if before is None or RANK[sev] > RANK.get(before, 0):
            tell.append(f)
            after[f["id"]] = sev
        else:
            after[f["id"]] = max(sev, before, key=lambda s: RANK.get(s, 0))
    return tell, after


def human_bytes(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1000
    return f"{n:.1f} TB"


def ago(t, now=None):
    if not t:
        return "never"
    s = max(0, int((now or time.time()) - t))
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} h ago"
    return f"{s // 86400} d ago"
