"""Live smoke test: one real agent session through the Hermes adapter (throwaway project)."""
import os, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, "C:/Projetos/nowuseeme/src")
from nowuseeme.app import open_service  # noqa: E402
from nowuseeme.adapters import hermes  # noqa: E402

repo = Path(os.environ["TMPDIR"] if "TMPDIR" in os.environ else ".") / "nusm-smoke-repo"
repo.mkdir(exist_ok=True)
if not (repo / ".git").exists():
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / "index.html").write_text("<button>Login</button>\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], check=True)

svc = open_service()
pid = svc.register_project("smoke", str(repo))
did = svc.open_demand(pid, "Smoke: rename the Login button to Sign in", "operator")
svc.post(did, "host", "Request: rename the Login button to Sign in. There is existing code.", kind="system")
t = time.time()
res = hermes.run_agent(svc, did, "product-agent",
                       "Smoke test of the tools. Do exactly this: 1) read the thread with nusm_read_thread; "
                       "2) post ONE message to the thread with nusm_post (author product-agent) asking the operator "
                       "one interview question about this request and mentioning @scout-agent to map index.html; "
                       "3) register one claim with nusm_add_claim (kind file_line, ref index.html:1) that the button "
                       "text is Login. Then stop.", cwd=str(repo), timeout=300)
print("ok:", res["ok"], "provider:", res["provider"], "secs:", round(time.time() - t, 1))
print(res["output"][-1500:])
for r in svc.store.conn.execute("SELECT author, kind, text FROM messages WHERE demand_id=? ORDER BY id", (did,)):
    print("MSG", tuple(r))
print("claims", [tuple(r) for r in svc.store.conn.execute("SELECT agent, kind, ref FROM claims WHERE demand_id=?", (did,))])
print("runs", [tuple(r) for r in svc.store.conn.execute(
    "SELECT agent, provider, model, input_tokens, output_tokens, cache_read FROM runs WHERE demand_id=?", (did,))])
print("checkpoints", svc.store.conn.execute("SELECT count(*) FROM checkpoints").fetchone()[0])
print("DEMAND", did)
