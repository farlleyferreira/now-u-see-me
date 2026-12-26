import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from nowuseeme import flow, hook, paths, profiles
from nowuseeme.adapters import hermes
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


class FakeRunner:
    def __init__(self, results=None, config_path=None):
        self.calls = []
        self.results = list(results or [])
        self.config_path = config_path

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if cmd[:4] == ["hermes", "-p", "nowuseeme", "config"] and cmd[4] == "path":
            return subprocess.CompletedProcess(cmd, 0, str(self.config_path) + "\n", "")
        if cmd[:3] == ["hermes", "profile", "list"]:
            return subprocess.CompletedProcess(cmd, 0, "default\n", "")
        if "chat" in cmd:
            rc, out, err = self.results.pop(0)
            return subprocess.CompletedProcess(cmd, rc, out, err)
        return subprocess.CompletedProcess(cmd, 0, "", "")


class ProfilesTest(unittest.TestCase):
    def test_nine_agents_with_protocol(self):
        self.assertEqual(list(profiles.AGENTS), flow.load().agents)
        for a in profiles.AGENTS:
            text = profiles.render(a)
            self.assertIn(f"You are `{a}`", text)
            self.assertIn("Honesty (non-negotiable)", text)
            self.assertTrue(profiles.skill_markdown(a).startswith(f"---\nname: nusm-{a}\n"))


class HermesAdapterTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        pid = self.svc.register_project("demo", str(self.home))
        self.did = self.svc.open_demand(pid, "t", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_install_creates_profile_mcp_hooks_and_skills(self):
        cfg = self.home / "hprof" / "config.yaml"
        r = FakeRunner(config_path=cfg)
        steps = hermes.install(runner=r)
        cmds = [c for c, _ in r.calls]
        self.assertIn("profile created", steps)
        self.assertTrue(any(c[:4] == ["hermes", "profile", "create", "nowuseeme"] for c in cmds))
        self.assertTrue(any("mcp" in c and "add" in c for c in cmds))
        hooks = next(json.loads(c[-1]) for c in cmds if c[3:6] == ["config", "set", "hooks"])
        self.assertEqual(set(hooks), set(hermes.HOOK_EVENTS))
        self.assertTrue(hooks["pre_tool_call"][0]["fail_closed"])
        sd = cfg.parent / "skills" / "nowuseeme"
        self.assertTrue((sd / "now-u-see-me" / "SKILL.md").exists())
        self.assertEqual(len(list(sd.glob("nusm-*/SKILL.md"))), 9)
        self.assertTrue(hermes.launcher_path().exists())
        self.assertFalse(any("default" in c and "config" in c for c in cmds))  # never touches other profiles

    def test_run_agent_fresh_session_lean_flags(self):
        r = FakeRunner(results=[(0, "done", "")])
        res = hermes.run_agent(self.svc, self.did, "developer-agent", "implement", runner=r)
        self.assertTrue(res["ok"])
        cmd, kw = r.calls[0]
        self.assertIn("--ignore-rules", cmd)
        self.assertEqual(cmd[cmd.index("--provider") + 1], "anthropic")
        self.assertEqual(kw["env"]["NUSM_AGENT"], "developer-agent")
        self.assertEqual(kw["env"]["NUSM_DEMAND"], self.did)

    def test_provider_fallback_order_on_quota(self):
        r = FakeRunner(results=[(1, "", "Error: usage limit reached"), (1, "", "429 rate limit"), (0, "ok", "")])
        res = hermes.run_agent(self.svc, self.did, "qa-agent", "test", runner=r)
        self.assertEqual([a["provider"] for a in res["attempts"]], ["anthropic", "openai-codex", "nous"])
        self.assertEqual(res["provider"], "nous")
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM runs WHERE status='operational_failure'")
                         .fetchone()[0], 2)
        self.assertFalse(any("ollama" in " ".join(c) for c, _ in r.calls))

    def test_non_quota_failure_does_not_switch_provider(self):
        r = FakeRunner(results=[(1, "", "SyntaxError in tool")])
        res = hermes.run_agent(self.svc, self.did, "qa-agent", "test", runner=r)
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["attempts"]), 1)

    def test_prompt_contains_profile_and_task(self):
        p = hermes.build_prompt(self.svc, self.did, "scout-agent", "Map the code", None)
        self.assertIn("## Your task now\nMap the code", p)
        self.assertIn("You are `scout-agent`", p)


class OperatorDedupTest(TempHome):
    def test_same_turn_recorded_once(self):
        store = Store(paths.db_path())
        svc = Service(store, flow.load())
        for _ in range(3):
            hook.handle({"hook_event_name": "pre_llm_call", "session_id": "s", "extra": {"user_message": "yes"}}, svc)
        self.assertEqual(store.conn.execute("SELECT count(*) FROM messages").fetchone()[0], 1)
        store.close()


if __name__ == "__main__":
    unittest.main()
