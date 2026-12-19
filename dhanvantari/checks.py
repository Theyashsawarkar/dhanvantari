"""The periodic sweep (`dhanvantari check`): units, Vayu's drift, disk,
Docker, caches, memory and the logs. Each check returns findings; the
parsers are pure functions (the tests feed them made-up output).

Nothing here changes anything. A fix is only a proposal: the exact
commands, run later through dvarapala if you approve them.
"""
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import time

from . import config, findings as F, journal, store

log = logging.getLogger("dhanvantari")
GB = 1000 ** 3
MB = 1000 ** 2


def run(args, timeout=60, env=None):
    """(exit code, stdout); (127, "") when the command isn't there."""
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env=env)
        return p.returncode, p.stdout
    except FileNotFoundError:
        return 127, ""
    except subprocess.TimeoutExpired:
        log.warning("%s took over %ss", args[0], timeout)
        return 124, ""
    except OSError as e:
        log.warning("%s: %s", args[0], e)
        return 126, ""


class Ctx:
    """What a check may use: the settings, a command runner (the tests swap
    it), the home folder, /proc, and the state from the last sweep."""

    def __init__(self, cfg, runner=run, home=None, proc="/proc", now=None, prev=None):
        self.cfg, self.run = cfg, runner
        self.home = home or os.path.expanduser("~")
        self.proc = proc
        self.now = now or time.time()
        self.prev = prev if prev is not None else {}
        self.resources = {}
        self.state = {}

    def have(self, cmd):
        return self.run is not run or shutil.which(cmd) is not None


def size_bytes(text):
    """Docker's sizes ("36.21GB", "5.9MB", "512kB", "0B") as bytes (SI units)."""
    m = re.match(r"\s*([\d.]+)\s*([kKMGTP]?i?B)?", text or "")
    if not m:
        return 0
    unit = (m.group(2) or "B").upper().replace("I", "")
    mult = {"B": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12, "PB": 1e15}.get(unit, 1)
    if "i" in (m.group(2) or ""):
        mult = {"B": 1, "KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3, "TB": 1024 ** 4}.get(unit, 1)
    return int(float(m.group(1)) * mult)


def human_size(text):
    """pacman's and journalctl's sizes ("1.2 GiB", "278.5M") as bytes."""
    m = re.match(r"\s*([\d.]+)\s*([KMGTP]?)(i?B)?", (text or "").strip())
    if not m:
        return 0
    return int(float(m.group(1)) * 1024 ** "BKMGTP".index(m.group(2) or "B"))


# ===================================================================== units
def parse_units_json(text):
    try:
        data = json.loads(text or "[]")
    except ValueError:
        return []
    return [u for u in data if isinstance(u, dict) and u.get("unit")]


def parse_show(text):
    """`systemctl show -p A,B unit...` blocks as [{A: .., B: ..}]."""
    out, cur = [], {}
    for line in (text or "").splitlines() + [""]:
        if not line.strip():
            if cur:
                out.append(cur)
                cur = {}
            continue
        k, _, v = line.partition("=")
        cur[k] = v
    return out


def check_units(ctx):
    out = []
    for scope in ("user", "system"):
        sc = ["--user"] if scope == "user" else []
        as_ = "user" if scope == "user" else "root"
        flag = "--user " if scope == "user" else ""
        code, text = ctx.run(["systemctl", *sc, "list-units", "--failed", "--output=json", "--no-pager"])
        for u in parse_units_json(text) if code == 0 else []:
            name = u["unit"]
            out.append(F.finding(
                f"unit:{scope}:{name}", "error", "units", f"{name} has failed",
                f"{u.get('description') or name} ({scope} unit) is in the failed state. "
                f"`journalctl {flag}-u {name} -n 50` shows why.",
                F.fix(f"Start {name} again, or clear its failed state if you meant it to stop",
                      F.cmd(f"systemctl {flag}restart {name}", as_)),
                unit=name, scope=scope))
        code, text = ctx.run(["systemctl", *sc, "list-units", "--type=service", "--state=active", "--output=json",
                              "--no-pager"])
        names = [u["unit"] for u in parse_units_json(text)] if code == 0 else []
        if not names:
            continue
        code, text = ctx.run(["systemctl", *sc, "show", "-p", "Id,NRestarts", "--", *names])
        for s in parse_show(text) if code == 0 else []:
            try:
                n = int(s.get("NRestarts") or 0)
            except ValueError:
                continue
            if n >= int(ctx.cfg["units"]["restart_warn"]):
                name = s.get("Id", "?")
                out.append(F.finding(
                    f"restarts:{scope}:{name}", "warn", "units", f"{name} restarted {n} times",
                    f"It's running now, but systemd has restarted it {n} times since it was started. "
                    f"`journalctl {flag}-u {name} -p warning -n 50` shows why.", None, unit=name, scope=scope))
    return out


# ===================================================================== Vayu
FAIL = re.compile(r"^\s*FAIL\s+(.*?)(?:\s{2,}fix:\s*(.+))?\s*$")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def parse_verify(text):
    """vayu-verify's FAIL lines as [(section, what, fix command or "")]."""
    out, section = [], ""
    for line in ANSI.sub("", text or "").splitlines():
        if line.startswith("== "):
            section = line[3:].strip()
            continue
        m = FAIL.match(line)
        if m:
            out.append((section, m.group(1).strip(), (m.group(2) or "").strip()))
    return out


def parse_kosha(text):
    """kosha doctor's findings as [(package, what, fix command or "")]:
    a package's name on its own line, then "  ╰ what   fix: command", or
    several: "  ├ what" ... "  ╰ what" (each one a finding of that package)."""
    out, pkg, on = [], "", False
    for line in ANSI.sub("", text or "").splitlines():
        if "Findings" in line and line.lstrip().startswith(("━", "─", "=")):
            on = True
            continue
        if not on:
            continue
        if line.startswith("Summary"):
            break
        tree = line.lstrip().startswith(("╰", "├", "└", "│"))
        if line and not line[0].isspace() and not tree:
            pkg = line.strip()
            continue
        s = line.strip().lstrip("╰├└│-•").strip()
        if s and pkg:
            what, _, fix = s.partition("fix:")
            out.append((pkg, what.strip(), fix.strip()))
    return out


def fix_from(command, why):
    if not command:
        return None
    return F.fix(why, F.cmd(command, "user"))


def check_vayu(ctx):
    out, seen = [], set()
    if ctx.have("kosha"):
        code, text = ctx.run(["kosha", "doctor"], timeout=120, env=dict(os.environ, NO_COLOR="1"))
        for pkg, what, fix in parse_kosha(text):
            seen.add(f"{pkg}: {what}")
            out.append(F.finding(f"kosha:{pkg}:{F.short_hash(what, n=6)}", "warn", "vayu", f"{pkg}: {what}",
                                 "From `kosha doctor`." + (f" It suggests: `{fix}`." if fix else ""),
                                 fix_from(fix, f"kosha doctor's suggestion for {pkg}"), package=pkg))
    if ctx.have("vayu-verify"):
        code, text = ctx.run(["vayu-verify"], timeout=300)
        for section, what, fix in parse_verify(text):
            if what in seen:
                continue
            out.append(F.finding(f"verify:{F.short_hash(section, what, n=8)}", "warn", "vayu", what,
                                 f"vayu-verify, {section or 'drift'}: this machine differs from ~/dotfiles. "
                                 "Re-running Vayu's install.sh puts it back.",
                                 fix_from(fix, "vayu-verify's suggestion")))
    return out


# ===================================================================== disk
def check_disk(ctx):
    out, seen, rows = [], set(), []
    d = ctx.cfg["disk"]
    for p in d["paths"]:
        try:
            st = os.statvfs(p)
        except OSError:
            continue
        dev = (st.f_blocks, st.f_bfree, st.f_bavail)   # one filesystem (btrfs subvolumes have their own st_dev)
        if dev in seen:
            continue
        seen.add(dev)
        total = st.f_blocks * st.f_frsize
        free = st.f_bavail * st.f_frsize
        used = total - st.f_bfree * st.f_frsize
        pct = 100.0 * used / max(1, used + free)
        rows.append({"path": p, "total": total, "used": used, "free": free, "percent": round(pct, 1)})
        sev = "error" if pct >= d["error_percent"] else "warn" if pct >= d["warn_percent"] else None
        if sev:
            out.append(F.finding(f"disk:{p}", sev, "disk", f"{p} is {pct:.0f}% full",
                                 f"{F.human_bytes(free)} free of {F.human_bytes(total)}. The Disk findings below "
                                 "say what can go.", None, percent=round(pct, 1)))
    ctx.resources["disks"] = rows
    return out


def parse_docker_df(text):
    """`docker system df --format '{{json .}}'` as {type: {total, active, size, reclaim}}."""
    out = {}
    for rec in journal.parse_lines(text or ""):
        t = rec.get("Type")
        if not t:
            continue
        out[t] = {"total": int(rec.get("TotalCount") or 0), "active": int(rec.get("Active") or 0),
                  "size": size_bytes(rec.get("Size")), "reclaim": size_bytes(rec.get("Reclaimable"))}
    return out


def parse_iso(ts):
    """Docker's times (2026-11-02T10:00:00.123456789Z) as epoch seconds."""
    import calendar
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)", ts or "")
    if not m or m.group(1) == "0001":
        return 0
    return calendar.timegm(tuple(int(x) for x in m.groups()) + (0, 0, 0))


def docker_running(ctx):
    """Without waking a socket-activated daemon: systemd's word first."""
    if ctx.have("systemctl"):
        code, text = ctx.run(["systemctl", "is-active", "docker.service"], timeout=10)
        if text.strip() in ("active", "inactive", "failed"):
            return text.strip() == "active"
    return ctx.run(["docker", "info", "--format", "x"], timeout=10)[0] == 0


def check_docker(ctx):
    dc = ctx.cfg["docker"]
    if not dc.get("enabled", True) or not ctx.have("docker"):
        return []
    if not docker_running(ctx):
        ctx.resources["docker"] = {"running": False}
        return []
    out = []
    code, text = ctx.run(["docker", "system", "df", "--format", "{{json .}}"], timeout=120)
    df = parse_docker_df(text) if code == 0 else {}
    res = {"running": True, "df": df}
    warn_at = dc["reclaim_warn_gb"] * GB

    # dangling (untagged) images
    code, text = ctx.run(["docker", "images", "--filter", "dangling=true", "--format", "{{json .}}"], timeout=60)
    dangling = list(journal.parse_lines(text)) if code == 0 else []
    dsize = sum(size_bytes(i.get("Size")) for i in dangling)
    res["dangling_images"] = {"count": len(dangling), "size": dsize}
    if dangling:
        out.append(F.finding("docker:dangling", "warn" if dsize >= warn_at else "info", "disk",
                             f"Docker: {len(dangling)} untagged images ({F.human_bytes(dsize)})",
                             "Images left behind by rebuilds: no tag, no container uses them.",
                             F.fix("Remove untagged images (no container uses them)",
                                   F.cmd("docker image prune -f"))))
    img = df.get("Images", {})
    unused = max(0, img.get("reclaim", 0) - dsize)
    if unused >= GB:
        days = int(dc["unused_image_days"])
        out.append(F.finding("docker:images", "warn" if unused >= warn_at else "info", "disk",
                             f"Docker can free {F.human_bytes(unused)} of unused images",
                             f"{img.get('total', 0)} images, {img.get('active', 0)} used by a container. "
                             f"The fix removes images no container uses that are older than {days} days "
                             "(they download again when needed).",
                             F.fix(f"Remove images no container uses, older than {days} days",
                                   F.cmd(f"docker image prune -a -f --filter until={days * 24}h"))))
    bc = df.get("Build Cache", {})
    if bc.get("reclaim", 0) >= 500 * MB:
        out.append(F.finding("docker:buildcache", "warn" if bc["reclaim"] >= warn_at else "info", "disk",
                             f"Docker's build cache can free {F.human_bytes(bc['reclaim'])}",
                             "Cached build layers; the next build of the same thing is slower once.",
                             F.fix("Clear Docker's unused build cache", F.cmd("docker builder prune -f"))))

    # containers stopped more than exited_days ago
    code, text = ctx.run(["docker", "ps", "-a", "--filter", "status=exited", "--filter", "status=created",
                          "--format", "{{.ID}}"], timeout=60)
    ids = text.split() if code == 0 else []
    old = []
    if ids:
        code, text = ctx.run(["docker", "inspect", "--format",
                              "{{.Id}}\t{{.Name}}\t{{.State.FinishedAt}}\t{{.Created}}", *ids], timeout=60)
        cutoff = ctx.now - int(dc["exited_days"]) * 86400
        for line in text.splitlines() if code == 0 else []:
            parts = line.split("\t")
            if len(parts) < 4:
                continue
            ended = parse_iso(parts[2]) or parse_iso(parts[3])
            if ended and ended < cutoff:
                old.append((parts[0][:12], parts[1].lstrip("/")))
    res["old_containers"] = len(old)
    if old:
        names = ", ".join(n for _, n in old[:5]) + (f" and {len(old) - 5} more" if len(old) > 5 else "")
        out.append(F.finding("docker:containers", "info", "disk",
                             f"Docker: {len(old)} containers stopped over {dc['exited_days']} days ago",
                             f"{names}. Their volumes are kept.",
                             F.fix("Remove containers that stopped long ago (their volumes stay)",
                                   F.cmd("docker rm " + " ".join(i for i, _ in old)))))

    # dangling volumes: reported, never fixed (they hold data)
    code, text = ctx.run(["docker", "volume", "ls", "--filter", "dangling=true", "--format", "{{.Name}}"],
                         timeout=60)
    vols = text.split() if code == 0 else []
    vr = df.get("Local Volumes", {}).get("reclaim", 0)
    res["dangling_volumes"] = {"count": len(vols), "size": vr}
    if vols:
        out.append(F.finding("docker:volumes", "info", "disk",
                             f"Docker: {len(vols)} volumes no container uses ({F.human_bytes(vr)})",
                             "Volumes hold data (databases, uploads), so Dhanvantari never offers to remove them. "
                             "Look first: `docker volume ls -f dangling=true`, then `docker volume rm NAME` "
                             "for the ones you're sure about.", None))
    ctx.resources["docker"] = res
    return out


def parse_paccache(text):
    """paccache's dry run as (candidates, bytes):
    "==> finished dry run: 12 candidates (disk space saved: 1.20 GiB)"."""
    m = re.search(r"finished dry run:\s*(\d+)\s+candidates?\s*\(disk space saved:\s*([\d.]+\s*\w+)\)", text or "")
    if not m:
        return 0, 0
    return int(m.group(1)), human_size(m.group(2))


def tree(path, newest=0, budget=None):
    """(bytes, newest mtime) of a folder, without following links."""
    total = 0
    stack = [path]
    while stack:
        p = stack.pop()
        try:
            with os.scandir(p) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    newest = max(newest, st.st_mtime)
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    else:
                        total += st.st_blocks * 512
        except OSError:
            continue
    return total, newest


def check_caches(ctx):
    c = ctx.cfg["caches"]
    out, res = [], {}
    # pacman
    pkg = "/var/cache/pacman/pkg"
    if os.path.isdir(pkg) and ctx.have("paccache"):
        size, _ = tree(pkg)
        _, keep2 = parse_paccache(ctx.run(["paccache", "-dk2"], timeout=120)[1])
        _, gone = parse_paccache(ctx.run(["paccache", "-duk0"], timeout=120)[1])
        res["pacman"] = {"size": size, "reclaim": keep2 + gone}
        if keep2 + gone >= c["pacman_warn_gb"] * GB:
            out.append(F.finding("cache:pacman", "warn", "disk",
                                 f"pacman's cache can free {F.human_bytes(keep2 + gone)}",
                                 f"{F.human_bytes(size)} of downloaded packages. The fix keeps the two newest "
                                 "versions of each installed package (to roll back) and drops the rest, and the "
                                 "packages of what's no longer installed.",
                                 F.fix("Trim pacman's package cache (paccache, from pacman-contrib)",
                                       F.cmd("paccache -rk2", "root"), F.cmd("paccache -ruk0", "root"))))
    # yay / paru build folders
    days = int(c["build_days"])
    for name, base in (("yay", os.path.join(ctx.home, ".cache/yay")),
                       ("paru", os.path.join(ctx.home, ".cache/paru/clone"))):
        if not os.path.isdir(base):
            continue
        old, size_old, size_all = [], 0, 0
        for e in os.scandir(base):
            if not e.is_dir(follow_symlinks=False):
                continue
            s, newest = tree(e.path, e.stat(follow_symlinks=False).st_mtime)
            size_all += s
            if ctx.now - newest > days * 86400:
                old.append(e.name)
                size_old += s
        res[name] = {"size": size_all, "reclaim": size_old, "old": len(old)}
        if size_old >= c["build_warn_gb"] * GB:
            out.append(F.finding(f"cache:{name}", "warn", "disk",
                                 f"{name}: {F.human_bytes(size_old)} of old build folders",
                                 f"{len(old)} AUR build folders untouched for {days}+ days in {base} "
                                 f"({F.human_bytes(size_all)} in all). They're rebuilt from source when needed.",
                                 F.fix(f"Remove {name} build folders untouched for {days} days",
                                       F.cmd(f"find {shlex.quote(base)} -mindepth 1 -maxdepth 1 -type d "
                                             f"-mtime +{days} -exec rm -rf {{}} +"))))
    # big, untouched ~/.cache folders
    cache = os.path.join(ctx.home, ".cache")
    skip = {"yay", "paru"} | set(c.get("skip") or [])
    big = []
    if os.path.isdir(cache):
        for e in os.scandir(cache):
            if e.name in skip or not e.is_dir(follow_symlinks=False):
                continue
            s, newest = tree(e.path, e.stat(follow_symlinks=False).st_mtime)
            big.append({"name": e.name, "size": s, "newest": newest})
            if s >= c["big_gb"] * GB and ctx.now - newest > c["untouched_days"] * 86400:
                out.append(F.finding(f"cache:home:{e.name}", "warn", "disk",
                                     f"~/.cache/{e.name}: {F.human_bytes(s)}, untouched for "
                                     f"{int((ctx.now - newest) // 86400)} days",
                                     "A cache nothing has written to in a month. Whatever made it rebuilds it "
                                     "if it needs it again.",
                                     F.fix(f"Delete ~/.cache/{e.name}",
                                           F.cmd(f"rm -rf {shlex.quote(e.path)}"))))
    res["home_cache"] = sorted(big, key=lambda b: -b["size"])[:8]
    # the journal and coredumps
    code, text = ctx.run(["journalctl", "--disk-usage"], timeout=30)
    m = re.search(r"take up ([\d.]+\s*[KMGT]?)", text or "")
    if m:
        size = human_size(m.group(1))
        res["journal"] = {"size": size}
        if size >= c["journal_warn_gb"] * GB:
            out.append(F.finding("cache:journal", "warn", "disk", f"The journal takes {F.human_bytes(size)}",
                                 "Old logs. The fix keeps the newest 500 MB.",
                                 F.fix("Trim the journal to 500 MB", F.cmd("journalctl --vacuum-size=500M", "root"))))
    cd = "/var/lib/systemd/coredump"
    if os.path.isdir(cd):
        size, _ = tree(cd)
        res["coredumps"] = {"size": size}
        if size >= c["coredump_warn_gb"] * GB:
            out.append(F.finding("cache:coredumps", "warn", "disk", f"Core dumps take {F.human_bytes(size)}",
                                 "Saved crashes (coredumpctl lists them). The fix removes those older than a week.",
                                 F.fix("Remove core dumps older than a week",
                                       F.cmd(f"find {cd} -type f -mtime +7 -delete", "root"))))
    ctx.resources["caches"] = res
    return out


# ===================================================================== memory
def read_proc(proc="/proc"):
    """{pid: {comm, cmd, rss, cpu, start, ppid, unit}} for every process
    (rss in bytes, cpu and start in clock ticks)."""
    out = {}
    page = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
    for name in os.listdir(proc):
        if not name.isdigit():
            continue
        base = os.path.join(proc, name)
        try:
            with open(os.path.join(base, "stat")) as f:
                stat = f.read()
            with open(os.path.join(base, "statm")) as f:
                rss = int(f.read().split()[1]) * page
        except (OSError, ValueError, IndexError):
            continue
        r = stat.rfind(")")
        comm = stat[stat.find("(") + 1:r]
        rest = stat[r + 2:].split()
        try:
            ppid, tty, cpu, start = int(rest[1]), int(rest[4]), int(rest[11]) + int(rest[12]), int(rest[19])
        except (ValueError, IndexError):
            continue
        if rss == 0:
            continue
        try:
            with open(os.path.join(base, "cmdline"), "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except OSError:
            cmd = ""
        unit = ""
        try:
            with open(os.path.join(base, "cgroup")) as f:
                cg = f.read().strip().rsplit("/", 1)[-1]
            unit = cg if cg.endswith((".service", ".scope")) else ""
        except OSError:
            pass
        out[int(name)] = {"comm": comm, "cmd": cmd[:300], "rss": rss, "cpu": cpu, "start": start, "ppid": ppid,
                          "tty": tty, "unit": unit}
    return out


def idle_hogs(prev, cur, elapsed, cfg, hz=100):
    """Processes over hog_mb resident that used under idle_cpu_percent of a
    CPU since the last sweep. prev: {pid: {cpu, start}} from then (a pid
    whose start differs was reused: skipped), elapsed: seconds between."""
    m = cfg["memory"]
    allow = set(m.get("allowlist") or [])
    out = []
    if elapsed <= 0:
        return out
    for pid, p in cur.items():
        if p["rss"] < m["hog_mb"] * MB:
            continue
        first = (p["cmd"].split() or [""])[0]
        if p["comm"] in allow or os.path.basename(first) in allow:
            continue
        before = prev.get(str(pid)) or prev.get(pid)
        if not before or before.get("start") != p["start"]:
            continue
        used = (p["cpu"] - before.get("cpu", 0)) / hz
        pct = 100.0 * used / elapsed
        if pct < m["idle_cpu_percent"]:
            out.append(dict(p, pid=pid, cpu_percent=round(pct, 3)))
    return sorted(out, key=lambda p: -p["rss"])


def duplicates(cur, managers):
    """The same daemon running more than once: identical command lines with
    no terminal whose parent is a service manager (pid 1 or a user's
    systemd). Shells left behind by a terminal keep theirs, so they don't count."""
    groups = {}
    for pid, p in cur.items():
        if p["ppid"] in managers and p["cmd"] and not p.get("tty"):
            groups.setdefault(p["cmd"], []).append(pid)
    return {cmd: sorted(pids) for cmd, pids in groups.items() if len(pids) > 1}


def parse_pressure(text):
    """/proc/pressure/memory as {"some": {"avg10":.., "avg60":.., "avg300":..}, "full": {...}}."""
    out = {}
    for line in (text or "").splitlines():
        parts = line.split()
        if not parts:
            continue
        out[parts[0]] = {k: float(v) for k, v in (x.split("=") for x in parts[1:] if "=" in x) if k != "total"}
    return out


def parse_meminfo(text):
    out = {}
    for line in (text or "").splitlines():
        k, _, v = line.partition(":")
        try:
            out[k.strip()] = int(v.split()[0]) * 1024
        except (ValueError, IndexError):
            continue
    return out


def hint(p):
    if p.get("unit", "").endswith(".service"):
        return f"the service {p['unit']}"
    if p.get("unit", "").endswith(".scope"):
        return f"started by your session ({p['unit']})"
    return "a process"


def check_memory(ctx):
    m = ctx.cfg["memory"]
    out = []
    cur = read_proc(ctx.proc)
    hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    prev = ctx.prev.get("procs") or {}
    elapsed = ctx.now - ctx.prev.get("at", ctx.now)
    hogs = idle_hogs(prev, cur, elapsed, ctx.cfg, hz) if prev else []
    for p in hogs[:8]:
        unit = p.get("unit", "")
        fix = None
        if unit.endswith(".service") and not unit.startswith("user@"):
            fix = F.fix(f"Restart {unit}: it gives the memory back and starts fresh",
                        F.cmd(f"systemctl --user restart {unit}", "user"))
        out.append(F.finding(f"hog:{p['comm']}", "warn", "memory",
                             f"{p['comm']} holds {F.human_bytes(p['rss'])} and sits idle",
                             f"PID {p['pid']}, {hint(p)}: {p['cmd'][:160]}\nIt used {p['cpu_percent']:.2f}% of a CPU "
                             f"over the last {int(elapsed // 3600) or 1} h. If you don't need it, stop it; if it's "
                             "always like this, add it to [memory] allowlist.", fix, pid=p["pid"]))
    # remember the big ones' CPU time for the next sweep
    ctx.state["procs"] = {str(pid): {"cpu": p["cpu"], "start": p["start"]} for pid, p in cur.items()
                          if p["rss"] >= m["hog_mb"] * MB / 2}
    ctx.state["at"] = ctx.now
    managers = {1} | {pid for pid, p in cur.items() if p["comm"] == "systemd"}
    for cmd, pids in duplicates(cur, managers).items():
        comm = cur[pids[0]]["comm"]
        if comm in ("systemd", "(sd-pam)"):
            continue
        out.append(F.finding(f"dup:{F.short_hash(cmd, n=8)}", "warn", "memory",
                             f"{comm} is running {len(pids)} times",
                             f"PIDs {', '.join(map(str, pids))}: {cmd[:160]}\nA daemon usually runs once; two "
                             "copies may fight over the same files or sockets.", None))
    try:
        with open("/proc/pressure/memory") as f:
            pr = parse_pressure(f.read())
    except OSError:
        pr = {}
    full60 = pr.get("full", {}).get("avg60", 0.0)
    some300 = pr.get("some", {}).get("avg300", 0.0)
    if full60 >= m["pressure_full_avg60"]:
        out.append(F.finding("memory:pressure", "error", "memory", "The system is stalling for memory",
                             f"Every task waited for memory {full60:.1f}% of the last minute. Close something big.",
                             None))
    elif some300 >= m["pressure_some_avg300"]:
        out.append(F.finding("memory:pressure", "warn", "memory", "Memory is tight",
                             f"Some task waited for memory {some300:.1f}% of the last 5 minutes.", None))
    try:
        with open("/proc/meminfo") as f:
            mi = parse_meminfo(f.read())
    except OSError:
        mi = {}
    st, sf = mi.get("SwapTotal", 0), mi.get("SwapFree", 0)
    used_pct = 100.0 * (st - sf) / st if st else 0.0
    if st and used_pct >= m["swap_warn_percent"]:
        sev = "error" if used_pct >= m["swap_error_percent"] else "warn"
        out.append(F.finding("memory:swap", sev, "memory", f"Swap is {used_pct:.0f}% used",
                             f"{F.human_bytes(st - sf)} of {F.human_bytes(st)}.", None))
    ctx.resources["memory"] = {
        "total": mi.get("MemTotal", 0), "available": mi.get("MemAvailable", 0), "swap_total": st,
        "swap_used": st - sf, "pressure": pr,
        "top": [{"pid": pid, "comm": p["comm"], "rss": p["rss"], "unit": p["unit"]}
                for pid, p in sorted(cur.items(), key=lambda kv: -kv[1]["rss"])[:8]],
        "hogs": [{"pid": p["pid"], "comm": p["comm"], "rss": p["rss"], "unit": p.get("unit", "")} for p in hogs[:8]],
    }
    return out


# ===================================================================== logs
def check_logs(ctx):
    """Counts each tool's errors and warnings since the last sweep (only
    the new journal lines: --cursor-file) into the 14-day trend."""
    keep = int(ctx.cfg["logs"]["days"])
    os.makedirs(config.state_dir(), exist_ok=True)
    counts = journal.update_counts(store.path("journal.cursor"), ctx.run)

    def go(trend):
        journal.merge_trend(trend, counts, keep, ctx.now)
    store.update("trend.json", go)
    return []


CHECKS = [("units", check_units), ("vayu", check_vayu), ("disk", check_disk), ("docker", check_docker),
          ("caches", check_caches), ("memory", check_memory), ("logs", check_logs)]


def sweep(cfg, only=None, runner=run):
    """Runs every check (or the ones named); a check that breaks becomes an
    info finding instead of stopping the rest. Returns (findings,
    resources, procs-state)."""
    prev = store.load("procs.json")
    ctx = Ctx(cfg, runner=runner, prev=prev)
    out = []
    for name, fn in CHECKS:
        if only and name not in only:
            continue
        t0 = time.monotonic()
        try:
            got = fn(ctx)
            for f in got:
                f.setdefault("check", name)
            out += got
        except Exception as e:   # noqa: BLE001 (one broken check must not stop the others)
            log.exception("the %s check failed", name)
            out.append(F.finding(f"dhanvantari:{name}", "info", "dhanvantari", f"The {name} check failed",
                                 f"{type(e).__name__}: {e}. `journalctl --user -u dhanvantari-check` has the "
                                 "traceback.", None, check=name))
        log.info("%s: %.1f s", name, time.monotonic() - t0)
    return out, ctx.resources, ctx.state
