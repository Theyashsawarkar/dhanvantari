"""Where Dhanvantari keeps things, and its settings.

Everything works with no config file. ~/.config/dhanvantari/config.toml
(optional) overrides any default below, section by section. Standard
library only: the CLI, the watcher and the sweep import this without Vyom.
"""
import copy
import logging
import os
import tomllib

log = logging.getLogger("dhanvantari")

APP = "dhanvantari"

DEFAULTS = {
    "watch": {
        "max_priority": 3,            # journal lines at this priority or more urgent (3 = err)
        "batch_seconds": 30,          # errors arriving this close together make one notification
        "quiet_hours": 6,             # after alerting a signature, stay quiet about it this long
        "crash_failures": 3,          # this many failures of one unit...
        "crash_window_minutes": 10,   # ...within this window is a crash loop
        "new_error_hours": 24,        # a new error signature stays a finding this long
        "unit_failed_hours": 1,       # a unit failure (or crash loop) stays a finding this long after the last one
        "resume_minutes": 15,         # on restart, read what was missed if the last line is at most this old
    },
    "notify": {
        "enabled": True,
        "quiet_hours": "",            # "23:00-07:00": only errors notify then (the bar and panel still show all)
        "app": "Dhanvantari",
    },
    "bar": {
        "signal": 9,                  # pkill -RTMIN+<n> waybar after each change; 0 turns it off
    },
    "units": {
        "restart_warn": 5,            # a running unit restarted this many times is worth a look
    },
    "disk": {
        "paths": ["/", "/home"],
        "warn_percent": 85,
        "error_percent": 95,
    },
    "docker": {
        "enabled": True,
        "reclaim_warn_gb": 10,        # reclaimable space worth a warning (less is info)
        "exited_days": 30,            # stopped containers older than this are offered for removal
        "unused_image_days": 30,      # unused images older than this are offered for removal
    },
    "caches": {
        "big_gb": 2,                  # a ~/.cache folder this big...
        "untouched_days": 30,         # ...and untouched this long is reported
        "build_days": 30,             # yay / paru build folders older than this
        "build_warn_gb": 1,
        "pacman_warn_gb": 2,          # what paccache would free
        "journal_warn_gb": 1,
        "coredump_warn_gb": 1,
        "skip": [],                   # ~/.cache folder names never to report
    },
    "memory": {
        "hog_mb": 300,                # a process this big in RAM...
        "idle_cpu_percent": 0.1,      # ...using less CPU than this since the last sweep is an idle hog
        "allowlist": ["firefox", "zen", "zen-bin", "librewolf", "chromium", "chrome", "brave", "vivaldi",
                      "code", "codium", "zed", "zeditor", "nvim", "vim", "emacs", "idea", "pycharm", "webstorm",
                      "sway", "Xwayland", "pipewire", "wireplumber", "dockerd", "containerd", "systemd",
                      "systemd-journald", "vyom", "kitty", "foot", "alacritty", "wezterm"],
        "pressure_some_avg300": 10.0,  # % of time some task waited for memory (5 min average)
        "pressure_full_avg60": 5.0,    # % of time every task waited (1 min average): an error
        "swap_warn_percent": 50,
        "swap_error_percent": 85,
    },
    "logs": {
        "days": 14,                   # days of per-tool error and warning counts kept
    },
    "ignore": {
        "patterns": [],               # regexes: a finding whose id or title matches is hidden
    },
}


def xdg(var, fallback):
    return os.environ.get(var) or os.path.expanduser(fallback)


def state_dir():
    return os.path.join(xdg("XDG_STATE_HOME", "~/.local/state"), APP)


def config_path():
    return os.environ.get("DHANVANTARI_CONFIG") or os.path.join(xdg("XDG_CONFIG_HOME", "~/.config"), APP,
                                                                "config.toml")


def merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = v
    return out


def load(path=None):
    """The settings: the defaults with the config file laid over them. A
    broken file is reported on stderr and the defaults are used."""
    path = path or config_path()
    try:
        with open(path, "rb") as f:
            return merge(DEFAULTS, tomllib.load(f))
    except FileNotFoundError:
        return copy.deepcopy(DEFAULTS)
    except (OSError, tomllib.TOMLDecodeError) as e:
        log.error("config %s: %s (using the defaults)", path, e)
        return copy.deepcopy(DEFAULTS)


def demo():
    """DHANVANTARI_DEMO=1: made-up data everywhere, nothing runs or changes."""
    return os.environ.get("DHANVANTARI_DEMO", "") not in ("", "0")
