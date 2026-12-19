"""Fixes go through dvarapala, always.

Dhanvantari never cleans or repairs anything by itself: a fix is the exact
commands, shown to you in dvarapala's approval window, where you tick the
ones to run (root ones ask for your password). Only what you approve runs.
"""
import json
import logging
import shutil
import subprocess

log = logging.getLogger("dhanvantari")

REQUESTER = "Dhanvantari"


def request(f, requester=REQUESTER):
    """The JSON dvarapala reads on stdin for one finding's fix."""
    fx = f.get("fix") or {}
    cmds = []
    for c in fx.get("commands") or []:
        item = {"cmd": c["cmd"], "why": c.get("why") or fx.get("why") or f["title"], "as": c.get("as", "user")}
        if c.get("cwd"):
            item["cwd"] = c["cwd"]
        cmds.append(item)
    return {"requester": requester, "reason": f"{f['title']}. {fx.get('why', '')}".strip(), "commands": cmds}


def describe(f):
    """The commands as you'd read them: '$ cmd' for you, '# cmd' as root."""
    lines = []
    for c in (f.get("fix") or {}).get("commands") or []:
        lines.append(("# " if c.get("as") == "root" else "$ ") + c["cmd"])
    return lines


def send(req, timeout=3600):
    """Hands the request to dvarapala and waits for your answer. Returns
    (exit code, parsed result or {}). dvarapala's codes: 0 all approved and
    ran, 1 one failed, 3 nothing ran (declined or timed out), 4 some
    declined, 2 a bad request."""
    if not shutil.which("dvarapala"):
        return 127, {"error": "dvarapala isn't installed: the fix needs your approval through it "
                              "(github.com/Theyashsawarkar/dvarapala)"}
    try:
        p = subprocess.run(["dvarapala"], input=json.dumps(req), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 3, {"error": "no answer in time"}
    except OSError as e:
        return 2, {"error": str(e)}
    try:
        result = json.loads(p.stdout or "{}")
    except ValueError:
        result = {"output": p.stdout.strip()}
    if p.returncode not in (0, 3, 4):
        log.warning("dvarapala exit %s: %s", p.returncode, (p.stderr or "").strip()[:300])
    return p.returncode, result


OUTCOME = {0: "Done: every command ran.", 1: "A command failed: see its output.",
           3: "Nothing ran (declined, or no answer).", 4: "Some ran; you declined the rest.",
           2: "dvarapala refused the request.", 127: "dvarapala isn't installed."}
