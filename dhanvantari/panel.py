"""Dhanvantari's Vyom panel: Now (what's out of place, worst first), Logs
(each tool's errors and warnings, a 14-day chart, its recent lines) and
Resources (disk, Docker, caches, memory).

It only reads the state the watcher and the sweep write; while it's open
a file monitor on that folder refreshes it (no polling). Changing anything
takes two steps: a fix asks here, then dvarapala shows the exact commands
and runs only what you approve; an ignore is undone with u.
"""
import logging
import os
import re
import subprocess
import sys

from gi.repository import Gio, GLib, Gtk
from vyom import Hint, Row, Section, ui, util
from vyom import Plugin as Base

from . import config, findings as F, fixes, logs as L, notify, store, vim

log = logging.getLogger("vyom.dhanvantari")

ICON = "\U000f05f6"            # heart with a pulse
SEV_COLOR = {"error": "red", "warn": "yellow", "info": "gray"}
SEV_WORD = {"error": "Error", "warn": "Warning", "info": "Note"}
AREA_ICON = {"units": "\U000f0493", "logs": "\U000f0219", "vayu": "\U000f0a0a", "disk": "\U000f02ca",
             "memory": "\U000f035b", "dhanvantari": ICON}
BIN = notify.BIN


def gb(n):
    return F.human_bytes(n or 0)


def short_line(line):
    """A journal line (short-iso) as "HH:MM:SS message": the date, zone and
    tag are the row's already."""
    m = re.match(r"^\d{4}-\d\d-\d\dT(\d\d:\d\d:\d\d)\S*\s+[^:]+?:\s(.*)$", line)
    return f"{m.group(1)}  {m.group(2)}" if m else line


class Chart(Gtk.Overlay):
    """14 days of errors (red, at the bottom) and warnings (yellow, on top)
    as rounded bars, in the theme's colours."""

    def __init__(self, series, height=84):
        super().__init__()
        self.series = series
        top = max([e + w for _, e, w in series] or [0]) or 1
        n = len(series)

        def layer(color, part):
            area = Gtk.DrawingArea(content_height=height, hexpand=True)
            area.add_css_class("drawn")
            area.add_css_class(f"t-{color}")

            def draw(_a, cr, w, h):
                c = area.get_color()
                gap = 4
                bw = max(3.0, (w - gap * (n - 1)) / max(1, n))
                for i, (_, e, wn) in enumerate(series):
                    lo, hi = (0, e) if part == "e" else (e, e + wn)
                    if hi <= lo:
                        if part == "e" and e + wn == 0:   # an empty day: a faint dot
                            cr.set_source_rgba(c.red, c.green, c.blue, 0.18)
                            ui._round_rect(cr, i * (bw + gap), h - 3, bw, 3, 1.5)
                            cr.fill()
                        continue
                    y0 = h - (h - 4) * hi / top
                    y1 = h - (h - 4) * lo / top
                    cr.set_source_rgba(c.red, c.green, c.blue, 0.95)
                    ui._round_rect(cr, i * (bw + gap), y0, bw, max(3, y1 - y0), min(4, bw / 2))
                    cr.fill()
            area.set_draw_func(draw)
            return area
        self.set_child(layer("red", "e"))
        self.add_overlay(layer("yellow", "w"))


class Plugin(Base):
    name, title, icon, color = "dhanvantari", "Health", ICON, "rose"
    placeholder = "Filter…"
    preview = True
    preview_width = 380
    modal = True                 # Vyom's vim keys (ADR 0008); dhanvantari/vim.py
    start_mode = "normal"        # a tool you manage with: stray typing changes nothing
    key_groups = vim.GROUPS
    tabs = [("now", "Now", "What's out of place, worst first"),  # noqa: RUF012
            ("logs", "Logs", "Each tool's errors and warnings, 14 days"),
            ("resources", "Resources", "Disk, Docker, caches, memory")]
    empty_text = "Nothing matches"

    HINTS = {  # noqa: RUF012
        "now": [Hint("Enter", "fix"), Hint("I", "ignore"), Hint("u", "undo"), Hint("c", "check now")],
        "logs": [Hint("Enter", "recent lines"), Hint("y y", "copy"), Hint("c", "check now")],
        "resources": [Hint("Enter", "fix"), Hint("I", "ignore"), Hint("c", "check now")],
    }

    def __init__(self, vyom, conf):
        super().__init__(vyom, conf)
        self.tab = "now"
        self.cfg = config.load()
        self.show_ignored = False
        self.undo = []               # ids you ignored here, newest last (u brings them back)
        self.lines = {}              # tool -> its recent journal lines (Enter on Logs)
        self.busy = ""               # "check" / "fix" while one runs
        self.monitor = None
        self.snapshot = ([], [], {})
        self.refresh_timer = None

    # ------------------------------------------------------------- opening
    def opened(self, args):
        super().opened(args)
        self.cfg = config.load()
        if args and args[0] in ("now", "logs", "resources"):
            self.select_tab(args[0])
        self.watch_state(True)

    def closed(self):
        self.watch_state(False)
        super().closed()

    def parked(self):
        self.watch_state(False)

    def unparked(self):
        self.watch_state(True)
        self.refresh()

    def watch_state(self, on):
        """While the panel shows, a change to the state folder (a sweep, the
        watcher, an ignore) refreshes it: the kernel tells us, nothing polls."""
        if not on:
            if self.monitor is not None:
                self.monitor.cancel()
                self.monitor = None
            return
        if self.monitor is not None or config.demo():
            return
        d = config.state_dir()
        os.makedirs(d, exist_ok=True)
        try:
            self.monitor = Gio.File.new_for_path(d).monitor_directory(Gio.FileMonitorFlags.NONE, None)
            self.monitor.connect("changed", self.state_changed)
        except GLib.Error as e:
            log.warning("can't watch %s: %s", d, e.message)

    def state_changed(self, _m, f, _o, event):
        if f.get_basename().startswith(".") or event not in (Gio.FileMonitorEvent.CHANGES_DONE_HINT,
                                                             Gio.FileMonitorEvent.CREATED,
                                                             Gio.FileMonitorEvent.MOVED_IN,
                                                             Gio.FileMonitorEvent.RENAMED):
            return
        if self.refresh_timer is None:
            def go():
                self.refresh_timer = None
                if self.panel:
                    self.panel.refresh_now(keep_selection=True)
                return False
            self.refresh_timer = GLib.timeout_add(250, go)

    def tab_changed(self, key):
        if self.panel:
            self.panel.refresh_hints()
        self.refresh()

    def tab_hints(self):
        return self.HINTS.get(self.tab, [])

    # ------------------------------------------------------------- the strip
    def build_strip(self):
        shown, hidden, meta = self.snapshot
        c = F.counts(shown)
        when = f"checked {F.ago(meta.get('checked'))}" if meta.get("checked") else "not checked yet"
        if self.busy == "check":
            when = "checking now…"
        if not c["error"] and not c["warn"]:
            head = ui.hbox(ui.label("All well", "hero-title"), ui.chip("Healthy", "green", "\U000f012c"), spacing=8)
            color = "green"
        else:
            head = ui.hbox(spacing=8)
            if c["error"]:
                head.append(ui.chip(f"{c['error']} error{'s' * (c['error'] != 1)}", "red", "\U000f0028"))
            if c["warn"]:
                head.append(ui.chip(f"{c['warn']} warning{'s' * (c['warn'] != 1)}", "yellow", "\U000f0026"))
            color = "red" if c["error"] else "yellow"
        sub = [when]
        if c["info"]:
            sub.append(f"{c['info']} note{'s' * (c['info'] != 1)}")
        if hidden:
            sub.append(f"{len(hidden)} ignored")
        text = ui.vbox(head, ui.label(" · ".join(sub), "hero-sub", xalign=0), spacing=4)
        text.set_hexpand(True)
        btn = ui.button("Check now", lambda: self.v_check(1, ""), icon="\U000f0450", key="c")
        btn.set_sensitive(self.busy != "check")
        return ui.hero(text, btn, color=color)

    # ------------------------------------------------------------- rows
    def search(self, query):
        self.snapshot = store.current(self.cfg)
        q = query.lower().split()

        def hit(*texts):
            t = " ".join(x for x in texts if x).lower()
            return all(w in t for w in q)
        if self.tab == "logs":
            return self.log_rows(hit)
        if self.tab == "resources":
            return self.resource_rows(hit)
        return self.finding_rows(hit, bool(q))

    def finding_row(self, f, ignored=False):
        detail = (f.get("detail") or "").split("\n", 1)[0]
        chips = []
        if f.get("fix") and not ignored:
            chips.append(("Fix", "peach"))
        if ignored:
            chips.append(("Ignored", "gray"))
        return Row(f["title"], detail, icon=AREA_ICON.get(f.get("area"), ICON),
                   color=SEV_COLOR[f.get("severity", "info")], data={"kind": "finding", "f": f, "ignored": ignored},
                   chips=chips, dim=ignored)

    def finding_rows(self, hit, filtering=False):
        shown, hidden, meta = self.snapshot
        out = []
        groups = [("error", "Needs you"), ("warn", "Worth a look"), ("info", "Notes")]
        for sev, title in groups:
            fs = [f for f in shown if f["severity"] == sev and hit(f["title"], f.get("detail"), f["id"], f["area"])]
            if fs:
                out.append(Section(title, len(fs), "Enter fixes" if sev != "info" else ""))
                out += [self.finding_row(f) for f in fs]
        if self.show_ignored:
            fs = [f for f in hidden if hit(f["title"], f["id"])]
            if fs:
                out.append(Section("Ignored", len(fs), "u brings back"))
                out += [self.finding_row(f, True) for f in fs]
        if not any(isinstance(r, Row) for r in out) and not filtering:
            out = [Row("All well", "Nothing is out of place. Dhanvantari keeps watching the logs.",
                       icon="\U000f012c", color="green", data={"kind": "allwell"})]
        return out

    def log_rows(self, hit):
        table = L.table(L.trend(), int(self.cfg["logs"]["days"]))
        out = []
        today = [r for r in table if r["today"][0] or r["today"][1]]
        quiet = [r for r in table if not (r["today"][0] or r["today"][1])]
        for title, rows, note in (("Today", today, "errors · warnings"), ("Earlier", quiet, "14 days")):
            rows = [r for r in rows if hit(r["tool"])]
            if not rows:
                continue
            out.append(Section(title, len(rows), note))
            for r in rows:
                e, w = r["today"]
                sub = (f"{e} error{'s' * (e != 1)} · {w} warning{'s' * (w != 1)} today" if title == "Today"
                       else f"{r['errors']} errors · {r['warnings']} warnings in {len(r['series'])} days")
                out.append(Row(r["tool"], sub, icon="\U000f0219",
                               color="red" if e else "yellow" if w else "gray",
                               meta=L.spark([x[1] + x[2] for x in r["series"]]),
                               meta_color="red" if e else "yellow" if w else "",
                               data={"kind": "tool", "row": r}))
        if not out:
            out = [Row("No errors or warnings counted", "The sweep counts each tool's logs (c checks now).",
                       icon="\U000f012c", color="green", data={"kind": "allwell"})]
        return out

    def resource_rows(self, hit):
        shown, hidden, meta = self.snapshot
        res = meta.get("resources") or {}
        by_id = {f["id"]: f for f in shown}
        out = []

        def add(section, rows):
            rows = [r for r in rows if hit(r.title, r.subtitle)]
            if rows:
                out.append(Section(section, "", ""))
                out.extend(rows)

        def frow(title, sub, icon, fid=None, color="gray", meta_text="", meta_color=""):
            f = by_id.get(fid) if fid else None
            if f:
                color = SEV_COLOR[f["severity"]]
            return Row(title, sub, icon=icon, color=color, meta=meta_text, meta_color=meta_color,
                       chips=[("Fix", "peach")] if f and f.get("fix") else None,
                       data={"kind": "finding", "f": f, "ignored": False} if f else {"kind": "res"})
        disks = []
        for d in res.get("disks") or []:
            pct = d.get("percent", 0)
            col = "red" if pct >= self.cfg["disk"]["error_percent"] else "yellow" if pct >= self.cfg["disk"][
                "warn_percent"] else "green"
            disks.append(frow(f"{d['path']}  {pct:.0f}% used", f"{gb(d['free'])} free of {gb(d['total'])}", "\U000f02ca",
                              f"disk:{d['path']}", col, f"{pct:.0f}%", col))
        add("Disk", disks)
        dk = res.get("docker") or {}
        drows = []
        if dk.get("running") is False:
            drows.append(frow("Docker isn't running", "Not started to look (it may be socket-activated)", "\U000f0868"))
        elif dk:
            df = dk.get("df") or {}
            img = df.get("Images") or {}
            drows.append(frow(f"Images: {gb(img.get('reclaim'))} reclaimable",
                              f"{img.get('total', 0)} images, {img.get('active', 0)} in use, {gb(img.get('size'))}",
                              "\U000f0868", "docker:images" if "docker:images" in by_id else "docker:dangling"))
            bc = df.get("Build Cache") or {}
            if bc.get("size"):
                drows.append(frow(f"Build cache: {gb(bc.get('reclaim'))} reclaimable", f"{gb(bc.get('size'))} in all",
                                  "\U000f0868", "docker:buildcache"))
            dv = dk.get("dangling_volumes") or {}
            drows.append(frow(f"Volumes no container uses: {dv.get('count', 0)}",
                              f"{gb(dv.get('size'))}; never removed for you (they hold data)", "\U000f0868",
                              "docker:volumes"))
        add("Docker", drows)
        ca = res.get("caches") or {}
        crows = []
        if "pacman" in ca:
            crows.append(frow(f"pacman: {gb(ca['pacman'].get('reclaim'))} reclaimable",
                              f"{gb(ca['pacman'].get('size'))} of packages", "\U000f03d3", "cache:pacman"))
        for name in ("yay", "paru"):
            if name in ca:
                crows.append(frow(f"{name}: {gb(ca[name].get('reclaim'))} in old build folders",
                                  f"{gb(ca[name].get('size'))} in all", "\U000f03d3", f"cache:{name}"))
        if "journal" in ca:
            crows.append(frow(f"Journal: {gb(ca['journal'].get('size'))}", "systemd's logs", "\U000f0219",
                              "cache:journal"))
        if "coredumps" in ca:
            crows.append(frow(f"Core dumps: {gb(ca['coredumps'].get('size'))}", "saved crashes", "\U000f0219",
                              "cache:coredumps"))
        for b in (ca.get("home_cache") or [])[:5]:
            crows.append(frow(f"~/.cache/{b['name']}: {gb(b['size'])}", "a program's cache", "\U000f024b",
                              f"cache:home:{b['name']}"))
        add("Caches", crows)
        me = res.get("memory") or {}
        mrows = []
        if me:
            mrows.append(frow(f"Memory: {gb(me.get('available'))} available", f"of {gb(me.get('total'))}",
                              "\U000f035b", "memory:pressure"))
            if me.get("swap_total"):
                mrows.append(frow(f"Swap: {gb(me.get('swap_used'))} used", f"of {gb(me.get('swap_total'))}",
                                  "\U000f035b", "memory:swap"))
            for h in me.get("hogs") or []:
                mrows.append(frow(f"{h['comm']}: {gb(h['rss'])}, idle", h.get("unit") or f"PID {h['pid']}",
                                  "\U000f035b", f"hog:{h['comm']}"))
        add("Memory", mrows)
        if not out:
            out = [Row("Nothing measured yet", "The sweep measures disk, Docker, caches and memory (c checks now).",
                       icon="\U000f02ca", color="gray", data={"kind": "res"})]
        return out

    # ------------------------------------------------------------- preview
    def build_preview(self, row):
        d = row.data or {}
        if d.get("kind") == "finding":
            return self.finding_preview(d["f"], d.get("ignored"))
        if d.get("kind") == "tool":
            return self.tool_preview(d["row"])
        if d.get("kind") == "allwell":
            _, _, meta = self.snapshot
            return ui.vbox(ui.title("All well"),
                           ui.body("Dhanvantari follows every log as it's written and sweeps units, disk, Docker, "
                                   "caches and memory every 6 hours. It tells you when something is out of place, "
                                   "and never changes anything without asking."),
                           ui.kv([("Last check", F.ago(meta.get("checked")) if meta.get("checked") else "not yet"),
                                  ("Watching since", F.ago(meta.get("watching_since"))
                                   if meta.get("watching_since") else "not running")]), spacing=12)
        return ui.vbox(ui.title(row.title), ui.meta(row.subtitle), spacing=10)

    def finding_preview(self, f, ignored):
        sev = f.get("severity", "info")
        head = ui.hbox(ui.chip(SEV_WORD[sev], SEV_COLOR[sev]), ui.chip(f.get("area", "").capitalize(), "gray"), spacing=6)
        parts = [head, ui.title(f["title"])]
        if f.get("detail"):
            parts.append(ui.body(f["detail"]))
        fx = f.get("fix")
        btns = []
        if fx and not ignored:
            cmds = ui.vbox(spacing=4)
            for line in fixes.describe(f):
                lbl = ui.mono(line)
                lbl.add_css_class("dhv-cmd")
                if line.startswith("#"):
                    lbl.add_css_class("root")
                cmds.append(lbl)
            note = "Runs only after you approve it in dvarapala"
            if any(c.get("as") == "root" for c in fx.get("commands", [])):
                note += " (root ones ask for your password)"
            parts.append(ui.soft(ui.section("The fix"), ui.body(fx.get("why", "")), cmds, ui.meta(note + "."),
                                 spacing=8))
            btns.append(ui.button("Fix", lambda: self.v_fix(1, ""), "primary", "\U000f0ad6", "Enter"))
        elif not ignored:
            parts.append(ui.meta("Nothing to fix for you here: it's reported so you know."))
        if ignored:
            btns.append(ui.button("Watch again", lambda: self.unignore_one(f), "", "\U000f0208", "u"))
        else:
            btns.append(ui.button("Ignore", lambda: self.v_ignore(1, ""), "", "\U000f0209", "I"))
        parts.append(ui.meta(f["id"]))
        parts.append(ui.hbox(*btns, spacing=8))
        return ui.vbox(*parts, spacing=12)

    def tool_preview(self, r):
        e, w = r["today"]
        parts = [ui.title(r["tool"]),
                 ui.hbox(ui.chip(f"{e} error{'s' * (e != 1)} today", "red" if e else "gray"),
                         ui.chip(f"{w} warning{'s' * (w != 1)} today", "yellow" if w else "gray"), spacing=6)]
        series = [(d, x, y) for d, x, y in r["series"]]
        chart = Chart(series)
        days = ui.hbox(ui.label(series[0][0][5:], "p-meta", xalign=0, hexpand=True),
                       ui.label("today", "p-meta", xalign=1))
        parts.append(ui.soft(ui.section(f"Last {len(series)} days", "", "red errors · yellow warnings"), chart, days,
                             spacing=6))
        text = self.lines.get(r["tool"])
        if text is None:
            parts.append(ui.meta("Enter shows its recent errors and warnings."))
        else:
            shown = text.splitlines()[-12:] or ["Nothing at warning or worse in the last week."]
            box = ui.mono("\n".join(short_line(x) for x in shown))
            parts.append(ui.soft(ui.section("Recent lines", len(text.splitlines()), "y y copies"), box, spacing=6))
        return ui.vbox(*parts, spacing=12)

    # ------------------------------------------------------------- acting
    def selected(self):
        row = self.panel.selected_row() if self.panel else None
        return row.data if row is not None and row.data else {}

    def activate(self, row, mods):
        d = row.data or {}
        if d.get("kind") == "tool":
            self.v_lines(1, "")
        elif d.get("kind") == "finding":
            if d.get("ignored"):
                self.unignore_one(d["f"])
            else:
                self.v_fix(1, "")
        return False

    def keys(self, tab):
        return vim.keys(tab)

    def v_fix(self, _n, _a):
        d = self.selected()
        f = d.get("f")
        if not f:
            self.set_status("Pick a finding first", "bad", 3)
            return
        if not f.get("fix"):
            self.set_status("This one has no fix: it's only reported", "bad", 4)
            return
        if self.busy:
            self.set_status("Wait for the one that's running", "bad", 3)
            return
        n = len(f["fix"]["commands"])
        root = any(c.get("as") == "root" for c in f["fix"]["commands"])
        self.confirm(f"Fix: {f['title']}?", lambda: self.run_fix(f),
                     detail=f"{n} command{'s' * (n != 1)} open in dvarapala's window; nothing runs until you tick "
                            f"and approve {'them' if n != 1 else 'it'} there" + (" (with your password)" if root
                                                                                   else "") + ".",
                     yes="Send to dvarapala")

    def run_fix(self, f):
        if config.demo():
            self.set_status(f"Demo: would send {len(f['fix']['commands'])} commands to dvarapala", "ok", 5)
            return
        self.busy = "fix"
        self.set_status("Waiting for your approval in dvarapala…")

        def work():
            p = subprocess.run([sys.executable, BIN, "fix", f["id"]], capture_output=True, text=True,
                               stdin=subprocess.DEVNULL, env=dict(os.environ, NO_COLOR="1"))
            return p.returncode

        def done(code):
            self.busy = ""
            if code == 0:
                self.set_status(f"Fixed: {f['title']}", "ok", 6)
            elif isinstance(code, int) and code == 1:
                self.set_status("Not fixed: declined, or a command failed (dhanvantari fix shows why)", "bad", 8)
            else:
                self.set_status(f"Couldn't fix: {code}", "bad", 8)
            if self.panel:
                self.panel.refresh_now(keep_selection=True)
        self.background(work, done)

    def v_ignore(self, _n, _a):
        f = self.selected().get("f")
        if not f or self.selected().get("ignored"):
            return
        store.ignore(f["id"], f["title"])
        self.undo.append((f["id"], f["title"]))
        notify.signal_bar(self.cfg)
        self.set_status(f"Ignored {f['title']} · u brings it back", "ok", 6)
        if self.panel:
            self.panel.refresh_now(keep_selection=False)

    def unignore_one(self, f):
        store.unignore(f["id"])
        self.undo = [u for u in self.undo if u[0] != f["id"]]
        notify.signal_bar(self.cfg)
        self.set_status(f"Watching {f['title']} again", "ok", 4)
        if self.panel:
            self.panel.refresh_now(keep_selection=True)

    def v_unignore(self, _n, arg):
        if arg == "all":
            n = len(store.load("ignores.json"))
            if not n:
                self.set_status("Nothing is ignored", None, 3)
                return

            def go():
                store.unignore(None)
                self.undo.clear()
                notify.signal_bar(self.cfg)
                self.set_status(f"Watching all {n} again", "ok", 4)
                if self.panel:
                    self.panel.refresh_now(keep_selection=True)
            self.confirm(f"Bring back all {n} ignored findings?", go, yes="Bring back")
            return
        if not self.undo:
            d = self.selected()
            if d.get("ignored"):
                self.unignore_one(d["f"])
            else:
                self.set_status("Nothing ignored here to bring back (Space u i shows the ignored)", None, 4)
            return
        fid, title = self.undo.pop()
        store.unignore(fid)
        notify.signal_bar(self.cfg)
        self.set_status(f"Watching {title} again", "ok", 4)
        if self.panel:
            self.panel.refresh_now(keep_selection=True)

    def v_show(self, _n, _arg):
        self.show_ignored = not self.show_ignored
        self.set_status("Showing the ignored ones" if self.show_ignored else "Hiding the ignored ones", None, 3)
        self.refresh()

    def v_check(self, _n, arg):
        if self.busy:
            return
        if config.demo():
            self.set_status("Demo: a sweep would run now", "ok", 4)
            return
        self.busy = "check"
        if self.panel:
            self.panel.refresh_strip()
        self.set_status("Checking units, disk, Docker, caches, memory and logs…")
        args = [sys.executable, BIN, "check"] + (["--only", arg] if arg else [])

        def work():
            return subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL).returncode

        def done(code):
            self.busy = ""
            self.set_status("Checked" if code == 0 else f"The check stopped (exit {code})", "ok" if code == 0
                            else "bad", 4)
            if self.panel:
                self.panel.refresh_now(keep_selection=True)
        self.background(work, done)

    def v_lines(self, _n, _a):
        d = self.selected()
        if d.get("kind") != "tool":
            return
        tool = d["row"]["tool"]
        self.set_status(f"Reading {tool}'s lines…")

        def done(text):
            self.lines[tool] = text if isinstance(text, str) else f"(couldn't read: {text})"
            self.set_status("", None)
            if self.panel:
                self.panel.update_preview()
        self.background(lambda: L.recent(tool, 40), done)

    def v_copy(self, _n, arg):
        d = self.selected()
        if arg == "lines":
            if d.get("kind") != "tool":
                return
            text = self.lines.get(d["row"]["tool"])
            if text is None:
                self.set_status("Enter first: it reads the lines", None, 3)
                return
        elif arg == "detail":
            f = d.get("f")
            if not f:
                return
            text = f"{f['title']}\n{f.get('detail', '')}"
        else:
            f = d.get("f")
            if not f or not f.get("fix"):
                self.set_status("No fix to copy", None, 3)
                return
            text = "\n".join(c["cmd"] for c in f["fix"]["commands"])
        util.copy(text)
        self.set_status("Copied", "ok", 2)

    def v_jump(self, n, arg):
        if not self.panel:
            return
        step = int(arg or 1)
        items = self.panel.items
        i = self.panel.sel
        for _ in range(max(1, n or 1)):
            j = i + step
            while 0 <= j < len(items):
                r = items[j][0]
                if isinstance(r, Row) and (r.data or {}).get("f", {}) and r.data["f"].get("severity") == "error":
                    i = j
                    break
                j += step
        self.panel.select(i)
