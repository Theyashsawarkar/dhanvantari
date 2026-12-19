"""The live watcher (`dhanvantari watch`): one journalctl, followed.

It reads errors, unit failures and coredumps as the journal gets them (a
blocking read, so with nothing happening nothing wakes), and decides:

- a unit failure: tell once (then quiet for that unit for quiet_hours);
- the same unit failing crash_failures times within crash_window_minutes:
  a crash loop, told once (systemd 262 logs a failure on every failed run,
  even when Restart= brings it back at once, so the count is reliable);
- a coredump or an error line: keyed on (tool, signature); a new signature
  is told once, then quiet for it for quiet_hours;
- everything arriving within batch_seconds of the first makes one
  notification.

The only timer is the batch's: after the first event, wait at most
batch_seconds, flush, then block again.
"""
import logging
import os
import selectors
import signal
import subprocess
import time

from . import config, findings as F, journal, notify, store

log = logging.getLogger("dhanvantari")

MAX_SIGNATURES = 2000


class Tracker:
    """The watcher's decisions, without any I/O (the tests drive it with
    made-up events and times). `live` is the persisted dict (live.json)."""

    def __init__(self, cfg, live, ignores=None):
        self.w = cfg["watch"]
        self.live = live
        live.setdefault("signatures", {})
        live.setdefault("units", {})
        self.ignores = ignores if ignores is not None else {}
        self.patterns = cfg.get("ignore", {}).get("patterns", [])
        self.pending = []          # alerts waiting for the batch to close
        self.batch_at = None       # when the batch closes
        self.save_at = None        # when the counts are written (they're kept even without an alert)

    # ---- times
    @property
    def batch(self):
        return float(self.w["batch_seconds"])

    @property
    def quiet(self):
        return float(self.w["quiet_hours"]) * 3600

    def deadline(self):
        ds = [d for d in (self.batch_at, self.save_at) if d is not None]
        return min(ds) if ds else None

    def _muted(self, fid, title="", sig=None):
        return F.is_ignored({"id": fid, "title": title, "sig": sig}, self.ignores, self.patterns)

    def _queue(self, alert, now):
        self.pending.append(alert)
        if self.batch_at is None:
            self.batch_at = now + self.batch

    # ---- events
    def feed(self, ev, now=None):
        now = ev.get("at") if now is None else now
        if self.save_at is None:
            self.save_at = now + self.batch
        if ev["kind"] == "unit-failed":
            self._unit_failed(ev, now)
        else:
            self._signature(ev, now)

    def _unit_failed(self, ev, now):
        key = f"{ev['scope']}:{ev['unit']}"
        u = self.live["units"].setdefault(key, {"unit": ev["unit"], "scope": ev["scope"], "failures": [],
                                                "total": 0})
        window = float(self.w["crash_window_minutes"]) * 60
        u["failures"] = [t for t in u["failures"] if now - t <= window] + [now]
        u["total"] = u.get("total", 0) + 1
        u["last"] = now
        u["result"] = ev.get("result", "")
        loop_id, fail_id = f"crashloop:{key}", f"failed:{key}"
        if len(u["failures"]) >= int(self.w["crash_failures"]):
            loop = u.get("loop") or {}
            if not u.get("looping"):
                loop = {"since": u["failures"][0], "count": 0, "escalated": loop.get("escalated", 0)}
            u["looping"] = True
            loop["count"] = loop.get("count", 0) + (len(u["failures"]) if loop.get("count", 0) == 0 else 1)
            loop["last"] = now
            u["loop"] = loop
            if now - loop.get("escalated", 0) > self.quiet and not self._muted(loop_id, ev["unit"]):
                loop["escalated"] = now
                u["alerted"] = now
                # the loop supersedes a plain failure still waiting in this batch
                self.pending = [a for a in self.pending if a["id"] != fail_id]
                self._queue({"id": loop_id, "severity": "error", "fixable": True,
                             "title": f"{ev['unit']} is in a crash loop",
                             "body": f"It failed {len(u['failures'])} times in "
                                     f"{int(self.w['crash_window_minutes'])} minutes "
                                     f"({u['result'] or 'failed'}); systemd keeps restarting it."}, now)
            return
        u["looping"] = False
        if now - u.get("alerted", 0) > self.quiet and not self._muted(fail_id, ev["unit"]):
            u["alerted"] = now
            self._queue({"id": fail_id, "severity": "error", "fixable": True, "title": f"{ev['unit']} failed",
                         "body": f"Result: {u['result'] or 'unknown'}."}, now)

    def _signature(self, ev, now):
        key = F.short_hash(ev["tool"], ev["sig"], n=12)
        sigs = self.live["signatures"]
        s = sigs.get(key)
        if s is None:
            s = sigs[key] = {"tool": ev["tool"], "sig": ev["sig"], "first": now, "count": 0, "kind": ev["kind"]}
        s["count"] += 1
        s["last"] = now
        s["sample"] = ev["message"]
        s["priority"] = min(int(s.get("priority", 7)), int(ev.get("priority", 3)))
        fid = f"sig:{key}"
        if self._muted(fid, f"{ev['tool']}: {ev['sig']}", key):
            return
        # a tool already in a crash loop: its errors are the loop, already told
        for u in self.live["units"].values():
            if u.get("looping") and journal.unit_name(u.get("unit", "")) == ev["tool"]:
                return
        if now - s.get("alerted", 0) > self.quiet:
            s["alerted"] = now
            core = ev["kind"] == "coredump"
            self._queue({"id": fid, "severity": "error" if core or s["priority"] <= 2 else "warn", "fixable": False,
                         "title": f"{ev['tool']} crashed" if core else f"{ev['tool']}: a new error",
                         "body": ev["message"][:300]}, now)

    # ---- the batch
    def tick(self, now):
        """Past a deadline: (notification payload or None, save?)."""
        note, save = None, False
        if self.batch_at is not None and now >= self.batch_at:
            note = self.flush()
            save = True
        if self.save_at is not None and now >= self.save_at:
            save = True
        if save:
            self.save_at = None
            self.prune(now)
        return note, save

    def flush(self):
        alerts, self.pending, self.batch_at = self.pending, [], None
        if not alerts:
            return None
        sev = F.worst(alerts)
        if len(alerts) == 1:
            a = alerts[0]
            return notify.payload(a["title"], a["body"], a["severity"], [a["id"]], a.get("fixable"))
        titles = [a["title"] for a in alerts]
        body = "\n".join(f"• {t}" for t in titles[:6]) + (f"\n• and {len(titles) - 6} more" if len(titles) > 6 else "")
        return notify.payload(f"{len(alerts)} problems", body, sev, [a["id"] for a in alerts], False)

    def prune(self, now):
        sigs = self.live["signatures"]
        old = now - 14 * 86400
        for k in [k for k, s in sigs.items() if s.get("last", 0) < old]:
            del sigs[k]
        if len(sigs) > MAX_SIGNATURES:
            for k in sorted(sigs, key=lambda k: sigs[k].get("last", 0))[:len(sigs) - MAX_SIGNATURES]:
                del sigs[k]
        units = self.live["units"]
        for k in [k for k, u in units.items() if u.get("last", 0) < old]:
            del units[k]


def resume_cursor(live, cfg, now=None):
    """Where to start: after the last line read, if it's recent (a restart
    of the watcher misses nothing); else only what comes next."""
    cur, at = live.get("cursor"), live.get("cursor_at", 0)
    if cur and (now or time.time()) - at <= cfg["watch"]["resume_minutes"] * 60:
        return cur
    return None


def run(cfg):
    """The watcher's main loop; returns the exit code (non-zero lets
    systemd restart it)."""
    if config.demo():
        log.info("demo mode: not watching")
        return 0
    live = store.load("live.json")
    live["started"] = time.time()
    args = journal.follow_args(cfg["watch"]["max_priority"], resume_cursor(live, cfg))
    log.info("watching the journal (%s)", " ".join(args[3:]))
    try:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=None, stdin=subprocess.DEVNULL)
    except OSError as e:
        log.error("can't run journalctl: %s", e)
        return 1
    stop = {"now": False}

    def on_term(*_):
        stop["now"] = True
        proc.terminate()
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)

    tracker = Tracker(cfg, live, store.load("ignores.json"))
    sel = selectors.DefaultSelector()
    fd = proc.stdout.fileno()
    sel.register(fd, selectors.EVENT_READ)
    buf = b""
    code = 0

    def persist():
        def merge(disk):
            # keep fields others wrote (a fix's "cleared"), take ours for the rest
            for part in ("signatures", "units"):
                theirs = disk.get(part) or {}
                for k, v in tracker.live[part].items():
                    if "cleared" in theirs.get(k, {}):
                        v["cleared"] = max(v.get("cleared", 0), theirs[k]["cleared"])
            disk.clear()
            disk.update(tracker.live)
        store.update("live.json", merge)

    try:
        while not stop["now"]:
            d = tracker.deadline()
            timeout = None if d is None else max(0.0, d - time.time())
            ready = sel.select(timeout)
            if ready:
                try:
                    chunk = os.read(fd, 65536)
                except InterruptedError:
                    continue
                if not chunk:
                    if not stop["now"]:
                        log.error("journalctl stopped (exit %s)", proc.poll())
                        code = 1
                    break
                buf += chunk
                *lines, buf = buf.split(b"\n")
                if lines:
                    tracker.ignores = store.load("ignores.json")   # you may have muted something meanwhile
                for rec in journal.parse_lines(b"\n".join(lines).decode("utf-8", "replace")):
                    live["cursor"], live["cursor_at"] = rec.get("__CURSOR"), time.time()
                    ev = journal.event(rec)
                    if ev is not None:
                        tracker.feed(ev, time.time())
            note, save = tracker.tick(time.time())
            if save:
                persist()
            if note is not None:
                log.info("telling: %s", note["title"])
                notify.send(note, cfg)
                notify.signal_bar(cfg)
    finally:
        try:
            persist()
        except OSError as e:
            log.error("couldn't save the watcher's state: %s", e)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
    return code
