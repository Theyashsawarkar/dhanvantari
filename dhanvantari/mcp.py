"""`dhanvantari mcp`: an MCP server on stdio for AI agents (JSON-RPC 2.0,
one message per line). Tools: status, findings, logs, check and fix. fix
goes through dvarapala like every fix: the agent proposes, you approve.
"""
import json
import logging
import sys
import time

from . import VERSION, checks, config, findings as F, fixes, store
from . import logs as L

log = logging.getLogger("dhanvantari")
PROTOCOL = "2025-06-18"

TOOLS = [
    {"name": "status", "description": "Is the desktop healthy? Counts of errors and warnings, the headline of each "
                                      "finding, when the last sweep ran.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "findings", "description": "Every current finding in full: id, severity, area, title, detail, and the "
                                        "fix's exact commands when there is one. include_ignored adds muted ones.",
     "inputSchema": {"type": "object", "properties": {"include_ignored": {"type": "boolean"}}}},
    {"name": "logs", "description": "Errors and warnings per tool per day (the last N days). With tool: that tool's "
                                    "trend and its recent journal lines.",
     "inputSchema": {"type": "object", "properties": {"tool": {"type": "string"},
                                                      "days": {"type": "integer", "minimum": 1, "maximum": 14}}}},
    {"name": "check", "description": "Run the health sweep now (units, Vayu drift, disk, Docker, caches, memory, logs; "
                                     "takes seconds to a minute) and return the findings. Changes nothing.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "fix", "description": "Propose a finding's fix to the user: its exact commands open in dvarapala's "
                                   "approval window and run only if the user approves them. Waits for the answer. "
                                   "Pass why: what the user asked for.",
     "inputSchema": {"type": "object", "required": ["id"],
                     "properties": {"id": {"type": "string"}, "why": {"type": "string"}}}},
]


def text_result(data, error=False):
    return {"content": [{"type": "text", "text": json.dumps(data, indent=1) if not isinstance(data, str) else data}],
            "isError": error}


def call(name, args, cfg):
    if name == "status":
        shown, hidden, meta = store.current(cfg)
        return text_result({"counts": F.counts(shown), "ignored": len(hidden), "last_check": meta.get("checked"),
                            "findings": [{"id": f["id"], "severity": f["severity"], "title": f["title"]}
                                         for f in shown]})
    if name == "findings":
        shown, hidden, _ = store.current(cfg)
        return text_result(shown + ([dict(f, ignored=True) for f in hidden] if args.get("include_ignored") else []))
    if name == "logs":
        days = int(args.get("days") or 7)
        tool = args.get("tool")
        trend = L.trend()
        if tool:
            return text_result({"tool": tool, "days": L.rows(trend.get(tool, {}), days),
                                "recent": L.recent(tool, 40)})
        return text_result(L.table(trend, days))
    if name == "check":
        if config.demo():
            shown, _, _ = store.current(cfg)
            return text_result(shown)
        found, res, procs = checks.sweep(cfg)
        from .cli import save_sweep
        save_sweep(found, res, procs, None, 0)
        shown, _, _ = store.current(cfg)
        return text_result(shown)
    if name == "fix":
        f = store.find(args.get("id", ""), cfg)
        if f is None:
            return text_result(f"No finding {args.get('id')!r}: call findings for the ids.", True)
        if not f.get("fix"):
            return text_result(f"{f['title']}: there's no fix to propose (report only).", True)
        req = fixes.request(f, "Dhanvantari (for an AI agent)")
        if args.get("why"):
            req["reason"] = f"{req['reason']} Asked: {args['why']}"
        if config.demo():
            return text_result({"demo": True, "would_send": req})
        code, result = fixes.send(req)
        if code == 0:
            store.cleared(f["id"])
        return text_result({"outcome": fixes.OUTCOME.get(code, f"exit {code}"), "result": result}, code not in (0,))
    return None


def serve(cfg, inp=sys.stdin, out=sys.stdout):
    def reply(mid, result=None, error=None):
        msg = {"jsonrpc": "2.0", "id": mid}
        msg.update({"error": error} if error else {"result": result})
        out.write(json.dumps(msg) + "\n")
        out.flush()

    for line in inp:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            reply(None, error={"code": -32700, "message": "parse error"})
            continue
        mid, method, params = req.get("id"), req.get("method", ""), req.get("params") or {}
        if mid is None:
            continue   # a notification (notifications/initialized...): nothing to answer
        if method == "initialize":
            reply(mid, {"protocolVersion": params.get("protocolVersion", PROTOCOL),
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "dhanvantari", "version": VERSION},
                        "instructions": "Dhanvantari is the desktop's health tracker. Read status or findings "
                                        "before guessing why something is broken. Never clean or fix by hand what "
                                        "it reports: call fix, which asks the user through dvarapala."})
        elif method == "ping":
            reply(mid, {})
        elif method == "tools/list":
            reply(mid, {"tools": TOOLS})
        elif method == "tools/call":
            t0 = time.monotonic()
            try:
                res = call(params.get("name"), params.get("arguments") or {}, cfg)
            except Exception as e:   # noqa: BLE001 (a tool error is the agent's to see, not a dead server)
                log.exception("mcp %s failed", params.get("name"))
                res = text_result(f"{type(e).__name__}: {e}", True)
            if res is None:
                reply(mid, error={"code": -32602, "message": f"unknown tool {params.get('name')!r}"})
            else:
                log.info("mcp %s: %.2f s", params.get("name"), time.monotonic() - t0)
                reply(mid, res)
        else:
            reply(mid, error={"code": -32601, "message": f"unknown method {method!r}"})
    return 0
