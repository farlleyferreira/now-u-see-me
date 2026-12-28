"""AC-01: 9 soul .md files in repo; CI verify render==file; hermes installs from files."""
import importlib.resources
import pathlib
import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from nowuseeme.profiles import AGENTS, render

SOULS_DIR = (
    pathlib.Path(__file__).resolve().parents[1]
    / "src" / "nowuseeme" / "profiles" / "souls"
)


class TestSoulFiles(unittest.TestCase):
    """Every agent must have a .md soul file and render(agent) must equal its content."""

    def test_nine_soul_files_exist(self):
        files = list(SOULS_DIR.glob("*.md"))
        self.assertEqual(
            len(files), 9,
            f"Expected 9 soul .md files, found {len(files)}: {[f.name for f in files]}",
        )

    def test_all_agents_have_a_soul_file(self):
        for agent in AGENTS:
            with self.subTest(agent=agent):
                soul_file = SOULS_DIR / f"{agent}.md"
                self.assertTrue(
                    soul_file.exists(),
                    f"Missing soul file: {soul_file}",
                )

    def test_render_equals_file_content(self):
        for agent in AGENTS:
            with self.subTest(agent=agent):
                soul_file = SOULS_DIR / f"{agent}.md"
                expected = soul_file.read_text(encoding="utf-8")
                self.assertEqual(
                    render(agent),
                    expected,
                    f"render('{agent}') does not match {soul_file.name}",
                )

    def test_render_via_importlib_resources_equals_file_content(self):
        """importlib.resources path must also return the same content (package install path)."""
        for agent in AGENTS:
            with self.subTest(agent=agent):
                soul_ref = importlib.resources.files("nowuseeme").joinpath(
                    f"profiles/souls/{agent}.md"
                )
                via_resources = soul_ref.read_text(encoding="utf-8")
                via_path = (SOULS_DIR / f"{agent}.md").read_text(encoding="utf-8")
                self.assertEqual(
                    via_resources,
                    via_path,
                    f"importlib.resources content differs from filesystem for {agent}",
                )

    def test_soul_files_contain_agent_heading(self):
        for agent in AGENTS:
            with self.subTest(agent=agent):
                content = (SOULS_DIR / f"{agent}.md").read_text(encoding="utf-8")
                self.assertIn(
                    f"# You are `{agent}`",
                    content,
                    f"{agent}.md must start with '# You are `{agent}`'",
                )

    def test_soul_files_non_empty(self):
        for agent in AGENTS:
            with self.subTest(agent=agent):
                content = (SOULS_DIR / f"{agent}.md").read_text(encoding="utf-8")
                self.assertGreater(len(content), 500, f"{agent}.md seems too short")


if __name__ == "__main__":
    unittest.main()
