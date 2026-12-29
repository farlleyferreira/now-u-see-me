import io
import json
import os
import subprocess
import sys
import unittest

from nowuseeme import cli, mcp_server
from nowuseeme.app import open_service
from tests.support import SRC, TempHome


def run_cli(*args, stdin=""):
    env = dict(os.environ, PYTHONPATH=str(SRC))
    return subprocess.run([sys.executable, "-m", "nowuseeme", *args], input=stdin, capture_output=True, text=True,
                          env=env, timeout=60)


class CliTest(TempHome):
    def test_cli_exit_codes(self):
        self.assertEqual(cli.main(["bogus"]), 2)
        self.assertEqual(cli.main(["status"]), 0)

    def test_cli_json_schema_version(self):
        r = run_cli("status", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["schema_version"], 1)

    def test_mcp_tools_list_over_pipe_is_utf8(self):
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
        env["PYTHONPATH"] = str(SRC)
        reqs = "\n".join(json.dumps(r) for r in (
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})) + "\n"
        r = subprocess.run([sys.executable, "-m", "nowuseeme", "mcp"], input=reqs.encode("utf-8"),
                           capture_output=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        lines = r.stdout.decode("utf-8").strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("→", lines[1])

    def test_hook_cli_blocks_push(self):
        payload = {"hook_event_name": "pre_tool_call", "tool_name": "terminal", "cwd": str(self.home),
                   "profile": "nusm-developer",
                   "tool_input": {"command": "git push origin main"}}
        r = run_cli("hook", stdin=json.dumps(payload))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["action"], "block")

    def test_doctor_runs(self):
        r = run_cli("doctor", "--json")
        self.assertIn(r.returncode, (0, 1))
        self.assertIn("checks", json.loads(r.stdout))

    def test_uninstall_requires_yes(self):
        r = run_cli("uninstall", "--json")
        self.assertEqual(r.returncode, 0)
        self.assertIn("database", json.loads(r.stdout))


class McpTest(TempHome):
    def setUp(self):
        super().setUp()
        self.svc = open_service()
        self.n = 0

    def tearDown(self):
        self.svc.store.close()
        super().tearDown()

    def rpc(self, method, params=None):
        self.n += 1
        return mcp_server.handle(self.svc, {"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})

    def tool(self, _tool, **args):
        res = self.rpc("tools/call", {"name": _tool, "arguments": args})
        text = res["content"][0]["text"]
        return (json.loads(text) if not res.get("isError") else None), res

    def test_mcp_initialize_and_list(self):
        self.assertEqual(self.rpc("initialize", {"protocolVersion": "2025-06-18"})["serverInfo"]["name"], "nowuseeme")
        names = {t["name"] for t in self.rpc("tools/list")["tools"]}
        self.assertTrue({"nusm_post", "nusm_decide", "nusm_move_card", "nusm_context"} <= names)

    def test_evaluation_flag_is_advertised(self):
        tool = next(t for t in self.rpc("tools/list")["tools"] if t["name"] == "nusm_create_card")
        self.assertEqual(tool["inputSchema"]["properties"].get("is_evaluation", {}).get("type"), "boolean")

    def test_create_card_evaluation_assignment(self):
        pid = self.svc.register_project("demo", str(self.home))
        did = self.svc.open_demand(pid, "Change", "operator")
        args = dict(demand_id=did, level="task", title="Evaluate the UI", complexity="low", impact="low", risk="low",
                    justification="evaluates the UI in app.py")
        for owner in ({}, {"assignee": "developer-agent"}):
            with self.subTest(owner=owner):
                _, raw = self.tool("nusm_create_card", **args, is_evaluation=True, **owner)
                self.assertTrue(raw.get("isError"), raw)
                self.assertIn("scout-agent", raw["content"][0]["text"])
        self.assertEqual(self.svc.store.conn.execute("SELECT count(*) FROM cards").fetchone()[0], 0)
        for flag, owner in (({"is_evaluation": True}, "scout-agent"), ({}, "developer-agent"), ({}, None)):
            result, raw = self.tool("nusm_create_card", **args, **flag, assignee=owner)
            self.assertIsNotNone(result, raw)
            row = self.svc.store.conn.execute("SELECT * FROM cards WHERE id=?", (result["card_id"],)).fetchone()
            self.assertEqual((row["is_evaluation"], row["assignee"]), (bool(flag), owner))

    def test_create_card_non_string_justification_refused(self):
        pid = self.svc.register_project("demo", str(self.home))
        did = self.svc.open_demand(pid, "Change", "operator")
        for justification in (123, ["foo.py"], 0, False):
            with self.subTest(justification=justification):
                out, raw = self.tool("nusm_create_card", demand_id=did, level="task", title="Bad",
                                     complexity="low", impact="medium", risk="low", justification=justification)
                self.assertIsNone(out)
                self.assertTrue(raw.get("isError"), raw)
                text = raw["content"][0]["text"]
                self.assertIn("REFUSED(invalid)", text)
                self.assertIn("justification must be a string", text)
        self.assertEqual(self.svc.store.conn.execute("SELECT count(*) FROM cards").fetchone()[0], 0)

    def test_mcp_refusal_is_error(self):
        out, raw = self.tool("nusm_advance_phase", demand_id="nope", actor="product-agent")
        self.assertTrue(raw["isError"])
        self.assertIn("REFUSED(unknown_demand)", raw["content"][0]["text"])

    def test_serve_over_stdio(self):
        inp = io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
                          + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        out = io.StringIO()
        mcp_server.serve(self.svc, inp, out)
        lines = out.getvalue().strip().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["id"], 1)

    def test_mcp_end_to_end_lean_demand(self):
        pid = self.tool("nusm_register_project", name="demo", root=str(self.home))[0]["project_id"]
        did = self.tool("nusm_open_demand", project_id=pid, title="Fix button label")[0]["demand_id"]
        self.tool("nusm_set_track", demand_id=did, track="lean", actor="product-agent", reason="text only")
        self.tool("nusm_save_document", demand_id=did, kind="summary", content="# Summary", author="product-agent")
        self.tool("nusm_advance_phase", demand_id=did, actor="product-agent")
        self.tool("nusm_save_document", demand_id=did, kind="summary", content="# Summary", author="product-agent")
        _, forged = self.tool("nusm_decide", demand_id=did, gate="summary", verdict="approved", actor="product-agent")
        self.assertTrue(forged["isError"])
        mid = self.svc.record_operator_message("approved", "s1", did)  # captured by the runtime hook in production
        self.tool("nusm_decide", demand_id=did, gate="summary", verdict="approved", actor="operator", message_id=mid)
        self.tool("nusm_advance_phase", demand_id=did, actor="product-agent")
        card = self.tool("nusm_create_card", demand_id=did, level="task", title="Label", complexity="low",
                         impact="low", risk="low", justification="changes label in index.html")[0]["card_id"]
        crit = self.tool("nusm_add_criterion", demand_id=did, source="prd", text="Label reads Sign in",
                         card_id=card, actor="product-agent")[0]["criterion_id"]
        self.tool("nusm_move_card", card_id=card, to_column="dev", actor="developer-agent")
        self.tool("nusm_add_evidence", demand_id=did, kind="commit", data="diff", card_id=card, commit_sha="abc", author="developer-agent")
        self.tool("nusm_move_card", card_id=card, to_column="security", actor="developer-agent")
        self.tool("nusm_add_evidence", demand_id=did, kind="security_scan", data="clean", card_id=card, author="security-agent")
        self.tool("nusm_move_card", card_id=card, to_column="qa", actor="security-agent")
        ev = self.tool("nusm_add_evidence", demand_id=did, kind="test_result", data="label: passed",
                       card_id=card, author="qa-agent")[0]["evidence_id"]
        self.tool("nusm_set_criterion", criterion_id=crit, status="verified", evidence_id=ev, actor="qa-agent")
        self.tool("nusm_move_card", card_id=card, to_column="validation", actor="qa-agent")
        self.tool("nusm_add_evidence", demand_id=did, kind="product_validation", data="ok", card_id=card, author="product-agent")
        self.tool("nusm_move_card", card_id=card, to_column="done", actor="product-agent")
        out, raw = self.tool("nusm_advance_phase", demand_id=did, actor="manager-agent")
        self.assertEqual(out, {"phase": "ready_for_merge"}, raw)
        md = self.tool("nusm_report", demand_id=did)[0]["markdown"]
        self.assertIn("Cycle report — Fix button label", md)


if __name__ == "__main__":
    unittest.main()
