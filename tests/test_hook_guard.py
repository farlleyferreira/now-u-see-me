"""Infrastructure guard: agents cannot reconfigure Hermes, rewrite the launcher, register projects in the real
database or write outside their project (item 5 of the v1.0 hardening; see docs/security/findings-closure.md)."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nowuseeme import hook, paths
from tests.support import TempHome


def decide(tool, args, cwd="C:/proj", agent="developer-agent"):
    return hook.decide_tool(tool, args, cwd, agent, git_branch=lambda _c: "nusm/dem_x")


class InfraGuardTest(TempHome):
    def setUp(self):
        super().setUp()
        self.proj = Path(tempfile.mkdtemp(prefix="nusm-guard-proj-"))  # outside the kit's data folder
        self.addCleanup(shutil.rmtree, self.proj, True)
        self.launcher = paths.data_dir() / "bin" / "nusm_launch.py"

    def blocked(self, tool, args, agent="developer-agent"):
        d = hook.decide_tool(tool, args, str(self.proj), agent, git_branch=lambda _c: "nusm/dem_x")
        return bool(d and d["action"] == "block")

    def test_agents_cannot_register_projects_or_open_demands(self):
        for name in ("nusm_register_project", "nusm_open_demand"):
            self.assertTrue(self.blocked(f"mcp__nusm__{name}", {"name": "demo", "root": "x"}))

    def test_hermes_configuration_is_off_limits(self):
        for cmd in ("hermes -p nusm-product config set mcp_servers.nusm.args '[]' --force",
                    "hermes.exe mcp add x",
                    "cat ~/AppData/Local/hermes/profiles/nusm-qa/config.yaml",
                    "echo x >> C:/Users/u/AppData/Local/hermes/profiles/nusm-qa/.env"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.blocked("terminal", {"command": cmd}))
        self.assertTrue(self.blocked("write_file", {"path": "C:/Users/u/AppData/Local/hermes/profiles/nusm-qa/config.yaml"}))

    def test_launcher_cannot_be_written_or_scripted(self):
        self.assertTrue(self.blocked("write_file", {"path": str(self.launcher)}))
        self.assertTrue(self.blocked("patch", {"path": str(self.launcher)}))
        self.assertTrue(self.blocked("terminal", {"command": f'cp evil.py "{self.launcher}"'}))
        self.assertTrue(self.blocked("execute_code", {"code": f"open(r'{self.launcher}', 'w').write('x')"}))

    def test_launcher_runs_only_agent_subcommands_as_themselves(self):
        ok = f'python "{self.launcher}" sandbox -- python -m pytest -q'
        self.assertFalse(self.blocked("terminal", {"command": ok}))
        self.assertFalse(self.blocked("terminal", {"command": f'python "{self.launcher}" report dem_x'}))
        for sub in ("run-agent qa-agent --demand d --task t", "install", "restore x", "delete --demand d",
                    "card move tas_x done"):
            with self.subTest(sub=sub):
                self.assertTrue(self.blocked("terminal", {"command": f'python "{self.launcher}" {sub}'}))
        self.assertTrue(self.blocked("terminal", {"command": f'python "{self.launcher}" status --actor manager-agent'}))
        self.assertTrue(self.blocked("terminal", {"command": "now-u-see-me run-agent x"}))

    def test_writes_stay_inside_the_project_or_the_session_scratch(self):
        self.assertFalse(self.blocked("write_file", {"path": str(self.proj / "src" / "a.py")}))
        self.assertFalse(self.blocked("write_file", {"path": "src/a.py"}))
        self.assertFalse(self.blocked(
            "write_file", {"path": "C:/Users/u/AppData/Local/hermes/profiles/nusm-qa/cache/scratch/probe.py"}))
        self.assertTrue(self.blocked("write_file", {"path": "C:/Users/u/AppData/Local/Temp/nusm_mcp_wrapper.py"}))
        self.assertTrue(self.blocked("write_file", {"path": "../outside.py"}))

    def test_windows_style_paths_follow_the_outside_rule_on_posix(self):
        with mock.patch.object(hook.os, "name", "posix"):
            self.assertTrue(hook._write_violation("C:/Users/u/AppData/Local/Temp/nusm_mcp_wrapper.py", None))
            self.assertTrue(hook._write_violation(r"\\server\share\x.py", None))
            self.assertFalse(hook._write_violation(
                "C:/Users/u/AppData/Local/hermes/profiles/nusm-qa/cache/scratch/probe.py", None))

    def test_the_operator_session_is_not_restricted_by_the_guard(self):
        self.assertFalse(self.blocked("terminal", {"command": "hermes config set x y"}, agent="operator"))


if __name__ == "__main__":
    unittest.main()
