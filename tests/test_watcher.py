import unittest

from helpers import StateCase

from dhanvantari import store, watcher

T0 = 1800000000.0


def fail(unit, at, scope="user", result="exit-code"):
    return {"kind": "unit-failed", "scope": scope, "unit": unit, "tool": unit.rsplit(".", 1)[0], "result": result,
            "message": f"{unit}: Failed with result '{result}'.", "at": at, "priority": 3}


def err(tool, msg, at, sig=None, prio=3):
    from dhanvantari.journal import normalise
    return {"kind": "error", "tool": tool, "message": msg, "sig": sig or normalise(msg), "at": at, "priority": prio}


class Tracker(StateCase):
    def tracker(self, live=None, ignores=None):
        return watcher.Tracker(self.cfg, live if live is not None else {}, ignores)

    def test_idle_has_no_deadline(self):
        self.assertIsNone(self.tracker().deadline())

    def test_one_failure_is_told_after_the_batch(self):
        t = self.tracker()
        t.feed(fail("notes-sync.service", T0))
        self.assertEqual(t.deadline(), T0 + 30)
        self.assertEqual(t.tick(T0 + 10), (None, False))
        note, save = t.tick(T0 + 30)
        self.assertTrue(save)
        self.assertEqual(note["title"], "notes-sync.service failed")
        self.assertEqual(note["ids"], ["failed:user:notes-sync.service"])
        self.assertTrue(note["fixable"])
        self.assertIsNone(t.deadline())

    def test_crash_loop_supersedes_and_escalates_once(self):
        t = self.tracker()
        for i in range(3):
            t.feed(fail("notes-sync.service", T0 + i * 60))
        note, _ = t.tick(T0 + 200)
        self.assertEqual(note["ids"], ["crashloop:user:notes-sync.service"])
        self.assertEqual(note["severity"], "error")
        # it keeps failing: counted, never told again
        for i in range(3, 40):
            t.feed(fail("notes-sync.service", T0 + i * 60))
            n, _ = t.tick(T0 + i * 60 + 31)
            self.assertIsNone(n)
        u = t.live["units"]["user:notes-sync.service"]
        self.assertTrue(u["looping"])
        self.assertEqual(u["total"], 40)
        self.assertEqual(u["loop"]["count"], 40)

    def test_loop_told_again_only_after_the_quiet_hours(self):
        t = self.tracker()
        for i in range(3):
            t.feed(fail("demo.service", T0 + i))
        self.assertIsNotNone(t.tick(T0 + 40)[0])
        later = T0 + 7 * 3600
        for i in range(3):
            t.feed(fail("demo.service", later + i))
        note, _ = t.tick(later + 40)
        self.assertEqual(note["ids"], ["crashloop:user:demo.service"])

    def test_spread_out_failures_are_no_loop(self):
        t = self.tracker()
        for i in range(5):
            t.feed(fail("demo.service", T0 + i * 11 * 60))
            t.tick(T0 + i * 11 * 60 + 31)
        u = t.live["units"]["user:demo.service"]
        self.assertFalse(u["looping"])
        self.assertEqual(len(u["failures"]), 1)

    def test_system_and_user_units_are_apart(self):
        t = self.tracker()
        t.feed(fail("demo.service", T0, "user"))
        t.feed(fail("demo.service", T0 + 1, "system"))
        note, _ = t.tick(T0 + 31)
        self.assertEqual(sorted(note["ids"]), ["failed:system:demo.service", "failed:user:demo.service"])

    def test_signature_told_once_then_quiet(self):
        t = self.tracker()
        t.feed(err("alpha", "db at 127.0.0.1:5432 refused", T0))
        note, _ = t.tick(T0 + 30)
        self.assertEqual(note["title"], "alpha: a new error")
        for i in range(1, 20):   # same signature, other numbers
            t.feed(err("alpha", f"db at 10.0.0.{i}:6543 refused", T0 + 60 * i))
            self.assertIsNone(t.tick(T0 + 60 * i + 31)[0])
        (s,) = t.live["signatures"].values()
        self.assertEqual(s["count"], 20)
        t.feed(err("alpha", "db at 10.0.0.9:1 refused", T0 + 7 * 3600))
        self.assertIsNotNone(t.tick(T0 + 7 * 3600 + 31)[0])

    def test_same_message_other_tool_is_another_signature(self):
        t = self.tracker()
        t.feed(err("alpha", "disk full", T0))
        t.feed(err("beta", "disk full", T0 + 1))
        self.assertEqual(len(t.live["signatures"]), 2)

    def test_batch_makes_one_notification(self):
        t = self.tracker()
        t.feed(err("alpha", "one", T0))
        t.feed(err("beta", "two", T0 + 10))
        t.feed(fail("demo.service", T0 + 20))
        note, _ = t.tick(T0 + 30)   # the batch closes 30 s after the first
        self.assertEqual(note["title"], "3 problems")
        self.assertEqual(note["severity"], "error")
        self.assertFalse(note["fixable"])
        self.assertEqual(len(note["ids"]), 3)

    def test_ignored_signature_counts_but_is_quiet(self):
        t = self.tracker()
        t.feed(err("alpha", "noisy thing", T0))
        key = next(iter(t.live["signatures"]))
        t.ignores = {f"sig:{key}": {}}
        t.tick(T0 + 31)
        t2 = self.tracker(live={}, ignores={key: {}})
        t2.feed(err("alpha", "noisy thing", T0))
        self.assertIsNone(t2.tick(T0 + 31)[0])
        self.assertEqual(next(iter(t2.live["signatures"].values()))["count"], 1)

    def test_ignore_patterns(self):
        self.cfg["ignore"]["patterns"] = ["^failed:user:demo"]
        t = self.tracker()
        t.feed(fail("demo.service", T0))
        self.assertIsNone(t.tick(T0 + 31)[0])

    def test_errors_of_a_looping_unit_are_the_loop(self):
        t = self.tracker()
        for i in range(3):
            t.feed(fail("photo-indexer.service", T0 + i))
        t.tick(T0 + 40)
        t.feed(err("photo-indexer", "cannot reach the database", T0 + 50))
        self.assertIsNone(t.tick(T0 + 90)[0])

    def test_coredump_is_an_error(self):
        t = self.tracker()
        t.feed({"kind": "coredump", "tool": "player", "message": "player dumped core (SIGSEGV)",
                "sig": "dumped core (SIGSEGV)", "at": T0, "priority": 2})
        note, _ = t.tick(T0 + 30)
        self.assertEqual((note["title"], note["severity"]), ("player crashed", "error"))

    def test_counts_saved_without_an_alert(self):
        t = self.tracker(ignores={})
        t.feed(fail("demo.service", T0))
        t.tick(T0 + 31)
        t.feed(fail("demo.service", T0 + 3600))   # quiet: no alert, but the count must be written
        self.assertEqual(t.deadline(), T0 + 3600 + 30)
        note, save = t.tick(T0 + 3600 + 30)
        self.assertIsNone(note)
        self.assertTrue(save)

    def test_prune_drops_old(self):
        live = {"signatures": {"a": {"last": T0 - 20 * 86400}, "b": {"last": T0}}, "units": {}}
        t = self.tracker(live)
        t.prune(T0)
        self.assertEqual(list(live["signatures"]), ["b"])

    def test_resume_cursor(self):
        self.assertEqual(watcher.resume_cursor({"cursor": "c", "cursor_at": T0 - 60}, self.cfg, T0), "c")
        self.assertIsNone(watcher.resume_cursor({"cursor": "c", "cursor_at": T0 - 3600}, self.cfg, T0))


class WatcherFindings(StateCase):
    def test_from_live_state_and_expiry(self):
        t = watcher.Tracker(self.cfg, {}, {})
        for i in range(3):
            t.feed(fail("demo.service", T0 + i))
        t.feed(err("alpha", "boom 1", T0 + 5))
        t.tick(T0 + 40)
        ids = {f["id"]: f for f in store.watcher_findings(t.live, self.cfg, T0 + 60)}
        self.assertIn("crashloop:user:demo.service", ids)
        loop = ids["crashloop:user:demo.service"]
        self.assertEqual([c["cmd"] for c in loop["fix"]["commands"]],
                         ["systemctl --user stop demo.service", "systemctl --user reset-failed demo.service"])
        self.assertTrue(any(k.startswith("sig:") for k in ids))
        # an hour later the loop is over; a day later the new error too
        later = {f["id"] for f in store.watcher_findings(t.live, self.cfg, T0 + 2 * 3600)}
        self.assertNotIn("crashloop:user:demo.service", later)
        self.assertTrue(any(k.startswith("sig:") for k in later))
        self.assertEqual(store.watcher_findings(t.live, self.cfg, T0 + 2 * 86400), [])

    def test_cleared_hides_until_it_happens_again(self):
        t = watcher.Tracker(self.cfg, {}, {})
        t.feed(fail("demo.service", T0, "system"))
        t.live["units"]["system:demo.service"]["cleared"] = T0 + 1
        self.assertEqual(store.watcher_findings(t.live, self.cfg, T0 + 2), [])
        t.feed(fail("demo.service", T0 + 3600 * 7, "system"))
        (f,) = store.watcher_findings(t.live, self.cfg, T0 + 3600 * 7 + 1)
        self.assertEqual(f["fix"]["commands"][0], {"as": "root", "cmd": "systemctl restart demo.service"})


if __name__ == "__main__":
    unittest.main()
