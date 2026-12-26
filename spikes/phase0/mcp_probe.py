"""Phase-0 throwaway: minimal stdlib MCP stdio server (newline-delimited JSON-RPC 2.0).

Exposes two tools so we can verify that a headless Hermes session can call a
stdlib-only MCP server and that the server can persist to SQLite.
"""
import json
import os
import sqlite3
import sys
import time

DB = os.environ.get("NUSM_PROBE_DB", os.path.join(os.path.dirname(__file__), "probe.db"))


def db():
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE IF NOT EXISTS thread(id INTEGER PRIMARY KEY, ts REAL, agent TEXT, text TEXT)")
    return con


TOOLS = [
    {
        "name": "nusm_post",
        "description": "Post a message to the Now U See Me thread (stored in SQLite). Returns the message id.",
        "inputSchema": {
            "type": "object",
            "properties": {"agent": {"type": "string"}, "text": {"type": "string"}},
            "required": ["agent", "text"],
        },
    },
    {
        "name": "nusm_gate",
        "description": "Try to advance a demand past a human gate. Always refused unless the operator approved.",
        "inputSchema": {"type": "object", "properties": {"gate": {"type": "string"}}, "required": ["gate"]},
    },
]


def handle(req):
    method = req.get("method")
    if method == "initialize":
        return {
            "protocolVersion": req.get("params", {}).get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "nusm-probe", "version": "0.0.0"},
        }
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        p = req["params"]
        args = p.get("arguments", {})
        if p["name"] == "nusm_post":
            with db() as con:
                cur = con.execute(
                    "INSERT INTO thread(ts, agent, text) VALUES (?,?,?)", (time.time(), args["agent"], args["text"])
                )
            return {"content": [{"type": "text", "text": f"posted id={cur.lastrowid}"}]}
        if p["name"] == "nusm_gate":
            return {
                "content": [{"type": "text", "text": f"REFUSED: gate '{args['gate']}' requires operator approval"}],
                "isError": True,
            }
        raise KeyError(p["name"])
    if method == "ping":
        return {}
    return None


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = json.loads(line)
        if "id" not in req:  # notification
            continue
        try:
            result = handle(req)
            if result is None:
                resp = {"jsonrpc": "2.0", "id": req["id"], "error": {"code": -32601, "message": "method not found"}}
            else:
                resp = {"jsonrpc": "2.0", "id": req["id"], "result": result}
        except Exception as exc:  # throwaway probe
            resp = {"jsonrpc": "2.0", "id": req["id"], "error": {"code": -32000, "message": str(exc)}}
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
