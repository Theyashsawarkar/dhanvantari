"""Reading the journal: which tool a line belongs to, its error signature,
the watcher's journalctl, and the per-tool counts.

Everything here is pure functions over journalctl's JSON (one object per
line), so the tests feed it made-up records.
"""
import json
import logging
import re
import time

log = logging.getLogger("dhanvantari")

# systemd's catalogue ids (journalctl --list-catalog)
UNIT_FAILED = "d9b373ed55a64feb8242e02dbe79a49c"     # "<unit>: Failed with result '...'."
COREDUMP = "fc2e22bc6ee647b6b90729ab34a250b1"        # systemd-coredump: "Process N (x) dumped core."
JOB_FAILED = "be02cf6855d2428ba40df7e9d022f03d"      # "Failed to start <unit>." (the same failure again)

FIELDS = ("MESSAGE", "PRIORITY", "MESSAGE_ID", "UNIT_RESULT", "USER_UNIT", "_SYSTEMD_USER_UNIT", "UNIT",
          "_SYSTEMD_UNIT", "SYSLOG_IDENTIFIER", "_COMM", "COREDUMP_UNIT", "COREDUMP_USER_UNIT", "COREDUMP_COMM",
          "COREDUMP_SIGNAL_NAME", "_UID")

_MANAGER = re.compile(r"^user@\d+\.service$|^user-runtime-dir@\d+\.service$|^init\.scope$")
_INSTANCE_ID = re.compile(r"@([0-9a-f]{6,}|\d+|[0-9a-f-]{36})$", re.I)
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_HEX = re.compile(r"\b0x[0-9a-f]+\b", re.I)
_LONGHEX = re.compile(r"\b(?=[0-9a-f]*\d)[0-9a-f]{8,}\b", re.I)
_PATH = re.compile(r"(?:(?<=[\s=:'\"(\[,])|^)(?:~|\.{1,2})?/[^\s'\":,()\[\]]+")
_NUM = re.compile(r"\d+")
_NUMS = re.compile(r"<n>(?:[.:,_-]<n>)+")
_SPACE = re.compile(r"\s+")


def unit_name(unit):
    """A unit as a tool's name: sarathi.service -> sarathi; a template's
    random instance (app-foo@3f2a9c.service) -> app-foo@."""
    if not unit:
        return ""
    base = unit[:-len(".service")] if unit.endswith(".service") else unit
    return _INSTANCE_ID.sub("@", base)


def is_real_unit(unit):
    return bool(unit) and not _MANAGER.match(unit) and not unit.endswith((".scope", ".slice"))


def tool_of(rec):
    """The tool a journal line is about: the user unit, else the unit, else
    SYSLOG_IDENTIFIER (else the command). Scopes (apps started by the
    session) and the managers themselves fall through to the identifier."""
    if rec.get("MESSAGE_ID") == COREDUMP:
        for k in ("COREDUMP_USER_UNIT", "COREDUMP_UNIT"):
            if is_real_unit(rec.get(k)):
                return unit_name(rec[k])
        return rec.get("COREDUMP_COMM") or "coredump"
    for k in ("USER_UNIT", "_SYSTEMD_USER_UNIT", "UNIT", "_SYSTEMD_UNIT"):
        if is_real_unit(rec.get(k)):
            return unit_name(rec[k])
    return rec.get("SYSLOG_IDENTIFIER") or rec.get("_COMM") or "unknown"


def normalise(message):
    """An error's signature: its first line with the things that change
    every time (numbers, hex, ids, paths) taken out, so the same error
    from the same tool is one signature however often it happens."""
    m = _ANSI.sub("", str(message or "")).strip().split("\n", 1)[0][:500]
    m = _UUID.sub("<id>", m)
    m = _HEX.sub("<hex>", m)
    m = _LONGHEX.sub("<id>", m)
    m = _PATH.sub("<path>", m)
    m = _NUM.sub("<n>", m)
    m = _NUMS.sub("<n>", m)
    return _SPACE.sub(" ", m).strip()[:200]


def message(rec):
    m = rec.get("MESSAGE", "")
    if isinstance(m, list):   # journalctl gives bytes that aren't UTF-8 as a list of numbers
        try:
            m = bytes(m).decode("utf-8", "replace")
        except (TypeError, ValueError):
            m = ""
    return str(m)


def when(rec):
    try:
        return int(rec["__REALTIME_TIMESTAMP"]) / 1e6
    except (KeyError, ValueError, TypeError):
        return time.time()


def event(rec):
    """One journal record as the watcher's event, or None to skip it.

    kind: unit-failed (scope, unit, result), coredump, or error."""
    mid = rec.get("MESSAGE_ID", "")
    msg = message(rec)
    at = when(rec)
    if mid == UNIT_FAILED:
        if rec.get("USER_UNIT"):
            scope, unit = "user", rec["USER_UNIT"]
        elif rec.get("UNIT"):
            scope, unit = "system", rec["UNIT"]
        else:
            m = re.match(r"^(\S+): Failed with result", msg)
            if not m:
                return None
            scope, unit = ("user" if rec.get("_SYSTEMD_USER_UNIT") or rec.get("_UID", "0") != "0" else "system",
                           m.group(1))
        result = rec.get("UNIT_RESULT") or (re.findall(r"'([^']+)'", msg) or [""])[0]
        return {"kind": "unit-failed", "scope": scope, "unit": unit, "tool": unit_name(unit), "result": result,
                "message": msg, "at": at, "priority": 3}
    if mid == JOB_FAILED:
        return None   # "Failed to start X." comes with X's own failure line
    if mid == COREDUMP:
        sig = rec.get("COREDUMP_SIGNAL_NAME") or ""
        comm = rec.get("COREDUMP_COMM") or "?"
        return {"kind": "coredump", "tool": tool_of(rec), "message": f"{comm} dumped core ({sig or 'signal'})",
                "sig": f"dumped core ({sig})", "at": at, "priority": 2}
    try:
        prio = int(rec.get("PRIORITY", 6))
    except ValueError:
        prio = 6
    if not msg.strip():
        return None
    return {"kind": "error", "tool": tool_of(rec), "message": msg.split("\n", 1)[0][:300],
            "sig": normalise(msg), "at": at, "priority": prio}


def parse_lines(text):
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            yield rec


# ------------------------------------------------------------------ the watcher's journalctl
def follow_args(max_priority=3, after_cursor=None):
    """journalctl that follows the system and user journals (one process:
    without --user it reads every journal you may read) for lines at
    max_priority or worse, plus systemd's unit-failure and coredump lines
    (those are warnings). A blocking read: nothing wakes while all is quiet."""
    args = ["journalctl", "--follow", "--output=json", "--output-fields=" + ",".join(FIELDS)]
    args += [f"--after-cursor={after_cursor}"] if after_cursor else ["--lines=0"]
    args += [f"PRIORITY={p}" for p in range(0, int(max_priority) + 1)]
    args += ["+", f"MESSAGE_ID={UNIT_FAILED}", f"MESSAGE_ID={COREDUMP}"]
    return args


# ------------------------------------------------------------------ counting per tool
def day_of(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


def count(records):
    """{tool: {day: [errors, warnings]}} from journal records (warnings and
    worse). Returns (counts, last cursor)."""
    out, cursor = {}, None
    for rec in records:
        cursor = rec.get("__CURSOR") or cursor
        try:
            prio = int(rec.get("PRIORITY", 6))
        except ValueError:
            continue
        if prio > 4:
            continue
        tool = tool_of(rec)
        day = day_of(when(rec))
        c = out.setdefault(tool, {}).setdefault(day, [0, 0])
        c[0 if prio <= 3 else 1] += 1
    return out, cursor


def merge_trend(trend, counts, keep_days=14, today=None):
    """Adds counts into the trend and drops days older than keep_days."""
    today = today or time.time()
    oldest = day_of(today - (keep_days - 1) * 86400)
    for tool, days in counts.items():
        t = trend.setdefault(tool, {})
        for day, (e, w) in days.items():
            c = t.setdefault(day, [0, 0])
            c[0] += e
            c[1] += w
    for tool in list(trend):
        for day in [d for d in trend[tool] if d < oldest]:
            del trend[tool][day]
        if not trend[tool]:
            del trend[tool]
    return trend


def series(days_counts, days=14, today=None):
    """[(day, errors, warnings)] for the last `days` days, oldest first."""
    today = today or time.time()
    out = []
    for i in range(days - 1, -1, -1):
        d = day_of(today - i * 86400)
        e, w = days_counts.get(d, [0, 0])
        out.append((d, e, w))
    return out


def update_counts(cursor_file, runner):
    """Reads the journal since the last count (journalctl --cursor-file:
    only what's new) and returns the new counts. The first time it starts
    at today's midnight and writes the cursor itself (journalctl won't
    take --since with --cursor-file). runner(args, timeout) -> (code, stdout)."""
    import os
    fields = "--output-fields=PRIORITY,USER_UNIT,_SYSTEMD_USER_UNIT,UNIT,_SYSTEMD_UNIT,SYSLOG_IDENTIFIER,_COMM," \
             "MESSAGE_ID,COREDUMP_UNIT,COREDUMP_USER_UNIT,COREDUMP_COMM"
    first = not os.path.exists(cursor_file)
    args = ["journalctl", "--no-pager", "-q", "--priority=warning", "--output=json", fields]
    args += ["--since=today"] if first else [f"--cursor-file={cursor_file}"]
    code, out = runner(args, timeout=300)
    if code not in (0, 1):
        log.warning("journalctl for the counts failed (exit %s)", code)
    counts, cursor = count(parse_lines(out or ""))
    if first:
        if cursor is None:   # nothing yet today: start from the newest line of any priority
            _, q = runner(["journalctl", "--no-pager", "-q", "-n", "1", "--output=json",
                           "--output-fields=PRIORITY"], timeout=30)
            cursor = next((r.get("__CURSOR") for r in parse_lines(q or "")), None)
        if cursor:
            with open(cursor_file, "w") as f:
                f.write(cursor)
    return counts


def recent_args(tool, lines=40, priority="warning", since=None):
    """journalctl for one tool's recent lines, matched the way vayu-logs
    does: its tag, or its unit (user or system); a template's instances by
    glob."""
    args = ["journalctl", "--no-pager", "-q", "--no-hostname", "-o", "short-iso", "-n", str(lines)]
    if priority:
        args.append(f"--priority={priority}")
    if since:
        args.append(f"--since={since}")
    if tool.endswith("@"):
        return args + [f"--user-unit={tool}*", f"--unit={tool}*"]
    unit = tool if "." in tool else tool + ".service"
    return args + [f"SYSLOG_IDENTIFIER={tool}", "+", f"_SYSTEMD_USER_UNIT={unit}", "+", f"USER_UNIT={unit}", "+",
                   f"_SYSTEMD_UNIT={unit}", "+", f"UNIT={unit}"]
