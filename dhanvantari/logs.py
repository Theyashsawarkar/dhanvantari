"""Every tool's errors and warnings per day (the trend the sweep keeps),
and a tool's recent lines from the journal."""
import subprocess
import time

from . import config, journal, store

BLOCKS = " ▁▂▃▄▅▆▇█"


def trend():
    if config.demo():
        from . import demo
        return demo.trend()
    return store.load("trend.json")


def rows(days_counts, days=14, today=None):
    return [{"day": d, "errors": e, "warnings": w} for d, e, w in journal.series(days_counts, days, today)]


def spark(values):
    """A sparkline in block characters (the font draws it: crisp at any size)."""
    top = max(values) if values else 0
    if top <= 0:
        return "·" * len(values)
    return "".join(BLOCKS[0 if v <= 0 else max(1, round(8 * v / top))] for v in values)


def table(tr, days=14, today=None):
    """[{tool, today: [e, w], errors, warnings, series}] with the busiest
    first (errors today, then errors in the period, then warnings)."""
    today = today or time.time()
    out = []
    for tool, dc in tr.items():
        s = journal.series(dc, days, today)
        e = sum(x[1] for x in s)
        w = sum(x[2] for x in s)
        if not e and not w:
            continue
        out.append({"tool": tool, "today": [s[-1][1], s[-1][2]], "errors": e, "warnings": w,
                    "series": [[x[0], x[1], x[2]] for x in s]})
    return sorted(out, key=lambda r: (-r["today"][0], -r["errors"], -r["today"][1], -r["warnings"], r["tool"]))


def recent(tool, lines=40, priority="warning", since="-7d"):
    if config.demo():
        from . import demo
        return demo.lines(tool)
    try:
        p = subprocess.run(journal.recent_args(tool, lines, priority, since), capture_output=True, text=True,
                           timeout=20)
        return p.stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"(couldn't read the journal: {e})"
