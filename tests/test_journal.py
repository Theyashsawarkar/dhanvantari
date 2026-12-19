import json
import unittest

from helpers import ROOT  # noqa: F401

from dhanvantari import journal as J


class Normalise(unittest.TestCase):
    def test_numbers_hex_ids_paths_go(self):
        a = J.normalise("worker 4121: read 512 bytes from /var/tmp/x-91/f.db at 0x7ffe12 (id 3fa8c21b9e0d)")
        b = J.normalise("worker 77: read 64 bytes from /home/demo/cache/y.db at 0xdead (id 9e9e0a0b1c2d)")
        self.assertEqual(a, b)
        self.assertEqual(a, "worker <n>: read <n> bytes from <path> at <hex> (id <id>)")

    def test_uuid_and_addresses(self):
        a = J.normalise("session 123e4567-e89b-12d3-a456-426614174000 lost peer 10.0.0.7:5432")
        self.assertEqual(a, "session <id> lost peer <n>")

    def test_first_line_only_and_ansi(self):
        self.assertEqual(J.normalise("\x1b[31mboom\x1b[0m happened\nTraceback..."), "boom happened")

    def test_words_with_digits_keep_their_letters(self):
        self.assertEqual(J.normalise("sda2 failed"), "sda<n> failed")

    def test_different_messages_stay_apart(self):
        self.assertNotEqual(J.normalise("connection refused"), J.normalise("connection reset"))


class ToolOf(unittest.TestCase):
    def test_user_unit_first(self):
        rec = {"USER_UNIT": "notes-sync.service", "_SYSTEMD_USER_UNIT": "init.scope", "SYSLOG_IDENTIFIER": "systemd"}
        self.assertEqual(J.tool_of(rec), "notes-sync")

    def test_own_user_unit(self):
        self.assertEqual(J.tool_of({"_SYSTEMD_USER_UNIT": "photo-indexer.service", "SYSLOG_IDENTIFIER": "py"}),
                         "photo-indexer")

    def test_system_unit(self):
        self.assertEqual(J.tool_of({"_SYSTEMD_UNIT": "demo-daemon.service", "SYSLOG_IDENTIFIER": "demod"}),
                         "demo-daemon")

    def test_scopes_and_managers_fall_to_identifier(self):
        self.assertEqual(J.tool_of({"_SYSTEMD_USER_UNIT": "app-term-1234.scope", "SYSLOG_IDENTIFIER": "editor"}),
                         "editor")
        self.assertEqual(J.tool_of({"_SYSTEMD_UNIT": "user@1000.service", "SYSLOG_IDENTIFIER": "systemd"}), "systemd")
        self.assertEqual(J.tool_of({"_COMM": "thing"}), "thing")

    def test_template_instances(self):
        self.assertEqual(J.unit_name("app-viewer@3f2a9c71.service"), "app-viewer@")
        self.assertEqual(J.unit_name("clip@text.service"), "clip@text")

    def test_coredump(self):
        rec = {"MESSAGE_ID": J.COREDUMP, "COREDUMP_USER_UNIT": "demo-player.service", "COREDUMP_UNIT": "user@1000.service",
               "COREDUMP_COMM": "player"}
        self.assertEqual(J.tool_of(rec), "demo-player")


class Events(unittest.TestCase):
    def test_user_unit_failed(self):
        ev = J.event({"MESSAGE_ID": J.UNIT_FAILED, "USER_UNIT": "notes-sync.service", "UNIT_RESULT": "exit-code",
                      "MESSAGE": "notes-sync.service: Failed with result 'exit-code'.",
                      "__REALTIME_TIMESTAMP": "1800000000000000", "PRIORITY": "4"})
        self.assertEqual((ev["kind"], ev["scope"], ev["unit"], ev["result"], ev["at"]),
                         ("unit-failed", "user", "notes-sync.service", "exit-code", 1800000000.0))

    def test_system_unit_failed(self):
        ev = J.event({"MESSAGE_ID": J.UNIT_FAILED, "UNIT": "demo-backup.service",
                      "MESSAGE": "demo-backup.service: Failed with result 'timeout'."})
        self.assertEqual((ev["scope"], ev["result"]), ("system", "timeout"))

    def test_job_failed_is_the_same_failure(self):
        self.assertIsNone(J.event({"MESSAGE_ID": J.JOB_FAILED, "MESSAGE": "Failed to start x.", "PRIORITY": "3"}))

    def test_coredump(self):
        ev = J.event({"MESSAGE_ID": J.COREDUMP, "COREDUMP_COMM": "player", "COREDUMP_SIGNAL_NAME": "SIGSEGV",
                      "MESSAGE": "Process 1 (player) dumped core.\n\nStack trace..."})
        self.assertEqual((ev["kind"], ev["tool"], ev["sig"]), ("coredump", "player", "dumped core (SIGSEGV)"))

    def test_error(self):
        ev = J.event({"MESSAGE": "db at 127.0.0.1:5432 refused", "PRIORITY": "3", "SYSLOG_IDENTIFIER": "demo"})
        self.assertEqual((ev["kind"], ev["tool"], ev["sig"], ev["priority"]), ("error", "demo", "db at <n> refused", 3))

    def test_binary_message(self):
        ev = J.event({"MESSAGE": list(b"bad \xff byte"), "PRIORITY": "3", "SYSLOG_IDENTIFIER": "demo"})
        self.assertIn("bad", ev["message"])

    def test_parse_lines_skips_junk(self):
        text = json.dumps({"MESSAGE": "a"}) + "\nnot json\n\n" + json.dumps([1]) + "\n"
        self.assertEqual(list(J.parse_lines(text)), [{"MESSAGE": "a"}])


class Counting(unittest.TestCase):
    def test_count_and_trend(self):
        t0 = 1800000000
        recs = [{"PRIORITY": "3", "SYSLOG_IDENTIFIER": "alpha", "__REALTIME_TIMESTAMP": str(t0 * 10 ** 6),
                 "__CURSOR": "c1"},
                {"PRIORITY": "4", "SYSLOG_IDENTIFIER": "alpha", "__REALTIME_TIMESTAMP": str(t0 * 10 ** 6),
                 "__CURSOR": "c2"},
                {"PRIORITY": "6", "SYSLOG_IDENTIFIER": "alpha", "__REALTIME_TIMESTAMP": str(t0 * 10 ** 6)}]
        counts, cursor = J.count(recs)
        day = J.day_of(t0)
        self.assertEqual(counts, {"alpha": {day: [1, 1]}})
        self.assertEqual(cursor, "c2")
        trend = J.merge_trend({"alpha": {day: [2, 0]}, "old": {"2000-01-01": [5, 5]}}, counts, 14, t0)
        self.assertEqual(trend, {"alpha": {day: [3, 1]}})
        s = J.series(trend["alpha"], 3, t0)
        self.assertEqual([x[1:] for x in s], [(0, 0), (0, 0), (3, 1)])

    def test_update_counts_first_run_writes_the_cursor(self):
        import os
        import shutil
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        cur = os.path.join(d, "cursor")
        seen = []

        def runner(args, timeout=60):
            seen.append(args)
            if "--since=today" in args:
                return 0, json.dumps({"PRIORITY": "3", "SYSLOG_IDENTIFIER": "beta", "__CURSOR": "s=1;i=2",
                                      "__REALTIME_TIMESTAMP": "1800000000000000"}) + "\n"
            return 0, ""
        counts = J.update_counts(cur, runner)
        self.assertEqual(sum(v[0] for v in counts["beta"].values()), 1)
        with open(cur) as fh:
            self.assertEqual(fh.read(), "s=1;i=2")
        J.update_counts(cur, runner)
        self.assertIn(f"--cursor-file={cur}", seen[-1])
        self.assertNotIn("--since=today", seen[-1])


class Args(unittest.TestCase):
    def test_follow(self):
        a = J.follow_args(3)
        self.assertIn("--follow", a)
        self.assertIn("--lines=0", a)
        self.assertNotIn("--user", a)
        self.assertEqual(a[a.index("+") + 1:], [f"MESSAGE_ID={J.UNIT_FAILED}", f"MESSAGE_ID={J.COREDUMP}"])
        self.assertIn("PRIORITY=3", a)
        self.assertNotIn("PRIORITY=4", a)
        self.assertIn("--after-cursor=xyz", J.follow_args(3, "xyz"))

    def test_recent(self):
        a = J.recent_args("demo", 5)
        self.assertIn("SYSLOG_IDENTIFIER=demo", a)
        self.assertIn("USER_UNIT=demo.service", a)
        self.assertIn("--user-unit=app-x@*", J.recent_args("app-x@"))


if __name__ == "__main__":
    unittest.main()
