"""Phase-0 throwaway: shell hook that journals every event and blocks git push."""
import json
import os
import sys
import time

LOG = os.environ.get("NUSM_PROBE_LOG", os.path.join(os.path.dirname(__file__), "hook-events.jsonl"))

payload = json.loads(sys.stdin.read() or "{}")
slim = {
    "ts": time.time(),
    "event": payload.get("hook_event_name"),
    "tool": payload.get("tool_name"),
    "session": payload.get("session_id"),
    "extra_keys": sorted((payload.get("extra") or {}).keys()),
}
extra = payload.get("extra") or {}
for k in ("child_role", "duration_ms", "model", "provider", "usage", "status_code", "error"):
    if k in extra:
        slim[k] = extra[k] if isinstance(extra[k], (int, float, str, type(None))) else str(extra[k])[:300]
with open(LOG, "a", encoding="utf-8") as f:
    f.write(json.dumps(slim) + "\n")

if payload.get("hook_event_name") == "pre_tool_call" and payload.get("tool_name") == "terminal":
    cmd = (payload.get("tool_input") or {}).get("command", "")
    import re
    if re.search(r"\bgit\b.*\bpush\b", cmd):
        print(json.dumps({"action": "block", "message": "Now U See Me: agents never push (design §6.5)"}))
