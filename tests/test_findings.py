import io
import json
import os
import stat
import unittest

from helpers import StateCase

from dhanvantari import findings as F, fixes, mcp, notify, store, units


def f(fid, sev, fix=None):
    return F.finding(fid, sev, "disk", f"title {fid}", "detail", fix)


class Diffing(unittest.TestCase):
    def test_only_new_or_worse_notify(self):
        tell, after = F.to_notify([f("a", "warn"), f("b", "error")], {})
        self.assertEqual([x["id"] for x in tell], ["a", "b"])
        # the same again: nothing
        tell, after = F.to_notify([f("a", "warn"), f("b", "error")], after)
        self.assertEqual(tell, [])
        # a got worse, b eased: only a
        tell, after = F.to_notify([f("a", "error"), f("b", "warn")], after)
        self.assertEqual([x["id"] for x in tell], ["a"])
        self.assertEqual(after["b"], "error")   # remembered at its worst: easing then worsening isn't news
        tell, after = F.to_notify([f("b", "error")], after)
        self.assertEqual(tell, [])
        self.assertNotIn("a", after)            # gone: forgotten
        tell, _ = F.to_notify([f("a", "warn")], after)
        self.assertEqual([x["id"] for x in tell], ["a"])   # back: news again

    def test_info_never_notifies(self):
        tell, after = F.to_notify([f("n", "info")], {})
        self.assertEqual((tell, after), ([], {}))

    def test_ignores_and_patterns(self):
        shown, hidden = F.split_ignored([f("a", "warn"), f("kosha:x:1", "warn"),
                                         dict(f("sig:k", "warn"), sig="k")], {"a": {}, "k": {}}, ["^kosha:"])
        self.assertEqual(shown, [])
        self.assertEqual(len(hidden), 3)

    def test_order_and_counts(self):
        fs = F.ordered([f("i", "info"), f("w", "warn"), f("e", "error")])
        self.assertEqual([x["id"] for x in fs], ["e", "w", "i"])
        self.assertEqual(F.counts(fs), {"info": 1, "warn": 1, "error": 1})
        self.assertEqual(F.worst([]), "")


class Fixes(unittest.TestCase):
    FIND = F.finding("cache:pacman", "warn", "disk", "pacman's cache can free 6.1 GB", "",
                     F.fix("Trim pacman's cache", F.cmd("paccache -rk2", "root"),
                           F.cmd("du -sh .", "user", cwd="/tmp/demo", why="Measure it")))

    def test_request_json(self):
        req = fixes.request(self.FIND)
        self.assertEqual(req, {
            "requester": "Dhanvantari",
            "reason": "pacman's cache can free 6.1 GB. Trim pacman's cache",
            "commands": [{"cmd": "paccache -rk2", "why": "Trim pacman's cache", "as": "root"},
                         {"cmd": "du -sh .", "why": "Measure it", "as": "user", "cwd": "/tmp/demo"}]})
        self.assertEqual(fixes.describe(self.FIND), ["# paccache -rk2", "$ du -sh ."])

    def test_send_pipes_to_dvarapala(self):
        import shutil
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        got = os.path.join(d, "got.json")
        script = os.path.join(d, "dvarapala")
        with open(script, "w") as s:
            s.write(f"#!/bin/sh\ncat > {got}\necho '{{\"status\": \"completed\", \"results\": "
                    f"[{{\"index\": 0, \"state\": \"ok\"}}]}}'\nexit 0\n")
        os.chmod(script, os.stat(script).st_mode | stat.S_IEXEC)
        old = os.environ["PATH"]
        os.environ["PATH"] = d + os.pathsep + old
        try:
            code, result = fixes.send(fixes.request(self.FIND))
        finally:
            os.environ["PATH"] = old
        self.assertEqual(code, 0)
        self.assertEqual(result["results"][0]["state"], "ok")
        with open(got) as fh:
            self.assertEqual(json.load(fh), fixes.request(self.FIND))


class Notify(unittest.TestCase):
    def test_bar(self):
        self.assertEqual(notify.bar([])["text"], "")
        self.assertEqual(notify.bar([f("n", "info")])["text"], "")       # notes alone keep it hidden
        self.assertEqual(notify.bar([f("a", "warn"), f("b", "warn")], icon=False)["text"], "2")
        self.assertEqual(notify.bar([], icon=False)["text"], "")
        b = notify.bar([f("a", "warn"), f("b", "error"), f("n", "info")])
        self.assertEqual((b["text"], b["class"]), ("● 2", "error"))
        self.assertIn("1 error · 1 warning", b["tooltip"])

    def test_quiet_hours(self):
        import time
        def at(h, m):
            return time.mktime((2026, 6, 1, h, m, 0, 0, 0, -1))
        self.assertTrue(notify.in_quiet_hours("23:00-07:00", at(2, 0)))
        self.assertFalse(notify.in_quiet_hours("23:00-07:00", at(12, 0)))
        self.assertTrue(notify.in_quiet_hours("13:00-14:30", at(14, 10)))
        self.assertFalse(notify.in_quiet_hours("", at(2, 0)))

    def test_actions(self):
        one = notify.notify_args(notify.payload("t", "b", "error", ["x"], True))
        self.assertIn("fix=Fix", one)
        self.assertIn("critical", one)
        self.assertIn("--wait", one)
        many = notify.notify_args(notify.payload("t", "b", "warn", ["x", "y"], False))
        self.assertNotIn("fix=Fix", many)
        self.assertIn("ignore=Ignore", many)


class StoreAndMcp(StateCase):
    def test_atomic_save_and_ignores(self):
        store.save("findings.json", {"findings": [f("disk:/", "warn")], "at": 1})
        shown, hidden, meta = store.current(self.cfg)
        self.assertEqual([x["id"] for x in shown], ["disk:/"])
        store.ignore("disk:/", "title")
        shown, hidden, _ = store.current(self.cfg)
        self.assertEqual((shown, [x["id"] for x in hidden]), ([], ["disk:/"]))
        self.assertEqual(store.unignore("disk:/"), ["disk:/"])
        store.cleared("disk:/")
        self.assertEqual(store.current(self.cfg)[0], [])
        self.assertFalse([n for n in os.listdir(os.path.dirname(store.path("x"))) if n.endswith(".tmp")])

    def test_mcp(self):
        os.environ["DHANVANTARI_DEMO"] = "1"
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "status", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                 "params": {"name": "fix", "arguments": {"id": "cache:pacman"}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "nope"}}]
        out = io.StringIO()
        mcp.serve(self.cfg, io.StringIO("\n".join(json.dumps(m) for m in msgs) + "\n"), out)
        replies = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3, 4, 5])
        self.assertEqual(replies[0]["result"]["serverInfo"]["name"], "dhanvantari")
        self.assertEqual({t["name"] for t in replies[1]["result"]["tools"]},
                         {"status", "findings", "logs", "check", "fix"})
        status = json.loads(replies[2]["result"]["content"][0]["text"])
        self.assertEqual(status["counts"]["error"], 1)
        fix = json.loads(replies[3]["result"]["content"][0]["text"])
        self.assertEqual(fix["would_send"]["commands"][0]["as"], "root")
        self.assertEqual(replies[4]["error"]["code"], -32602)


class Units(unittest.TestCase):
    def test_texts(self):
        t = units.texts("/opt/demo path/bin/dhanvantari")
        w = t["dhanvantari-watch.service"]
        for line in ("Restart=on-failure", "RestartSteps=5", "RestartMaxDelaySec=60", "StartLimitIntervalSec=0",
                     "PartOf=graphical-session.target", "ExecStart='/opt/demo path/bin/dhanvantari' watch"):
            self.assertIn(line, w)
        self.assertIn("check --notify", t["dhanvantari-check.service"])
        timer = t["dhanvantari-check.timer"]
        for line in ("OnStartupSec=10min", "Persistent=true", "OnCalendar=*-*-* 00/6:00:00"):
            self.assertIn(line, timer)


if __name__ == "__main__":
    unittest.main()
