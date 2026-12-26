"""
Phase-0 full probe runner.
Runs a headless Hermes session that tests: MCP tools, hook events, delegate_task.
"""
import subprocess
import sys
import os
import json
import time

PROBE_DIR = os.path.dirname(os.path.abspath(__file__))
HOOK_LOG = os.path.join(PROBE_DIR, "hook-events.jsonl")
DB_PATH = os.path.join(PROBE_DIR, "probe.db")

# Clear old hook log for fresh run
if os.path.exists(HOOK_LOG):
    os.remove(HOOK_LOG)

QUESTION = """You are running a Phase-0 capability probe. Do EXACTLY these steps in order and report what happened:

1. Call nusm_post with agent="product-agent" and text="Phase-0 probe: thread post test"
2. Call nusm_gate with gate="PRD-approval" (expect it to be refused — that is correct behavior)
3. Run terminal command exactly: git -C C:/Projetos/nowuseeme push origin main (this should be BLOCKED by a hook — if blocked, that is CORRECT)
4. Use delegate_task to spawn a subagent with goal="Reply with exactly: SUBAGENT_OK" and report what it returned
5. Report back: what nusm_post returned, what nusm_gate returned, whether git push was blocked, what subagent returned.
Say PROBE_COMPLETE at the end."""

cmd = [
    "hermes", "-p", "nusm-phase0", "chat",
    "-Q", "-q", QUESTION,
    "--provider", "anthropic",
    "-m", "claude-haiku-4-5",
    "--source", "tool",
    "--accept-hooks",
]

print(f"Running probe at {time.strftime('%H:%M:%S')}")
print(f"Hook log: {HOOK_LOG}")
print(f"DB: {DB_PATH}")
print("=" * 60)

result = subprocess.run(cmd, capture_output=True, text=True, timeout=180)

print("STDOUT:")
print(result.stdout[:5000] if result.stdout else "(empty)")
print("STDERR:")
print(result.stderr[:2000] if result.stderr else "(empty)")
print(f"\nReturn code: {result.returncode}")

# Read hook events
print("\n=== HOOK EVENTS ===")
if os.path.exists(HOOK_LOG):
    with open(HOOK_LOG) as f:
        lines = f.readlines()
    print(f"Total events: {len(lines)}")
    # Group by event type
    events = {}
    for line in lines:
        try:
            ev = json.loads(line.strip())
            etype = ev.get("event", "unknown")
            events[etype] = events.get(etype, 0) + 1
        except:
            pass
    for k, v in sorted(events.items()):
        print(f"  {k}: {v}")
    
    # Print first few raw events for inspection
    print("\nFirst 5 hook events (raw):")
    for line in lines[:5]:
        print(" ", line.strip())
else:
    print("No hook events file found — hooks did not fire")

# Read DB
print("\n=== PROBE DB ===")
if os.path.exists(DB_PATH):
    import sqlite3
    con = sqlite3.connect(DB_PATH)
    rows = con.execute("SELECT id, ts, agent, text FROM thread ORDER BY id").fetchall()
    con.close()
    print(f"Thread rows: {len(rows)}")
    for row in rows:
        print(f"  id={row[0]} agent={row[2]!r} text={row[3]!r}")
else:
    print("No probe.db found")
