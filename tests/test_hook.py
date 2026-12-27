import os
import unittest

from nowuseeme import flow, hook, paths
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


def br(name):
    return lambda cwd: name


class DecideTerminalTest(unittest.TestCase):
    def test_push_blocked_any_form(self):
        for cmd in ("git push", "git -C /x push origin main", "cd a && git push --force", "git.exe push"):
            self.assertEqual(hook.decide_terminal(cmd, "/repo", br("nusm/d1"))["action"], "block", cmd)

    def test_commit_on_main_blocked(self):
        self.assertEqual(hook.decide_terminal("git commit -m x", "/repo", br("main"))["action"], "block")
        self.assertEqual(hook.decide_terminal("git merge feature", "/repo", br("master"))["action"], "block")

    def test_commit_on_demand_branch_allowed(self):
        self.assertIsNone(hook.decide_terminal("git commit -m 'feat: x'", "/repo", br("nusm/dem_1")))

    def test_history_rewrite_needs_approval(self):
        self.assertEqual(hook.decide_terminal("git reset --hard HEAD~1", "/repo", br("nusm/d"))["action"], "approve")
        self.assertEqual(hook.decide_terminal("git rebase main", "/repo", br("nusm/d"))["action"], "approve")
        self.assertEqual(hook.decide_terminal("git reset --hard", "/repo", br("main"))["action"], "block")

    def test_rm_rf_outside_needs_approval(self):
        self.assertEqual(hook.decide_terminal("rm -rf ../other", "/repo/wt", br("x"))["action"], "approve")
        self.assertIsNone(hook.decide_terminal("rm -rf build", "/repo/wt", br("x")))

    def test_harmless(self):
        self.assertIsNone(hook.decide_terminal("git status && pytest -q", "/repo", br("main")))
        self.assertIsNone(hook.decide_terminal("echo pushing", "/repo", br("main")))


class HandleTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_every_event_checkpointed(self):
        hook.handle({"hook_event_name": "post_tool_call", "tool_name": "write_file", "session_id": "s", "profile": "nusm-developer",
                     "tool_input": {"path": "a.py", "content": "x" * 5000}, "extra": {"duration_ms": 7}}, self.svc)
        row = self.store.conn.execute("SELECT event, tool, detail FROM checkpoints").fetchone()
        self.assertEqual((row[0], row[1]), ("post_tool_call", "write_file"))
        self.assertLess(len(row[2]), 1000)

    def test_operator_message_captured(self):
        pid = self.svc.register_project("p", "/r")
        did = self.svc.open_demand(pid, "t", "operator")
        hook.handle({"hook_event_name": "pre_tool_call", "session_id": "s", "profile": "default",
                     "tool_name": "mcp__nusm__nusm_read_thread", "tool_input": {"demand_id": did}}, self.svc)
        hook.handle({"hook_event_name": "pre_llm_call", "session_id": "s", "profile": "default",
                     "extra": {"user_message": "I approve the PRD"}}, self.svc)
        row = self.store.conn.execute("SELECT author, kind, text FROM messages").fetchone()
        self.assertEqual(tuple(row), ("operator", "operator", "I approve the PRD"))

    def test_agent_sessions_do_not_count_as_operator(self):
        packet = "demand_id: dem_1\ncard_id: -\nproject_root: /r\nyour_name: developer-agent\n\n## Your task now\nx"
        hook.handle({"hook_event_name": "pre_llm_call", "session_id": "agent-s",
                     "extra": {"user_message": packet}}, self.svc)
        hook.handle({"hook_event_name": "pre_llm_call", "session_id": "agent-s",
                     "extra": {"user_message": "tool results follow"}}, self.svc)
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM messages").fetchone()[0], 0)
        self.assertEqual(tuple(self.store.conn.execute("SELECT agent, demand_id FROM sessions").fetchone()),
                         ("developer-agent", "dem_1"))

    def test_usage_recorded(self):
        packet = "demand_id: dem_1\ncard_id: crd_1\nproject_root: /r\nyour_name: qa-agent\n\n"
        hook.handle({"hook_event_name": "pre_llm_call", "session_id": "s", "extra": {"user_message": packet}}, self.svc)
        hook.handle({"hook_event_name": "post_api_request", "session_id": "s",
                     "extra": {"provider": "anthropic", "model": "claude-haiku-4-5", "api_duration": 1.5,
                               "usage": {"input_tokens": 5, "output_tokens": 9, "cache_read_tokens": 100,
                                         "cache_write_tokens": 3}}}, self.svc)
        row = self.store.conn.execute("SELECT agent, demand_id, input_tokens, output_tokens, cache_read, duration_ms "
                                      "FROM runs").fetchone()
        self.assertEqual(tuple(row), ("qa-agent", "dem_1", 5, 9, 100, 1500))

    def test_usage_as_string_recorded(self):
        hook.handle({"hook_event_name": "post_api_request", "session_id": "x", "profile": "nusm-qa",
                     "extra": {"usage": "{'input_tokens': 7, 'output_tokens': 1}"}}, self.svc)
        self.assertEqual(self.store.conn.execute("SELECT input_tokens FROM runs").fetchone()[0], 7)

    def test_api_error_is_operational_failure(self):
        hook.handle({"hook_event_name": "api_request_error", "profile": "nusm-qa", "extra": {"provider": "anthropic"}}, self.svc)
        self.assertEqual(self.store.conn.execute("SELECT status FROM runs").fetchone()[0], "operational_failure")

    def test_pre_tool_call_returns_block(self):
        res = hook.handle({"hook_event_name": "pre_tool_call", "tool_name": "terminal", "cwd": "/r", "profile": "nusm-developer",
                           "tool_input": {"command": "git push"}}, self.svc, git_branch=br("x"))
        self.assertEqual(res["action"], "block")

    def test_unrelated_host_chat_records_nothing(self):
        for ev in ({"hook_event_name": "pre_llm_call", "session_id": "h", "profile": "default",
                    "extra": {"user_message": "hello, unrelated work"}},
                   {"hook_event_name": "pre_tool_call", "session_id": "h", "profile": "default",
                    "tool_name": "terminal", "tool_input": {"command": "git push"}}):
            self.assertIsNone(hook.handle(ev, self.svc))
        for t in ("messages", "checkpoints", "sessions"):
            self.assertEqual(self.store.conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0], 0, t)

    def test_profile_beats_prompt_header(self):
        packet = "demand_id: dem_1\ncard_id: -\nproject_root: /r\nyour_name: qa-agent\n\n"
        hook.handle({"hook_event_name": "pre_llm_call", "session_id": "d", "profile": "nusm-developer",
                     "extra": {"user_message": packet}}, self.svc)
        self.assertEqual(self.store.conn.execute("SELECT agent FROM sessions").fetchone()[0], "developer-agent")
        res = hook.handle({"hook_event_name": "pre_tool_call", "session_id": "d", "profile": "nusm-developer",
                           "tool_name": "mcp__nusm__nusm_add_evidence", "tool_input": {"author": "qa-agent"}}, self.svc)
        self.assertEqual(res["action"], "block")


if __name__ == "__main__":
    unittest.main()
