import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from nowuseeme import cli, flow, hook, paths, profiles
from nowuseeme.adapters import hermes
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


class FakeRunner:
    def __init__(self, results=None, config_path=None):
        self.calls = []
        self.results = list(results or [])
        self.config_path = config_path
        self.default_hooks = "{}\n"
        self.profiles = " ◆default   claude   running\n  nowuseeme  claude  running\n"

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if cmd[:4] == ["hermes", "-p", "default", "config"] and cmd[4] == "path":
            return subprocess.CompletedProcess(cmd, 0, str(self.config_path) + "\n", "")
        if cmd[:4] == ["hermes", "-p", "default", "config"] and cmd[4:6] == ["get", "hooks"]:
            return subprocess.CompletedProcess(cmd, 0, self.default_hooks, "")
        if cmd[:3] == ["hermes", "profile", "list"]:
            return subprocess.CompletedProcess(cmd, 0, self.profiles, "")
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

    def test_install_agent_profiles_and_default_host(self):
        cfg = self.home / "hroot" / "config.yaml"
        (cfg.parent / "profiles" / "nusm-qa" / "skills" / "some-skill").mkdir(parents=True)
        r = FakeRunner(config_path=cfg)
        hermes.install(runner=r)
        cmds = [c for c, _ in r.calls]
        # the old single profile goes away
        self.assertIn(["hermes", "profile", "delete", "nowuseeme", "-y"], cmds)
        # one profile per agent, with its SOUL, MCP server and full hooks
        created = [c[3] for c in cmds if c[:3] == ["hermes", "profile", "create"]]
        self.assertEqual(sorted(created), sorted(profiles.profile_name(a) for a in profiles.AGENTS))
        for a in profiles.AGENTS:
            p = profiles.profile_name(a)
            self.assertIn(f"You are `{a}`", (cfg.parent / "profiles" / p / "SOUL.md").read_text(encoding="utf-8"))
            self.assertTrue(any(c[:5] == ["hermes", "-p", p, "mcp", "add"] and c[5] == "nusm" for c in cmds))
            hooks = next(json.loads(c[-1]) for c in cmds
                         if c[:7] == ["hermes", "-p", p, "config", "set", "--force", "hooks"])
            self.assertEqual(set(hooks), set(hermes.AGENT_HOOK_EVENTS))
            self.assertTrue(hooks["pre_tool_call"][0]["fail_closed"])
        self.assertEqual(list((cfg.parent / "profiles" / "nusm-qa" / "skills").iterdir()), [])  # lean
        # default profile: entry skill, MCP and two narrow hooks, approved in its allowlist
        self.assertTrue(any(c[:5] == ["hermes", "-p", "default", "mcp", "add"] for c in cmds))
        host = next(json.loads(c[-1]) for c in cmds
                    if c[:7] == ["hermes", "-p", "default", "config", "set", "--force", "hooks"])
        self.assertEqual(set(host), {"pre_tool_call", "pre_llm_call"})
        import re
        m = host["pre_tool_call"][0]["matcher"]
        self.assertTrue(re.fullmatch(m, "mcp__nusm__nusm_post"))  # Hermes uses fullmatch
        self.assertTrue(re.fullmatch(m, "terminal"))  # git rules for host sessions bound to a demand
        self.assertIsNone(re.fullmatch(m, "tool_call"))
        agent_allow = json.loads((cfg.parent / "profiles" / "nusm-qa" / "shell-hooks-allowlist.json")
                                 .read_text(encoding="utf-8"))
        self.assertEqual({a["event"] for a in agent_allow["approvals"]}, set(hermes.AGENT_HOOK_EVENTS))
        allow = json.loads((cfg.parent / "shell-hooks-allowlist.json").read_text(encoding="utf-8"))
        self.assertEqual({a["event"] for a in allow["approvals"]}, {"pre_tool_call", "pre_llm_call"})
        skill = (cfg.parent / "skills" / "now-u-see-me" / "SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("{{NUSM}}", skill)
        self.assertIn(hermes.launcher_path().as_posix(), skill)
        self.assertTrue(hermes.launcher_path().exists())

    def test_install_never_overwrites_foreign_default_hooks(self):
        cfg = self.home / "hroot" / "config.yaml"
        r = FakeRunner(config_path=cfg)
        r.default_hooks = "pre_tool_call:\n  - command: /home/me/my-own-hook.sh\n"
        steps = hermes.install(runner=r)
        self.assertFalse(any(c[:4] == ["hermes", "-p", "default", "config"] and "hooks" in c and "set" in c
                             for c, _ in r.calls))
        self.assertTrue(any(s.startswith("WARNING") for s in steps))

    def test_install_fails_loudly_when_hermes_refuses(self):
        cfg = self.home / "hroot" / "config.yaml"

        class Refusing(FakeRunner):
            def __call__(self, cmd, **kw):
                if "--force" in cmd:
                    self.calls.append((cmd, kw))
                    return subprocess.CompletedProcess(cmd, 1, "", "Cannot set 'hooks'")
                return super().__call__(cmd, **kw)
        with self.assertRaises(RuntimeError):
            hermes.install(runner=Refusing(config_path=cfg))

    def test_uninstall_removes_everything_it_added(self):
        cfg = self.home / "hroot" / "config.yaml"
        r = FakeRunner(config_path=cfg)
        hermes.install(runner=r)
        r.profiles = "default\n" + "".join(f"  {profiles.profile_name(a)}\n" for a in profiles.AGENTS)
        r.default_hooks = hermes.hook_command(hermes.launcher_path()).join(["pre_tool_call:\n  - command: ", "\n"])
        r.calls.clear()
        hermes.uninstall(runner=r)
        cmds = [c for c, _ in r.calls]
        deleted = [c[3] for c in cmds if c[:3] == ["hermes", "profile", "delete"]]
        self.assertEqual(len(deleted), 9)
        self.assertIn(["hermes", "-p", "default", "config", "unset", "hooks"], cmds)
        self.assertFalse((cfg.parent / "skills" / "now-u-see-me").exists())
        allow = json.loads((cfg.parent / "shell-hooks-allowlist.json").read_text(encoding="utf-8"))
        self.assertEqual(allow["approvals"], [])

    def test_run_agent_uses_the_agent_profile(self):
        r = FakeRunner(results=[(0, "done", "")])
        hermes.run_agent(self.svc, self.did, "security-agent", "scan", runner=r)  # interview: read-only risk look
        cmd, kw = r.calls[0]
        self.assertEqual(cmd[:3], ["hermes", "-p", "nusm-security"])
        self.assertEqual(cmd[cmd.index("--source") + 1], "cli")  # visible in the Hermes session pickers
        self.assertEqual(kw["cwd"], str(self.home))

    def test_run_agent_fresh_session_lean_flags(self):
        r = FakeRunner(results=[(0, "done", "")])
        res = hermes.run_agent(self.svc, self.did, "developer-agent", "implement", runner=r, consult=True)
        self.assertTrue(res["ok"])
        cmd, kw = r.calls[0]
        self.assertIn("--ignore-rules", cmd)
        self.assertEqual(cmd[cmd.index("--provider") + 1], "anthropic")
        self.assertEqual(kw["env"]["NUSM_AGENT"], "developer-agent")
        self.assertEqual(kw["env"]["NUSM_DEMAND"], self.did)

    def test_run_agent_hides_console_window_on_windows_by_default(self):
        r = FakeRunner(results=[(0, "done", "")])
        with mock.patch.object(sys, "platform", "win32"):
            hermes.run_agent(self.svc, self.did, "developer-agent", "implement", runner=r, consult=True)
        _, kw = r.calls[0]
        self.assertEqual(kw.get("creationflags"), 0x08000000)

    def test_run_agent_window_flag_keeps_console_visible_on_windows(self):
        r = FakeRunner(results=[(0, "done", "")])
        with mock.patch.object(sys, "platform", "win32"):
            hermes.run_agent(self.svc, self.did, "developer-agent", "implement", runner=r, consult=True,
                             window=True)
        _, kw = r.calls[0]
        self.assertNotIn("creationflags", kw)

    def test_run_agent_does_not_pass_creationflags_off_windows(self):
        r = FakeRunner(results=[(0, "done", "")])
        with mock.patch.object(sys, "platform", "linux"):
            hermes.run_agent(self.svc, self.did, "developer-agent", "implement", runner=r, consult=True)
        _, kw = r.calls[0]
        self.assertNotIn("creationflags", kw)

    def test_run_agent_passes_provider_model_and_source_flags(self):
        r = FakeRunner(results=[(0, "done", "")])
        hermes.run_agent(self.svc, self.did, "developer-agent", "implement", runner=r, consult=True)
        cmd, _ = r.calls[0]
        self.assertEqual(cmd[cmd.index("--provider") + 1], "anthropic")
        self.assertEqual(cmd[cmd.index("-m") + 1], hermes.STRONG["anthropic"])
        self.assertEqual(cmd[cmd.index("--source") + 1], "cli")

    def test_model_for_cheap_roles_use_haiku_on_anthropic(self):
        for agent in ("scout-agent", "planner-agent", "data-agent"):
            with self.subTest(agent=agent):
                self.assertIn(agent, hermes.CHEAP_ROLES)
                self.assertEqual(hermes.model_for(agent, "anthropic"), "claude-haiku-4-5")

    def test_model_for_other_roles_use_sonnet_on_anthropic(self):
        strong_roles = set(profiles.AGENTS) - hermes.CHEAP_ROLES
        self.assertEqual(len(strong_roles), 6)
        for agent in sorted(strong_roles):
            with self.subTest(agent=agent):
                self.assertEqual(hermes.model_for(agent, "anthropic"), "claude-sonnet-4-6")

    def test_model_for_every_provider_has_a_model(self):
        """The Codex/Nous attempts must not inherit the profile's Anthropic model."""
        for agent in profiles.AGENTS:
            for provider in hermes.PROVIDERS:
                with self.subTest(agent=agent, provider=provider):
                    self.assertTrue(hermes.model_for(agent, provider))

    def test_models_can_be_overridden_in_config(self):
        cfg = paths.data_dir() / "config.json"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text('{"models": {"strong": {"nous": "custom/x"}}}', encoding="utf-8")
        self.assertEqual(hermes.model_for("developer-agent", "nous"), "custom/x")
        self.assertEqual(hermes.model_for("scout-agent", "nous"), hermes.CHEAP["nous"])

    def test_quota_detection_covers_rate_limited_wording(self):
        for text in ("credentials are rate-limited", "usage_limit_reached (429)", "retry after 10208s"):
            with self.subTest(text=text):
                self.assertTrue(hermes._QUOTA.search(text))

    def test_run_agent_scout_and_planner_use_cheap_model(self):
        for agent in ("scout-agent", "planner-agent"):
            with self.subTest(agent=agent):
                r = FakeRunner(results=[(0, "done", "")])
                hermes.run_agent(self.svc, self.did, agent, "look", runner=r, consult=True)
                cmd, _ = r.calls[0]
                self.assertEqual(cmd[cmd.index("-m") + 1], "claude-haiku-4-5")

    def test_run_agent_developer_uses_strong_model(self):
        r = FakeRunner(results=[(0, "done", "")])
        hermes.run_agent(self.svc, self.did, "developer-agent", "implement", runner=r, consult=True)
        cmd, _ = r.calls[0]
        self.assertEqual(cmd[cmd.index("-m") + 1], "claude-sonnet-4-6")

    def test_run_agent_fallback_provider_uses_its_own_model(self):
        r = FakeRunner(results=[(1, "", "usage limit reached"), (0, "ok", "")])
        res = hermes.run_agent(self.svc, self.did, "scout-agent", "look", runner=r, consult=True)
        self.assertTrue(res["ok"])
        self.assertEqual(res["provider"], "openai-codex")
        first, _ = r.calls[0]
        second, _ = r.calls[1]
        self.assertEqual(first[first.index("-m") + 1], "claude-haiku-4-5")
        self.assertEqual(second[second.index("--provider") + 1], "openai-codex")
        self.assertEqual(second[second.index("-m") + 1], hermes.CHEAP["openai-codex"])

    def test_cli_run_agent_defaults_to_window_false_when_flag_omitted(self):
        fake = mock.Mock(return_value={"ok": True, "provider": "anthropic", "output": ""})
        with mock.patch("nowuseeme.app.open_service", return_value=self.svc), \
                mock.patch.object(hermes, "run_agent", fake):
            self.assertEqual(cli.main(["run-agent", "security-agent", "--demand", self.did,
                                       "--task", "scan"]), 0)
        self.assertIs(fake.call_args.kwargs["window"], False)

    def test_cli_run_agent_window_flag_passes_through(self):
        fake = mock.Mock(return_value={"ok": True, "provider": "anthropic", "output": ""})
        with mock.patch("nowuseeme.app.open_service", return_value=self.svc), \
                mock.patch.object(hermes, "run_agent", fake):
            self.assertEqual(cli.main(["run-agent", "security-agent", "--demand", self.did,
                                       "--task", "scan", "--window"]), 0)
        self.assertTrue(fake.call_args.kwargs["window"])
        self.assertFalse(cli._parser().parse_args(
            ["run-agent", "security-agent", "--demand", self.did, "--task", "scan"]).window)

    def test_provider_fallback_order_on_quota(self):
        r = FakeRunner(results=[(1, "", "Error: usage limit reached"), (1, "", "429 rate limit"), (0, "ok", "")])
        res = hermes.run_agent(self.svc, self.did, "qa-agent", "test", runner=r, consult=True)
        self.assertEqual([a["provider"] for a in res["attempts"]], ["anthropic", "openai-codex", "nous"])
        self.assertEqual(res["provider"], "nous")
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM runs WHERE status='operational_failure'")
                         .fetchone()[0], 2)
        self.assertFalse(any("ollama" in " ".join(c) for c, _ in r.calls))

    def test_non_quota_failure_does_not_switch_provider(self):
        r = FakeRunner(results=[(1, "", "SyntaxError in tool")])
        res = hermes.run_agent(self.svc, self.did, "qa-agent", "test", runner=r, consult=True)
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
        did = svc.open_demand(svc.register_project("p", "/r"), "t", "operator")
        svc.bind_host("s", did)
        for _ in range(3):
            hook.handle({"hook_event_name": "pre_llm_call", "session_id": "s", "profile": "default",
                         "extra": {"user_message": "yes"}}, svc)
        self.assertEqual(store.conn.execute("SELECT count(*) FROM messages").fetchone()[0], 1)
        store.close()


if __name__ == "__main__":
    unittest.main()
