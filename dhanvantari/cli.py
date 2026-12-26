"""dhanvantari: the desktop's health tracker. Standard library only; works
without Vyom.

  dhanvantari [status]            what's out of place now (default)
  dhanvantari check [--json] [--notify] [--only AREA,...]
                                  run the sweep now (units, vayu, disk, docker,
                                  caches, memory, logs); --notify tells you about
                                  new or worse findings
  dhanvantari watch               follow the journal (the user service runs this)
  dhanvantari logs [TOOL] [--days N]
                                  errors and warnings per tool per day; a tool's
                                  days and recent lines
  dhanvantari fix ID [--yes-dry-run]
                                  show a finding's fix, then send it to dvarapala
                                  for your approval (--yes-dry-run: only show it)
  dhanvantari ignore ID|SIG       mute a finding or an error signature
  dhanvantari unignore [ID|--all] list what's muted, or unmute
  dhanvantari bar                 one line of JSON for a waybar custom module
  dhanvantari doctor              is everything it needs in place?
  dhanvantari install [--print]   write and start the user units (--print: show them)
  dhanvantari uninstall           stop and remove them
  dhanvantari mcp                 an MCP server on stdio, for AI agents

Every fix is a proposal: it runs only after you approve it in dvarapala.
"""
import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import time

from . import VERSION, checks, config, findings as F, fixes, notify, store, term, units
from . import logs as L

log = logging.getLogger("dhanvantari")


def to_journal():
    """Is stderr the journal itself (not just a shell started under systemd)?"""
    js = os.environ.get("JOURNAL_STREAM", "")
    try:
        st = os.fstat(2)
        return js == f"{st.st_dev}:{st.st_ino}"
    except OSError:
        return False


class JournalFormat(logging.Formatter):
    """Under systemd, a <N> prefix gives each line its journal priority."""
    journal = to_journal()
    PRIO = {logging.DEBUG: 7, logging.INFO: 6, logging.WARNING: 4, logging.ERROR: 3, logging.CRITICAL: 2}

    def format(self, record):
        text = super().format(record)
        if self.journal:
            return "\n".join(f"<{self.PRIO.get(record.levelno, 6)}>{line}" for line in text.splitlines())
        return f"dhanvantari: {text}"


def setup_logging(verbose=False):
    h = logging.StreamHandler(sys.stderr)
    h.setFormatter(JournalFormat("%(message)s"))
    log.addHandler(h)
    log.setLevel(logging.DEBUG if verbose else logging.INFO if to_journal() else logging.WARNING)


# ===================================================================== status
def render_finding(f, paint, w):
    sev = f.get("severity", "info")
    mark = paint(term.SEV_MARK[sev], term.SEV_COLOR[sev])
    area = f.get("area", "")
    title = term.cut(f["title"], w - 8 - len(area))
    pad = w - 6 - term.width(title) - len(area)
    lines = [f"{mark} {title}{' ' * max(1, pad)}{paint(area, 'muted')}",
             "  " + paint(term.cut(f["id"], w - 8) + ("   fix available" if f.get("fix") else ""), "muted")]
    return lines


def headline(shown, hidden, paint):
    c = F.counts(shown)
    if not c["error"] and not c["warn"]:
        head = paint("● All well", "green")
    else:
        parts = []
        if c["error"]:
            parts.append(paint(f"● {c['error']} error{'s' * (c['error'] != 1)}", "red"))
        if c["warn"]:
            parts.append(paint(f"● {c['warn']} warning{'s' * (c['warn'] != 1)}", "yellow"))
        head = "  ".join(parts)
    rest = []
    if c["info"]:
        rest.append(f"{c['info']} note{'s' * (c['info'] != 1)}")
    if hidden:
        rest.append(f"{len(hidden)} ignored")
    return head + (paint("  ·  " + " · ".join(rest), "muted") if rest else "")


def cmd_status(a, cfg):
    shown, hidden, meta = store.current(cfg)
    if a.json:
        print(json.dumps({"findings": shown, "ignored": hidden, "checked": meta.get("checked"),
                          "counts": F.counts(shown)}, indent=1))
        return 0 if not any(f["severity"] == "error" for f in shown) else 1
    paint = term.Paint(False if a.plain else None)
    w = term.cols()
    lines = [headline(shown, hidden, paint), ""]
    for f in shown:
        lines += render_finding(f, paint, w)
    if not shown:
        lines = lines[:1]
    when = f"checked {F.ago(meta.get('checked'))}" if meta.get("checked") else "never checked"
    print(term.box("Dhanvantari", lines, paint, right=when, w=w))
    hints = ["dhanvantari fix ID", "dhanvantari check", "dhanvantari logs"]
    if shutil.which("vyom"):
        hints.append("vyom dhanvantari")
    print(paint("  " + "   ·   ".join(hints), "muted"))
    return 0


# ===================================================================== check
def save_sweep(found, resources, procs, only, took):
    def go(doc):
        keep = [f for f in doc.get("findings") or [] if only and f.get("check") not in only]
        doc["findings"] = keep + found
        res = doc.get("resources") or {}
        res.update(resources)
        doc["resources"] = res
        doc["at"] = time.time()
        doc["took"] = round(took, 1)
    if config.demo():
        return
    store.update("findings.json", go)
    if procs:
        store.save("procs.json", procs)


def tell_new(cfg):
    """After a sweep: one notification for what's new or worse (the
    watcher tells its own); remembers what it told."""
    shown, _, _ = store.current(cfg)
    sweep = [f for f in shown if f.get("check")]
    notified = store.load("notified.json")
    tell, after = F.to_notify(sweep, notified)   # (the watcher remembers what it told in live.json)
    store.save("notified.json", after)
    if not tell:
        return
    if len(tell) == 1:
        f = tell[0]
        p = notify.payload(f["title"], f.get("detail", "")[:300], f["severity"], [f["id"]], bool(f.get("fix")))
    else:
        body = "\n".join(f"• {f['title']}" for f in tell[:6]) + (f"\n• and {len(tell) - 6} more" if len(tell) > 6
                                                                  else "")
        p = notify.payload(f"{len(tell)} things need a look", body, F.worst(tell), [f["id"] for f in tell], False)
    notify.send(p, cfg)


def cmd_check(a, cfg):
    only = set(a.only.split(",")) if a.only else None
    if only:
        bad = only - {n for n, _ in checks.CHECKS}
        if bad:
            print(f"dhanvantari: no check named {', '.join(sorted(bad))} "
                  f"(there are {', '.join(n for n, _ in checks.CHECKS)})", file=sys.stderr)
            return 2
    t0 = time.monotonic()
    if not config.demo():
        found, res, procs = checks.sweep(cfg, only)
        save_sweep(found, res, procs if (not only or "memory" in only) else None, only, time.monotonic() - t0)
        if a.notify:
            tell_new(cfg)
        notify.signal_bar(cfg)
    if a.json:
        shown, hidden, meta = store.current(cfg)
        print(json.dumps({"findings": shown, "ignored": hidden, "resources": meta.get("resources"),
                          "checked": meta.get("checked")}, indent=1))
        return 0
    a.plain = False
    return cmd_status(a, cfg)


# ===================================================================== logs
def cmd_logs(a, cfg):
    paint = term.Paint()
    tr = L.trend()
    days = max(1, min(int(cfg["logs"]["days"]), a.days))
    w = term.cols()
    if a.tool:
        dc = tr.get(a.tool, {})
        rows = L.rows(dc, days)
        lines = []
        for r in rows:
            e, wn = r["errors"], r["warnings"]
            lines.append(f"{r['day']}   " + (paint(f"{e:>4} errors", "red") if e else paint(f"{e:>4} errors", "muted"))
                         + "   " + (paint(f"{wn:>4} warnings", "yellow") if wn else paint(f"{wn:>4} warnings",
                                                                                       "muted")))
        print(term.box(a.tool, lines, paint, right=f"last {days} days", w=w))
        recent = L.recent(a.tool, 30)
        if recent:
            print(term.box("Recent warnings and errors", recent.splitlines()[-30:], paint, w=w))
        else:
            print(paint("  Nothing at warning or worse in the last week.", "muted"))
        return 0
    table = L.table(tr, days)
    if not table:
        print(term.box("Logs", [paint("● No errors or warnings counted yet", "green"),
                                paint("The sweep counts them (dhanvantari check).", "muted")], paint, w=w))
        return 0
    name_w = min(24, max(len(r["tool"]) for r in table))
    lines = [paint(f"{'tool':<{name_w}}  today        {days}-day trend    errors  warnings", "muted")]
    for r in table:
        e, wn = r["today"]
        today = (paint(f"{e:>3}", "red") if e else paint(f"{e:>3}", "muted")) + " / " + \
                (paint(f"{wn:<4}", "yellow") if wn else paint(f"{wn:<4}", "muted"))
        spark = L.spark([x[1] + x[2] for x in r["series"]])
        lines.append(f"{term.cut(r['tool'], name_w):<{name_w}}  {today}   {spark:<{days}}   "
                     f"{r['errors']:>6}  {r['warnings']:>8}")
    print(term.box("Logs", lines, paint, right="errors / warnings", w=w))
    print(paint("  dhanvantari logs TOOL shows its days and recent lines", "muted"))
    return 0


# ===================================================================== fix
def cmd_fix(a, cfg):
    paint = term.Paint()
    f = store.find(a.id, cfg)
    if f is None:
        print(f"dhanvantari: no finding {a.id!r} (dhanvantari status lists them)", file=sys.stderr)
        return 2
    if not f.get("fix"):
        print(f"{f['title']}: nothing to fix automatically (report only).\n{f.get('detail', '')}")
        return 1
    fx = f["fix"]
    lines = [paint(f["title"], term.SEV_COLOR[f["severity"]]), fx.get("why", ""), ""]
    for c in fx["commands"]:
        who = paint("as root", "red") if c.get("as") == "root" else paint("as you", "muted")
        lines.append(paint(("# " if c.get("as") == "root" else "$ ") + c["cmd"], "peach") + "   " + who)
    print(term.box("Fix", lines, paint))
    req = fixes.request(f)
    if a.yes_dry_run or config.demo():
        print(paint("  Dry run: this is what dvarapala would get. Nothing was sent.", "muted"))
        print(json.dumps(req, indent=1))
        return 0
    print(paint("  Waiting for your approval in dvarapala's window…", "yellow"))
    code, result = fixes.send(req)
    color = "green" if code == 0 else "yellow" if code in (3, 4) else "red"
    print(paint("  " + fixes.OUTCOME.get(code, f"dvarapala exit {code}"), color))
    for r in result.get("results") or []:
        st = r.get("state", "?")
        c = {"ok": "green", "failed": "red", "declined": "muted", "skipped": "muted", "not_run": "muted"}.get(st)
        print(f"  {paint(st, c):<8} {r.get('command', '')}")
        out = (r.get("stdout") or r.get("stderr") or "").strip()
        if out:
            print(paint("    " + "\n    ".join(out.splitlines()[-6:]), "muted"))
    if result.get("error"):
        print(paint("  " + result["error"], "red"))
    if code == 0:
        store.cleared(f["id"])
        notify.signal_bar(cfg)
    return 0 if code == 0 else 1


# ===================================================================== ignore
def cmd_ignore(a, cfg):
    f = store.find(a.id, cfg)
    key = f["id"] if f else a.id
    store.ignore(key, f["title"] if f else "")
    notify.signal_bar(cfg)
    print(f"Ignored {key}" + (f" ({f['title']})" if f else "") + f". Undo: dhanvantari unignore {key}")
    return 0


def cmd_unignore(a, cfg):
    paint = term.Paint()
    if not a.id and not a.all:
        ig = store.load("ignores.json")
        if not ig:
            print("Nothing is ignored.")
            return 0
        lines = [f"{k}  " + paint(v.get("title", "") + f"  ({F.ago(v.get('at'))})", "muted") for k, v in ig.items()]
        print(term.box("Ignored", lines, paint))
        print(paint("  dhanvantari unignore ID (or --all) brings one back", "muted"))
        return 0
    removed = store.unignore(None if a.all else a.id)
    notify.signal_bar(cfg)
    if not removed:
        print(f"dhanvantari: {a.id!r} isn't ignored", file=sys.stderr)
        return 1
    print("Watching again: " + ", ".join(removed))
    return 0


def cmd_bar(a, cfg):
    shown, _, _ = store.current(cfg)
    print(json.dumps(notify.bar(shown, icon=not a.no_icon)))
    return 0


# ===================================================================== doctor
def doctor_rows(cfg):
    """[(state, what, note)]: state ok / warn / bad / off (optional, absent)."""
    rows = []

    def sh(*args):
        return checks.run(list(args), timeout=10)

    if shutil.which("systemctl"):
        _, act = sh("systemctl", "--user", "is-active", "dhanvantari-watch.service")
        rows.append(("ok" if act.strip() == "active" else "warn", "The watcher (dhanvantari-watch.service)",
                     act.strip() or "not installed: dhanvantari install"))
        _, en = sh("systemctl", "--user", "is-enabled", "dhanvantari-check.timer")
        rows.append(("ok" if en.strip() == "enabled" else "warn", "The sweep's timer (dhanvantari-check.timer)",
                     en.strip() or "not installed: dhanvantari install"))
    else:
        rows.append(("warn", "systemd", "no systemctl: run `dhanvantari watch` and `check` yourself"))
    try:
        p = subprocess.run(["journalctl", "-q", "--no-pager", "-n", "1", "--system", "-o", "cat"],
                           capture_output=True, text=True, timeout=10)
        sys_ok = bool(p.stdout.strip()) and "not seeing" not in p.stderr
        rows.append(("ok" if sys_ok else "warn", "The system journal",
                     "readable" if sys_ok else "only your own: add yourself to the systemd-journal group "
                                               "(or wheel) to see system units"))
    except (OSError, subprocess.TimeoutExpired):
        rows.append(("bad", "journalctl", "missing: Dhanvantari needs systemd's journal"))
    rows.append(("ok" if shutil.which("dvarapala") else "bad", "dvarapala (approves fixes)",
                 "found" if shutil.which("dvarapala") else "missing: fixes can't run without your approval window"))
    if shutil.which("notify-send"):
        caps = ""
        if shutil.which("gdbus"):
            _, caps = sh("gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications", "--object-path",
                         "/org/freedesktop/Notifications", "--method",
                         "org.freedesktop.Notifications.GetCapabilities")
        rows.append(("ok" if "'actions'" in caps else "warn", "Notifications",
                     "with buttons" if "'actions'" in caps else "no buttons (the server doesn't do actions)"
                     if caps else "no notification server answered"))
    else:
        rows.append(("bad", "notify-send", "missing (libnotify): no desktop notifications"))
    for cmd, what in (("docker", "Docker"), ("paccache", "paccache (pacman-contrib)"), ("vayu-verify", "vayu-verify"),
                      ("kosha", "kosha"), ("vyom", "Vyom (the panel)"), ("waybar", "waybar")):
        rows.append(("ok" if shutil.which(cmd) else "off", what, "found" if shutil.which(cmd) else "not installed "
                                                                                               "(optional)"))
    sweep = store.load("findings.json")
    rows.append(("ok" if sweep.get("at") else "warn", "Last sweep",
                 F.ago(sweep.get("at")) if sweep.get("at") else "never: dhanvantari check"))
    try:
        os.makedirs(config.state_dir(), exist_ok=True)
        ok = os.access(config.state_dir(), os.W_OK)
    except OSError:
        ok = False
    rows.append(("ok" if ok else "bad", "State folder", config.state_dir()))
    cp = config.config_path()
    rows.append(("ok", "Config", cp if os.path.exists(cp) else "defaults (no config.toml)"))
    return rows


def cmd_doctor(a, cfg):
    paint = term.Paint()
    rows = doctor_rows(cfg)
    if a.json:
        print(json.dumps([{"state": s, "what": w, "note": n} for s, w, n in rows], indent=1))
        return 1 if any(s == "bad" for s, _, _ in rows) else 0
    mark = {"ok": paint("●", "green"), "warn": paint("●", "yellow"), "bad": paint("●", "red"),
            "off": paint("○", "muted")}
    ww = max(len(w) for _, w, _ in rows)
    lines = [f"{mark[s]} {w:<{ww}}  {paint(n, 'muted')}" for s, w, n in rows]
    print(term.box("Dhanvantari doctor", lines, paint, right=f"v{VERSION}"))
    return 1 if any(s == "bad" for s, _, _ in rows) else 0


# ===================================================================== units
def exe_path():
    found = shutil.which("dhanvantari")
    if found:
        return os.path.realpath(found)
    return os.path.realpath(notify.BIN)


def cmd_install(a, cfg):
    exe = exe_path()
    if a.print:
        for name, text in units.texts(exe).items():
            print(f"# {os.path.join(units.unit_dir(), name)}\n{text}")
        return 0
    files = units.install(exe)
    print("Installed and started: " + ", ".join(files) + f" (in {units.unit_dir()})")
    print("Check it with: dhanvantari doctor")
    return 0


def cmd_uninstall(a, cfg):
    removed = units.uninstall()
    print("Removed: " + (", ".join(removed) if removed else "nothing (not installed)") +
          f". Your state stays in {config.state_dir()}.")
    return 0


# ===================================================================== main
def parser():
    p = argparse.ArgumentParser(prog="dhanvantari", description="The desktop's health tracker: watches every log, "
                                "sweeps units, disk, Docker, caches and memory, and proposes fixes you approve.",
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="Every fix runs only after you approve it in dvarapala.")
    p.add_argument("--version", action="version", version=f"dhanvantari {VERSION}")
    p.add_argument("-v", "--verbose", action="store_true", help="say more on stderr")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("status", help="what's out of place now (the default)")
    s.add_argument("--json", action="store_true")
    s.add_argument("--plain", action="store_true", help="no colour")
    s = sub.add_parser("check", help="run the sweep now")
    s.add_argument("--json", action="store_true")
    s.add_argument("--notify", action="store_true", help="notify about new or worse findings")
    s.add_argument("--only", metavar="AREA,...", help="only these checks: " + ", ".join(n for n, _ in checks.CHECKS))
    sub.add_parser("watch", help="follow the journal (what the user service runs)")
    s = sub.add_parser("logs", help="errors and warnings per tool per day")
    s.add_argument("tool", nargs="?")
    s.add_argument("--days", type=int, default=14)
    s = sub.add_parser("fix", help="send a finding's fix to dvarapala for your approval")
    s.add_argument("id")
    s.add_argument("--yes-dry-run", action="store_true", help="only print the commands and the request")
    s = sub.add_parser("ignore", help="mute a finding or an error signature")
    s.add_argument("id")
    s = sub.add_parser("unignore", help="list what's muted, or unmute")
    s.add_argument("id", nargs="?")
    s.add_argument("--all", action="store_true")
    s = sub.add_parser("bar", help="one line of JSON for waybar")
    s.add_argument("--no-icon", action="store_true", help="only the count, for a bar that draws its own icon")
    s = sub.add_parser("doctor", help="is everything it needs in place?")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("install", help="write and start the user units")
    s.add_argument("--print", action="store_true", help="only print them")
    sub.add_parser("uninstall", help="stop and remove the user units")
    sub.add_parser("mcp", help="an MCP server on stdio, for AI agents")
    s = sub.add_parser("_notify", help=argparse.SUPPRESS)
    s.add_argument("payload")
    return p


def user_path():
    """Put the user's own bin folders on PATH. systemd user units and some
    MCP clients start us with a bare PATH, and then kosha, vayu-verify and
    dvarapala (all in ~/.local/bin) looked missing: their checks were
    skipped without a word."""
    home = os.path.expanduser("~")
    have = os.environ.get("PATH", "").split(os.pathsep)
    extra = [d for d in (os.path.join(home, ".local", "bin"), "/usr/local/bin")
             if d not in have and os.path.isdir(d)]
    if extra:
        os.environ["PATH"] = os.pathsep.join(extra + [x for x in have if x])


def main(argv=None):
    user_path()
    a = parser().parse_args(argv)
    setup_logging(a.verbose)
    cfg = config.load()
    cmd = a.cmd or "status"
    if cmd == "status" and not hasattr(a, "json"):
        a.json, a.plain = False, False
    try:
        if cmd == "watch":
            from . import watcher
            return watcher.run(cfg)
        if cmd == "mcp":
            from . import mcp
            return mcp.serve(cfg)
        if cmd == "_notify":
            return notify.handle(json.loads(a.payload), cfg)
        return {"status": cmd_status, "check": cmd_check, "logs": cmd_logs, "fix": cmd_fix, "ignore": cmd_ignore,
                "unignore": cmd_unignore, "bar": cmd_bar, "doctor": cmd_doctor, "install": cmd_install,
                "uninstall": cmd_uninstall}[cmd](a, cfg)
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 0
