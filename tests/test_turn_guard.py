"""The flow decides who may work when; positive-sounding chat is not an approval."""
import json
import subprocess

from nowuseeme import context, flow, hook, paths
from nowuseeme.adapters import hermes
from nowuseeme.service import Refused, Service
from nowuseeme.store import Store
from tests.support import TempHome


def br(name):
    return lambda cwd: name


class TurnGuardTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        self.did = self.svc.open_demand(self.svc.register_project("p", str(self.home)), "t", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def to_execution(self):
        self.svc.set_track(self.did, "lean", "product-agent", "x", set())
        self.svc.save_document(self.did, "summary", "# s", "product-agent")
        self.svc.advance_phase(self.did, "product-agent")
        self.svc.save_document(self.did, "summary", "# s", "product-agent")
        mid = self.svc.record_operator_message("aprovo", "s", self.did)
        self.svc.decide(self.did, "summary", "approved", "operator", mid)
        self.svc.advance_phase(self.did, "product-agent")
        return self.svc.create_card(self.did, "task", "do it", assignee="developer-agent", complexity="low",
                                    impact="low", risk="low", justification="changes test files")

    def test_developer_refused_before_execution(self):
        for agent in ("developer-agent", "qa-agent"):
            with self.assertRaises(Refused) as cm:
                self.svc.check_turn(self.did, agent)
            self.assertEqual(cm.exception.code, "wrong_phase")

    def test_run_agent_refuses_before_starting_a_session(self):
        calls = []
        with self.assertRaises(Refused):
            hermes.run_agent(self.svc, self.did, "developer-agent", "implement",
                             runner=lambda *a, **k: calls.append(a) or subprocess.CompletedProcess(a, 0, "", ""))
        self.assertEqual(calls, [])

    def test_developer_needs_a_card_in_its_column(self):
        card = self.to_execution()
        with self.assertRaises(Refused):
            self.svc.check_turn(self.did, "developer-agent")
        self.svc.check_turn(self.did, "developer-agent", card)
        with self.assertRaises(Refused) as cm:
            self.svc.check_turn(self.did, "qa-agent", card)
        self.assertEqual(cm.exception.code, "wrong_column")

    def test_security_read_only_look_allowed_in_interview(self):
        self.svc.check_turn(self.did, "security-agent")

    def test_consultation_always_allowed(self):
        self.svc.check_turn(self.did, "developer-agent", consult=True)

    def test_planner_only_in_planning(self):
        with self.assertRaises(Refused):
            self.svc.check_turn(self.did, "planner-agent")

    def test_packet_shows_gate_truth(self):
        self.svc.set_track(self.did, "lean", "product-agent", "x", set())
        self.svc.save_document(self.did, "summary", "# s", "product-agent")
        self.svc.advance_phase(self.did, "product-agent")
        self.svc.save_document(self.did, "summary", "# s", "product-agent")
        self.svc.record_operator_message("Yes, that's all. Nothing else changes.", "s", self.did)
        p = context.build(self.store, self.did, "product-agent")
        self.assertIn("NOT approved", p["project"]["gates"]["summary"])
        self.assertIn("summary_review", p["project"]["demand"]["phase"])
        self.assertTrue(p["project"]["next_step"])

    def test_commit_blocked_before_execution(self):
        packet = f"demand_id: {self.did}\ncard_id: -\nproject_root: /r\nyour_name: developer-agent\n\n"
        hook.handle({"hook_event_name": "pre_llm_call", "session_id": "d", "profile": "nusm-developer",
                     "extra": {"user_message": packet}}, self.svc)
        res = hook.handle({"hook_event_name": "pre_tool_call", "session_id": "d", "profile": "nusm-developer",
                           "tool_name": "terminal", "cwd": "/r", "tool_input": {"command": "git commit -am x"}},
                          self.svc, git_branch=br("nusm/" + self.did))
        self.assertEqual(res["action"], "block")
        self.to_execution()
        res = hook.handle({"hook_event_name": "pre_tool_call", "session_id": "d", "profile": "nusm-developer",
                           "tool_name": "terminal", "cwd": "/r", "tool_input": {"command": "git commit -am x"}},
                          self.svc, git_branch=br("nusm/" + self.did))
        self.assertIsNone(res)


class HostGitRulesTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        self.did = self.svc.open_demand(self.svc.register_project("p", str(self.home)), "t", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def host(self, cmd, session="h"):
        return hook.handle({"hook_event_name": "pre_tool_call", "session_id": session, "profile": "default",
                            "tool_name": "terminal", "cwd": "/r", "tool_input": {"command": cmd}}, self.svc)

    def test_unbound_host_terminal_is_free(self):
        self.assertIsNone(self.host("git checkout main && git merge feature"))

    def test_bound_host_cannot_merge_or_push(self):
        self.svc.bind_host("h", self.did)
        for cmd in ("cd /r && git checkout main && git merge nusm/x --no-ff -m m", "git push", "git commit -am x"):
            self.assertEqual(self.host(cmd)["action"], "block", cmd)
        self.assertIsNone(self.host("git log --oneline"))

    def test_runtime_notices_are_not_operator_messages(self):
        self.svc.bind_host("h", self.did)
        hook.handle({"hook_event_name": "pre_llm_call", "session_id": "h", "profile": "default",
                     "extra": {"user_message": "[IMPORTANT: 2 background process results arrived]"}}, self.svc)
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM messages WHERE author='operator'")
                         .fetchone()[0], 0)

    def test_host_matcher_covers_shell_tools(self):
        import re
        for t in ("terminal", "execute_code", "mcp__nusm__nusm_post"):
            self.assertTrue(re.fullmatch(hermes.HOST_MATCHER, t), t)
        self.assertIsNone(re.fullmatch(hermes.HOST_MATCHER, "read_file"))


class HostFastPathTest(TempHome):
    def test_unbound_host_chat_does_not_create_the_database(self):
        from tests.test_cli_mcp import run_cli
        payload = {"hook_event_name": "pre_llm_call", "session_id": "x", "profile": "default",
                   "extra": {"user_message": "unrelated"}}
        r = run_cli("hook", stdin=json.dumps(payload))
        self.assertEqual((r.returncode, r.stdout.strip()), (0, ""))
        self.assertFalse(paths.db_path().exists())


class ManagerAfterCloseTest(TempHome):
    def test_manager_runs_on_a_closed_demand_others_do_not(self):
        store = Store(paths.db_path())
        svc = Service(store, flow.load())
        did = svc.open_demand(svc.register_project("p", str(self.home)), "t", "operator")
        store.conn.execute("UPDATE demands SET status='ready_for_merge', phase='ready_for_merge' WHERE id=?", (did,))
        store.conn.commit()
        svc.check_turn(did, "manager-agent")
        with self.assertRaises(Refused):
            svc.check_turn(did, "product-agent")
        store.close()


class ProxyModeTest(TempHome):
    def test_operator_decisions_are_marked_by_proxy_in_proxy_mode(self):
        store = Store(paths.db_path())
        svc = Service(store, flow.load(), proxy_mode=True)
        did = svc.open_demand(svc.register_project("p", str(self.home)), "t", "operator")
        svc.set_track(did, "lean", "product-agent", "x", set())
        svc.save_document(did, "summary", "# s", "product-agent")
        svc.advance_phase(did, "product-agent")
        svc.save_document(did, "summary", "# s", "product-agent")
        mid = svc.record_operator_message("aprovo", "s", did)
        svc.decide(did, "summary", "approved", "operator", mid)
        self.assertEqual(store.conn.execute("SELECT by_proxy FROM decisions").fetchone()[0], 1)
        store.close()
