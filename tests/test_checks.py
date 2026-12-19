import json
import unittest

from helpers import FakeRun, StateCase

from dhanvantari import checks as C

NOW = 1800000000.0

DOCKER_DF = "\n".join(json.dumps(x) for x in [
    {"Active": "9", "Reclaimable": "48.6GB (79%)", "Size": "61.2GB", "TotalCount": "212", "Type": "Images"},
    {"Active": "4", "Reclaimable": "5.9MB (99%)", "Size": "5.95MB", "TotalCount": "14", "Type": "Containers"},
    {"Active": "9", "Reclaimable": "2.4GB (44%)", "Size": "5.5GB", "TotalCount": "31", "Type": "Local Volumes"},
    {"Active": "0", "Reclaimable": "1.2GB", "Size": "1.2GB", "TotalCount": "40", "Type": "Build Cache"},
])

VERIFY = """
== Packages (packages/pacman.txt, packages/aur.txt)
  FAIL  package not installed: demo-tool

== Tools
  FAIL  notes: has local changes (updates are refused)   fix: git -C ~/.local/share/notes status

== User services
  FAIL  should be disabled: old-thing.service (enabled)

111 check(s) passed, 3 failed
"""

KOSHA = """\x1b[1m━━ Doctor ━━━━━━━━━━━━━━━━━━━\x1b[0m 3 packages
  0.00s ! notes        1 issue
  0.01s ✓ demo         v0.4.1  healthy
━━ Findings ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
notes
  ╰ has local changes (updates are refused)   fix: git -C ~/.local/share/notes status
widget
  ╰ not on a release (v1.2.0-3-gabc1234)   fix: kosha update widget
Summary:  Healthy 1  ·  Need attention 2
"""


class Parsers(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(C.size_bytes("48.6GB (79%)"), 48_600_000_000)
        self.assertEqual(C.size_bytes("512kB"), 512_000)
        self.assertEqual(C.size_bytes("0B"), 0)
        self.assertEqual(C.size_bytes("1.5GiB"), int(1.5 * 1024 ** 3))
        self.assertEqual(C.human_size("1.20 GiB"), int(1.2 * 1024 ** 3))
        self.assertEqual(C.human_size("278.5M"), int(278.5 * 1024 ** 2))

    def test_docker_df(self):
        df = C.parse_docker_df(DOCKER_DF)
        self.assertEqual(df["Images"], {"total": 212, "active": 9, "size": 61_200_000_000, "reclaim": 48_600_000_000})
        self.assertEqual(df["Build Cache"]["reclaim"], 1_200_000_000)

    def test_verify(self):
        self.assertEqual(C.parse_verify(VERIFY), [
            ("Packages (packages/pacman.txt, packages/aur.txt)", "package not installed: demo-tool", ""),
            ("Tools", "notes: has local changes (updates are refused)", "git -C ~/.local/share/notes status"),
            ("User services", "should be disabled: old-thing.service (enabled)", "")])

    def test_kosha(self):
        self.assertEqual(C.parse_kosha(KOSHA), [
            ("notes", "has local changes (updates are refused)", "git -C ~/.local/share/notes status"),
            ("widget", "not on a release (v1.2.0-3-gabc1234)", "kosha update widget")])
        self.assertEqual(C.parse_kosha("━━ Doctor ━━\n  ✓ demo healthy\nSummary: Healthy 1"), [])

    def test_kosha_package_with_several_findings(self):
        text = ("━━ Findings ━━━━━━\n"
                "widget\n"
                "  ├ needs demo-cli on PATH\n"
                "  ╰ not on a release (v1.2.0-3-gabc1234)   fix: kosha update widget\n"
                "Summary:  Healthy 3  ·  Need attention 1\n")
        self.assertEqual(C.parse_kosha(text), [
            ("widget", "needs demo-cli on PATH", ""),
            ("widget", "not on a release (v1.2.0-3-gabc1234)", "kosha update widget")])

    def test_paccache(self):
        self.assertEqual(C.parse_paccache("==> finished dry run: 12 candidates (disk space saved: 1.20 GiB)"),
                         (12, int(1.2 * 1024 ** 3)))
        self.assertEqual(C.parse_paccache("==> no candidate packages found for pruning"), (0, 0))

    def test_units_and_show(self):
        units = C.parse_units_json('[{"unit":"demo.service","load":"loaded","active":"failed"}]')
        self.assertEqual(units[0]["unit"], "demo.service")
        self.assertEqual(C.parse_units_json("garbage"), [])
        show = C.parse_show("Id=a.service\nNRestarts=7\n\nId=b.service\nNRestarts=0\n")
        self.assertEqual(show, [{"Id": "a.service", "NRestarts": "7"}, {"Id": "b.service", "NRestarts": "0"}])

    def test_pressure_meminfo(self):
        p = C.parse_pressure("some avg10=1.50 avg60=2.00 avg300=12.25 total=99\nfull avg10=0.00 avg60=0.10 "
                             "avg300=0.20 total=5\n")
        self.assertEqual(p["some"]["avg300"], 12.25)
        self.assertNotIn("total", p["full"])
        m = C.parse_meminfo("MemTotal:       16000000 kB\nSwapTotal: 8000000 kB\nSwapFree: 2000000 kB\n")
        self.assertEqual(m["SwapFree"], 2_048_000_000)

    def test_iso(self):
        self.assertEqual(C.parse_iso("1970-01-02T00:00:00.123Z"), 86400)
        self.assertEqual(C.parse_iso("0001-01-01T00:00:00Z"), 0)


class Memory(StateCase):
    def procs(self, **over):
        base = {"comm": "speech-worker", "cmd": "/usr/bin/python3 -m speech_worker", "rss": 473 * 10 ** 6,
                "cpu": 1000, "start": 555, "ppid": 900, "tty": 0, "unit": "speech-worker.service"}
        base.update(over)
        return base

    def test_idle_hog_delta(self):
        prev = {"42": {"cpu": 990, "start": 555}}
        # 10 ticks (0.1 s at 100 Hz) over 6 h: idle
        hogs = C.idle_hogs(prev, {42: self.procs()}, 6 * 3600, self.cfg, hz=100)
        self.assertEqual([h["pid"] for h in hogs], [42])
        self.assertLess(hogs[0]["cpu_percent"], 0.1)

    def test_busy_small_reused_and_allowed_are_not_hogs(self):
        prev = {"42": {"cpu": 0, "start": 555}}
        busy = self.procs(cpu=6 * 3600 * 100)               # a whole CPU the whole time
        self.assertEqual(C.idle_hogs(prev, {42: busy}, 6 * 3600, self.cfg), [])
        small = self.procs(rss=50 * 10 ** 6)
        self.assertEqual(C.idle_hogs(prev, {42: small}, 6 * 3600, self.cfg), [])
        reused = self.procs(start=777)                        # another process got the pid
        self.assertEqual(C.idle_hogs(prev, {42: reused}, 6 * 3600, self.cfg), [])
        allowed = self.procs(comm="firefox", cmd="/usr/lib/firefox/firefox")
        self.assertEqual(C.idle_hogs(prev, {42: allowed}, 6 * 3600, self.cfg), [])
        self.assertEqual(C.idle_hogs({}, {42: self.procs()}, 6 * 3600, self.cfg), [])   # no baseline yet

    def test_duplicates(self):
        cur = {10: self.procs(ppid=1), 11: self.procs(ppid=1), 12: self.procs(ppid=1, cmd="other"),
               13: self.procs(ppid=1, cmd="/usr/bin/zsh", tty=34817), 14: self.procs(ppid=1, cmd="/usr/bin/zsh",
                                                                                        tty=34818)}
        self.assertEqual(C.duplicates(cur, {1}), {"/usr/bin/python3 -m speech_worker": [10, 11]})


class Docker(StateCase):
    def ctx(self, table):
        return C.Ctx(self.cfg, runner=FakeRun(table), home=self.tmp, now=NOW)

    def test_not_running_is_left_alone(self):
        ctx = self.ctx({"systemctl is-active docker.service": (3, "inactive\n")})
        self.assertEqual(C.check_docker(ctx), [])
        self.assertFalse(any(c[:2] == ["docker", "system"] for c in ctx.run.calls))

    def test_findings(self):
        old = "2026-01-01T00:00:00.0Z"
        ctx = self.ctx({
            "systemctl is-active docker.service": (0, "active\n"),
            "docker system df": (0, DOCKER_DF),
            "docker images": (0, json.dumps({"ID": "abc", "Size": "1.1GB"}) + "\n"),
            "docker ps": (0, "c1\nc2\n"),
            "docker inspect": (0, f"c1aaaaaaaaaaaa\t/old-db\t{old}\t{old}\nc2bbbbbbbbbbbb\t/fresh\t"
                                  f"2027-01-14T00:00:00Z\t2027-01-14T00:00:00Z\n"),
            "docker volume ls": (0, "vol1\nvol2\n"),
        })
        f = {x["id"]: x for x in C.check_docker(ctx)}
        self.assertEqual(f["docker:dangling"]["fix"]["commands"], [{"as": "user", "cmd": "docker image prune -f"}])
        self.assertEqual(f["docker:images"]["severity"], "warn")       # 47.5 GB unused, over 10 GB
        self.assertIn("--filter until=720h", f["docker:images"]["fix"]["commands"][0]["cmd"])
        self.assertEqual(f["docker:buildcache"]["fix"]["commands"][0]["cmd"], "docker builder prune -f")
        self.assertEqual(f["docker:containers"]["fix"]["commands"][0]["cmd"], "docker rm c1aaaaaaaaaa")
        self.assertNotIn("fix", f["docker:volumes"])                    # volumes hold data: never fixed
        self.assertEqual(ctx.resources["docker"]["dangling_volumes"]["count"], 2)


class UnitsAndVayu(StateCase):
    def test_units(self):
        ctx = C.Ctx(self.cfg, runner=FakeRun({
            "systemctl --user list-units --failed": (0, '[{"unit":"notes-sync.service","description":"Notes"}]'),
            "systemctl --user list-units --type=service": (0, '[{"unit":"a.service"},{"unit":"b.service"}]'),
            "systemctl --user show": (0, "Id=a.service\nNRestarts=9\n\nId=b.service\nNRestarts=1\n"),
            "systemctl list-units --failed": (0, '[{"unit":"demo-backup.service"}]'),
            "systemctl list-units --type=service": (0, "[]"),
        }), now=NOW)
        f = {x["id"]: x for x in C.check_units(ctx)}
        self.assertEqual(f["unit:user:notes-sync.service"]["fix"]["commands"],
                         [{"as": "user", "cmd": "systemctl --user restart notes-sync.service"}])
        self.assertEqual(f["unit:system:demo-backup.service"]["fix"]["commands"],
                         [{"as": "root", "cmd": "systemctl restart demo-backup.service"}])
        self.assertIn("restarts:user:a.service", f)
        self.assertNotIn("restarts:user:b.service", f)

    def test_vayu_dedupes_kosha_lines(self):
        ctx = C.Ctx(self.cfg, runner=FakeRun({"kosha doctor": (1, KOSHA), "vayu-verify": (1, VERIFY)}), now=NOW)
        titles = [x["title"] for x in C.check_vayu(ctx)]
        self.assertEqual(titles.count("notes: has local changes (updates are refused)"), 1)
        self.assertIn("package not installed: demo-tool", titles)
        self.assertEqual(len(titles), 4)


class Sweep(StateCase):
    def test_a_broken_check_is_a_note(self):
        def boom(_ctx):
            raise RuntimeError("made-up failure")
        saved = C.CHECKS
        C.CHECKS = [("units", boom)]
        try:
            with self.assertLogs("dhanvantari", "ERROR"):
                found, _, _ = C.sweep(self.cfg)
        finally:
            C.CHECKS = saved
        self.assertEqual(found[0]["id"], "dhanvantari:units")
        self.assertEqual(found[0]["severity"], "info")


if __name__ == "__main__":
    unittest.main()
