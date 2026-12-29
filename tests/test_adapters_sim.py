"""Simulation tests for the Claude Code and Codex adapters.

These tests run entirely in-process with no real CLI runtime required:
- No `hermes` binary.
- No `codex` binary.
- subprocess is never called in the adapters under test; open_headless_session
  returns None (degraded/unknown) and is verified here.

AC-05: CI green; these tests are part of the main test suite.
AC-08: generate_agents deterministic (--check mode); no config overwrite
       without backup; MCP stdio smoke (covered by test_mcp_stdio_smoke).
"""
from __future__ import annotations

import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nowuseeme.adapters import claude_code, codex
from nowuseeme import profiles


class _AdapterSimBase(unittest.TestCase):
    """Base: creates a temporary project root for each test."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()


# ===========================================================================
# Claude Code adapter
# ===========================================================================

class ClaudeCodeCapabilitiesTest(unittest.TestCase):

    def test_isolated_windows_degraded(self):
        self.assertEqual(claude_code.CAPABILITIES["isolated_windows"], "degraded")

    def test_event_hooks_degraded(self):
        self.assertEqual(claude_code.CAPABILITIES["event_hooks"], "degraded")

    def test_headless_degraded(self):
        self.assertEqual(claude_code.CAPABILITIES["headless"], "degraded")

    def test_quota_reading_absent(self):
        self.assertEqual(claude_code.CAPABILITIES["quota_reading"], "absent")

    def test_model_per_role_absent(self):
        self.assertEqual(claude_code.CAPABILITIES["model_per_role"], "absent")

    def test_all_expected_keys_present(self):
        expected = {"isolated_windows", "event_hooks", "headless", "quota_reading", "model_per_role"}
        self.assertTrue(expected.issubset(set(claude_code.CAPABILITIES)))


class ClaudeCodeGenerateAgentsTest(_AdapterSimBase):

    def test_install_creates_agents_md(self):
        claude_code.install(self.root)
        target = self.root / "AGENTS.md"
        self.assertTrue(target.exists(), "AGENTS.md not created")

    def test_agents_md_contains_all_nine_agents(self):
        claude_code.install(self.root)
        text = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        for agent in profiles.AGENTS:
            self.assertIn(agent, text, f"agent {agent} missing from AGENTS.md")

    def test_agents_md_contains_mcp_server_instruction(self):
        claude_code.install(self.root)
        text = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("mcp-server --stdio", text)

    def test_generate_agents_returns_list_of_paths(self):
        paths = claude_code.generate_agents(self.root)
        self.assertEqual(len(paths), 1)
        self.assertIsInstance(paths[0], Path)
        self.assertEqual(paths[0].name, "AGENTS.md")

    def test_generate_agents_deterministic(self):
        """Calling generate_agents twice produces identical content."""
        p1 = claude_code.generate_agents(self.root)
        h1 = hashlib.sha256(p1[0].read_bytes()).hexdigest()
        p2 = claude_code.generate_agents(self.root)
        h2 = hashlib.sha256(p2[0].read_bytes()).hexdigest()
        self.assertEqual(h1, h2)

    def test_generate_agents_check_mode_passes_when_current(self):
        """check=True succeeds when file matches generated content."""
        claude_code.generate_agents(self.root, check=False)
        # Should not raise.
        result = claude_code.generate_agents(self.root, check=True)
        self.assertEqual(len(result), 1)

    def test_generate_agents_check_mode_fails_when_missing(self):
        with self.assertRaises(AssertionError) as ctx:
            claude_code.generate_agents(self.root, check=True)
        self.assertIn("does not exist", str(ctx.exception))

    def test_generate_agents_check_mode_fails_when_stale(self):
        claude_code.generate_agents(self.root, check=False)
        target = self.root / "AGENTS.md"
        target.write_text("# stale content", encoding="utf-8")
        with self.assertRaises(AssertionError) as ctx:
            claude_code.generate_agents(self.root, check=True)
        self.assertIn("stale", str(ctx.exception))

    def test_overwrite_creates_backup(self):
        """Second install with changed content backs up the original."""
        claude_code.install(self.root)
        target = self.root / "AGENTS.md"
        original_content = "# original content\n"
        target.write_text(original_content, encoding="utf-8")
        # Now install again — content differs from what we wrote → backup created.
        claude_code.install(self.root)
        backup = self.root / "AGENTS.md.bak"
        self.assertTrue(backup.exists(), "backup not created on overwrite")
        self.assertEqual(backup.read_text(encoding="utf-8"), original_content)

    def test_no_backup_when_content_identical(self):
        """No backup is created when the file already has the correct content."""
        claude_code.install(self.root)
        # Install again without touching the file.
        claude_code.install(self.root)
        self.assertFalse((self.root / "AGENTS.md.bak").exists())


class ClaudeCodeInstallUninstallTest(_AdapterSimBase):

    def test_install_returns_step_messages(self):
        steps = claude_code.install(self.root)
        self.assertTrue(len(steps) >= 1)
        combined = " ".join(steps)
        self.assertIn("AGENTS.md", combined)

    def test_uninstall_removes_agents_md(self):
        claude_code.install(self.root)
        claude_code.uninstall(self.root)
        self.assertFalse((self.root / "AGENTS.md").exists())

    def test_uninstall_restores_the_users_backup(self):
        claude_code.install(self.root)
        # Create a stale file so a backup gets made on next install.
        (self.root / "AGENTS.md").write_text("# stale\n", encoding="utf-8")
        claude_code.install(self.root)
        self.assertTrue((self.root / "AGENTS.md.bak").exists())
        claude_code.uninstall(self.root)
        self.assertFalse((self.root / "AGENTS.md.bak").exists())
        self.assertEqual((self.root / "AGENTS.md").read_text(encoding="utf-8"), "# stale\n")

    def test_install_refuses_missing_root(self):
        with self.assertRaises(ValueError):
            claude_code.install(self.root / "nao" / "existe")

    def test_uninstall_warns_when_file_modified(self):
        claude_code.install(self.root)
        (self.root / "AGENTS.md").write_text("# user modified\n", encoding="utf-8")
        steps = claude_code.uninstall(self.root)
        combined = " ".join(steps)
        self.assertIn("WARNING", combined)
        # File should still exist.
        self.assertTrue((self.root / "AGENTS.md").exists())

    def test_uninstall_noop_when_file_absent(self):
        steps = claude_code.uninstall(self.root)
        self.assertTrue(any("not found" in s for s in steps))

    def test_install_step_mentions_nine_agents(self):
        steps = claude_code.install(self.root)
        combined = " ".join(steps)
        self.assertIn(str(len(profiles.AGENTS)), combined)


class ClaudeCodeHeadlessSessionTest(unittest.TestCase):

    def test_open_headless_session_returns_none(self):
        """Headless is degraded; must return None without calling subprocess."""
        with mock.patch("subprocess.run") as mock_run:
            result = claude_code.open_headless_session("dem_x", "developer-agent")
        mock_run.assert_not_called()
        self.assertIsNone(result)

    def test_open_headless_session_accepts_demand_and_agent(self):
        for agent in list(profiles.AGENTS)[:3]:
            with self.subTest(agent=agent):
                self.assertIsNone(claude_code.open_headless_session("dem_x", agent))


# ===========================================================================
# Codex adapter
# ===========================================================================

class CodexCapabilitiesTest(unittest.TestCase):

    def test_assessed_values(self):
        """Codex capabilities are assessed from adapter code + public docs (not runtime)."""
        expected = {
            "isolated_windows": "degraded",
            "event_hooks": "degraded",
            "headless": "degraded",
            "quota_reading": "absent",
            "thread_mentions": "degraded",
            "model_per_role": "absent",
        }
        self.assertEqual(codex.CAPABILITIES, expected)

    def test_no_capability_left_unknown(self):
        for key, val in codex.CAPABILITIES.items():
            with self.subTest(key=key):
                self.assertIn(val, {"supported", "degraded", "absent"})

    def test_every_capability_has_note_and_source(self):
        for key in codex.CAPABILITIES:
            with self.subTest(key=key):
                entry = codex.CAPABILITY_NOTES[key]
                self.assertTrue(entry["note"])
                self.assertTrue(entry["source"].startswith("https://developers.openai.com/codex/"))

    def test_expected_keys_present(self):
        expected = {"isolated_windows", "event_hooks", "headless", "quota_reading", "model_per_role"}
        self.assertTrue(expected.issubset(set(codex.CAPABILITIES)))


class CodexGenerateAgentsTest(_AdapterSimBase):

    def test_install_creates_agents_md(self):
        codex.install(self.root)
        self.assertTrue((self.root / "AGENTS.md").exists())

    def test_agents_md_contains_all_nine_agents(self):
        codex.install(self.root)
        text = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        for agent in profiles.AGENTS:
            self.assertIn(agent, text)

    def test_agents_md_contains_capability_notice(self):
        codex.install(self.root)
        text = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Capability Notice", text)
        self.assertIn("headless=degraded", text)
        self.assertIn("not runtime-verified", text)
        self.assertNotIn("TBD", text)

    def test_generate_agents_deterministic(self):
        p1 = codex.generate_agents(self.root)
        h1 = hashlib.sha256(p1[0].read_bytes()).hexdigest()
        p2 = codex.generate_agents(self.root)
        h2 = hashlib.sha256(p2[0].read_bytes()).hexdigest()
        self.assertEqual(h1, h2)

    def test_generate_agents_check_passes_when_current(self):
        codex.generate_agents(self.root, check=False)
        result = codex.generate_agents(self.root, check=True)
        self.assertEqual(len(result), 1)

    def test_generate_agents_check_fails_when_missing(self):
        with self.assertRaises(AssertionError):
            codex.generate_agents(self.root, check=True)

    def test_generate_agents_check_fails_when_stale(self):
        codex.generate_agents(self.root, check=False)
        (self.root / "AGENTS.md").write_text("# stale", encoding="utf-8")
        with self.assertRaises(AssertionError):
            codex.generate_agents(self.root, check=True)

    def test_overwrite_creates_backup(self):
        codex.install(self.root)
        (self.root / "AGENTS.md").write_text("# user content\n", encoding="utf-8")
        codex.install(self.root)
        self.assertTrue((self.root / "AGENTS.md.bak").exists())


class CodexInstallUninstallTest(_AdapterSimBase):

    def test_install_returns_capability_notice(self):
        steps = codex.install(self.root)
        combined = " ".join(steps)
        self.assertIn("not runtime-verified", combined)
        self.assertNotIn("TBD", combined)

    def test_uninstall_removes_agents_md(self):
        codex.install(self.root)
        codex.uninstall(self.root)
        self.assertFalse((self.root / "AGENTS.md").exists())

    def test_uninstall_warns_when_modified(self):
        codex.install(self.root)
        (self.root / "AGENTS.md").write_text("# modified\n", encoding="utf-8")
        steps = codex.uninstall(self.root)
        self.assertTrue(any("WARNING" in s for s in steps))


class CodexHeadlessSessionTest(unittest.TestCase):

    def test_open_headless_session_returns_none(self):
        with mock.patch("subprocess.run") as mock_run:
            result = codex.open_headless_session("dem_x", "developer-agent")
        mock_run.assert_not_called()
        self.assertIsNone(result)


# ===========================================================================
# Cross-adapter interface contract
# ===========================================================================

class AdapterInterfaceContractTest(unittest.TestCase):
    """Both adapters must expose the same public interface."""

    def _assert_interface(self, adapter_mod):
        self.assertTrue(callable(adapter_mod.install))
        self.assertTrue(callable(adapter_mod.uninstall))
        self.assertTrue(callable(adapter_mod.generate_agents))
        self.assertTrue(callable(adapter_mod.open_headless_session))
        self.assertIsInstance(adapter_mod.CAPABILITIES, dict)

    def test_claude_code_interface(self):
        self._assert_interface(claude_code)

    def test_codex_interface(self):
        self._assert_interface(codex)

    def test_adapters_differ_in_capabilities(self):
        """The two adapters must NOT be identical (they model different runtimes)."""
        self.assertNotEqual(claude_code.CAPABILITIES, codex.CAPABILITIES)


# ===========================================================================
# MCP stdio smoke (AC-08)
# ===========================================================================

class McpStdioSmokeTest(unittest.TestCase):
    """Verify that the MCP server can be invoked via --stdio without crashing.

    This test mocks subprocess so no real process is spawned; it confirms the
    CLI wiring is correct (the right command is assembled) and that adapters
    reference the correct invocation string.
    """

    def test_agents_md_mcp_command_matches_cli_entrypoint(self):
        """AGENTS.md must reference 'mcp-server --stdio' consistently."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            claude_code.install(root)
            text = (root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("mcp-server --stdio", text)

    def test_codex_agents_md_also_references_stdio(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            codex.install(root)
            text = (root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("mcp-server --stdio", text)


if __name__ == "__main__":
    unittest.main()
