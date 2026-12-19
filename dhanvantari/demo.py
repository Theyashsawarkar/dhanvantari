"""DHANVANTARI_DEMO=1: made-up findings, trend and resources for
screenshots and trying it out. Every name and number here is invented;
nothing runs, nothing changes."""
import time

from . import findings as F

GB = 1000 ** 3
MB = 1000 ** 2


def findings():
    now = time.time()
    return F.ordered([
        F.finding("crashloop:user:photo-indexer.service", "error", "units", "photo-indexer.service is in a crash loop",
                  "It failed 42 times since 09:10 (last result: exit-code). systemd restarts it each time, so it never "
                  "stays down long enough to show as failed.",
                  F.fix("Stop photo-indexer.service's restart loop; start it again once what it needs is up",
                        F.cmd("systemctl --user stop photo-indexer.service"),
                        F.cmd("systemctl --user reset-failed photo-indexer.service")),
                  unit="photo-indexer.service", scope="user", at=now - 240),
        F.finding("docker:images", "warn", "disk", "Docker can free 48.6 GB of unused images",
                  "212 images, 9 used by a container. The fix removes images no container uses that are older than "
                  "30 days (they download again when needed).",
                  F.fix("Remove images no container uses, older than 30 days",
                        F.cmd("docker image prune -a -f --filter until=720h"))),
        F.finding("cache:pacman", "warn", "disk", "pacman's cache can free 6.1 GB",
                  "7.9 GB of downloaded packages. The fix keeps the two newest versions of each installed package "
                  "(to roll back) and drops the rest, and the packages of what's no longer installed.",
                  F.fix("Trim pacman's package cache (paccache, from pacman-contrib)",
                        F.cmd("paccache -rk2", "root"), F.cmd("paccache -ruk0", "root"))),
        F.finding("hog:speech-worker", "warn", "memory", "speech-worker holds 512.4 MB and sits idle",
                  "PID 4242, the service speech-worker.service: /usr/bin/python3 -m speech_worker --serve\nIt used "
                  "0.02% of a CPU over the last 6 h. If you don't need it, stop it; if it's always like this, add it "
                  "to [memory] allowlist.",
                  F.fix("Restart speech-worker.service: it gives the memory back and starts fresh",
                        F.cmd("systemctl --user restart speech-worker.service")), pid=4242),
        F.finding("sig:3fa1c2d4e5f6", "warn", "logs", "status-bar: a new error",
                  "module clock: failed to parse format string '{:%H:%M}'\n\nSeen 3 times since it first appeared "
                  "12 min ago.", None, sig="3fa1c2d4e5f6", tool="status-bar"),
        F.finding("kosha:notes:ab12cd", "warn", "vayu", "notes: has local changes (updates are refused)",
                  "From `kosha doctor`. It suggests: `git -C ~/.local/share/notes status`.",
                  F.fix("kosha doctor's suggestion for notes", F.cmd("git -C ~/.local/share/notes status"))),
        F.finding("docker:volumes", "info", "disk", "Docker: 6 volumes no container uses (2.4 GB)",
                  "Volumes hold data (databases, uploads), so Dhanvantari never offers to remove them. Look first: "
                  "`docker volume ls -f dangling=true`, then `docker volume rm NAME` for the ones you're sure about.",
                  None),
    ])


def meta():
    now = time.time()
    return {"checked": now - 2 * 3600, "took": 7.4, "watching_since": now - 9 * 3600, "resources": resources()}


def resources():
    return {
        "disks": [{"path": "/", "total": 238 * GB, "used": 171 * GB, "free": 67 * GB, "percent": 71.8}],
        "docker": {"running": True, "df": {
            "Images": {"total": 212, "active": 9, "size": 61 * GB, "reclaim": 48.6 * GB},
            "Containers": {"total": 14, "active": 4, "size": 6 * MB, "reclaim": 6 * MB},
            "Local Volumes": {"total": 31, "active": 9, "size": 5.5 * GB, "reclaim": 2.4 * GB},
            "Build Cache": {"total": 0, "active": 0, "size": 0, "reclaim": 0}},
            "dangling_images": {"count": 0, "size": 0}, "dangling_volumes": {"count": 6, "size": 2.4 * GB},
            "old_containers": 0},
        "caches": {"pacman": {"size": 7.9 * GB, "reclaim": 6.1 * GB},
                   "yay": {"size": 3.2 * GB, "reclaim": 0.6 * GB, "old": 4},
                   "journal": {"size": 412 * MB}, "coredumps": {"size": 38 * MB},
                   "home_cache": [{"name": "pip", "size": 1.8 * GB}, {"name": "go-build", "size": 1.1 * GB},
                                  {"name": "thumbnails", "size": 420 * MB}]},
        "memory": {"total": 16 * GB, "available": 7.2 * GB, "swap_total": 8 * GB, "swap_used": 0.9 * GB,
                   "pressure": {"some": {"avg10": 0.0, "avg60": 0.1, "avg300": 0.2}},
                   "hogs": [{"pid": 4242, "comm": "speech-worker", "rss": 512.4 * MB,
                             "unit": "speech-worker.service"}],
                   "top": [{"pid": 1200, "comm": "browser", "rss": 1.9 * GB, "unit": ""},
                           {"pid": 4242, "comm": "speech-worker", "rss": 512.4 * MB,
                            "unit": "speech-worker.service"}]},
    }


def trend():
    from . import journal
    now = time.time()
    shapes = {"photo-indexer": [0] * 12 + [5, 38], "status-bar": [0] * 10 + [1, 0, 2, 3],
              "notes-sync": [1, 0, 0, 2, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0], "kernel": [0] * 14,
              "bluetoothd": [2, 1, 3, 2, 2, 4, 1, 2, 3, 2, 1, 2, 2, 1], "vyom": [0] * 13 + [0]}
    warns = {"photo-indexer": [0] * 12 + [3, 12], "status-bar": [4, 3, 5, 2, 4, 6, 3, 2, 4, 3, 5, 2, 6, 4],
             "notes-sync": [3, 2, 4, 1, 2, 3, 2, 1, 2, 3, 1, 2, 3, 2], "kernel": [6, 4, 7, 5, 6, 8, 5, 6, 7, 5, 4, 6,
                                                                                 5, 7],
             "bluetoothd": [9, 8, 11, 7, 10, 9, 8, 12, 9, 10, 8, 9, 11, 6], "vyom": [0] * 12 + [1, 2]}
    out = {}
    for tool in shapes:
        out[tool] = {}
        for i in range(14):
            day = journal.day_of(now - (13 - i) * 86400)
            out[tool][day] = [shapes[tool][i], warns[tool][i]]
    return out


def lines(tool):
    stamp = time.strftime("%Y-%m-%dT%H:%M", time.localtime())
    if tool == "photo-indexer":
        return "\n".join(f"{stamp}:{s:02d}+05:30 photo-indexer[{3100 + s}]: error: database at localhost:5432 refused "
                         "the connection" for s in (2, 14, 26, 38, 50))
    return f"{stamp}:05+05:30 {tool}[2211]: warning: something made-up happened (demo data)"
