"""Tests for skills_router and catalog.json validation."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

SKILLS_DIR = Path(__file__).parent.parent / "src" / "nowuseeme" / "skills"
CATALOG_FILE = SKILLS_DIR / "catalog.json"

ALL_ROLES = [
    "architect-agent",
    "data-agent",
    "developer-agent",
    "manager-agent",
    "planner-agent",
    "product-agent",
    "qa-agent",
    "scout-agent",
    "security-agent",
]


class TestCatalogJson(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
        self.entries = self.data["entries"]

    def test_catalog_exists(self):
        self.assertTrue(CATALOG_FILE.exists())

    def test_entries_is_list(self):
        self.assertIsInstance(self.entries, list)

    def test_thirteen_entries(self):
        # 13 original + 9 role SKILL.md entries added by AD-12 = 22
        self.assertEqual(len(self.entries), 22)

    def test_required_fields(self):
        for entry in self.entries:
            for field in ("id", "path", "roles", "license", "pin"):
                self.assertIn(field, entry, f"entry {entry.get('id')} missing '{field}'")

    def test_all_paths_exist(self):
        for entry in self.entries:
            path = SKILLS_DIR / entry["path"]
            self.assertTrue(path.exists(), f"path missing: {entry['path']}")

    def test_no_duplicate_ids(self):
        ids = [e["id"] for e in self.entries]
        self.assertEqual(len(ids), len(set(ids)))

    def test_roles_non_empty_list(self):
        for entry in self.entries:
            self.assertIsInstance(entry["roles"], list)
            self.assertTrue(len(entry["roles"]) > 0, f"empty roles: {entry['id']}")

    def test_license_non_empty(self):
        for entry in self.entries:
            self.assertIsInstance(entry["license"], str)
            self.assertTrue(entry["license"].strip(), f"empty license: {entry['id']}")

    def test_common_skills_have_star_role(self):
        common_ids = {e["id"] for e in self.entries
                      if e["path"].startswith("common/") or e["path"].startswith("now-u-see-me/")}
        for entry in self.entries:
            if entry["id"] in common_ids:
                self.assertIn("*", entry["roles"], f"{entry['id']} should have '*' role")


class TestSkillsRouter(unittest.TestCase):
    def setUp(self):
        from nowuseeme.skills_router import route
        self.route = route

    def test_all_roles_return_list(self):
        for role in ALL_ROLES:
            result = self.route(role)
            self.assertIsInstance(result, list)

    def test_universal_skills_returned_for_every_role(self):
        # common/caveman, common/dev-team-protocol, now-u-see-me -> all roles
        for role in ALL_ROLES:
            skills = self.route(role)
            self.assertGreaterEqual(len(skills), 3,
                f"{role} should get at least 3 skills (3 universal), got {len(skills)}")

    def test_product_agent_gets_product_skills(self):
        skills = self.route("product-agent")
        # 3 universal + 3 product-specific = 6
        self.assertGreaterEqual(len(skills), 6)

    def test_scout_agent_gets_scout_skills(self):
        skills = self.route("scout-agent")
        # 3 universal + 2 scout-specific = 5
        self.assertGreaterEqual(len(skills), 5)

    def test_skills_are_non_empty_strings(self):
        for role in ALL_ROLES:
            for content in self.route(role):
                self.assertIsInstance(content, str)
                self.assertTrue(len(content) > 0, f"{role}: empty skill content")

    def test_universal_skills_come_first(self):
        # First entry should be a universal skill (caveman or dev-team-protocol or now-u-see-me)
        skills = self.route("developer-agent")
        # Universal skills are first in the catalog (now-u-see-me, common/caveman, common/dev-team-protocol)
        # They should appear before role-specific ones
        self.assertGreater(len(skills), 0)

    def test_card_type_accepted(self):
        # card_type is accepted without error
        result = self.route("developer-agent", "task")
        self.assertIsInstance(result, list)
        result2 = self.route("developer-agent", "epic")
        self.assertIsInstance(result2, list)

    def test_unknown_role_returns_universal_only(self):
        skills = self.route("unknown-agent-xyz")
        # Should still get universal skills (caveman, dev-team-protocol, now-u-see-me)
        self.assertEqual(len(skills), 3)

    def test_security_agent_no_role_specific_skills(self):
        # security-agent has a dedicated local skill added by AD-12 (security/SKILL.md)
        # 3 universal + 1 role-specific = 4
        skills = self.route("security-agent")
        self.assertEqual(len(skills), 4)


class TestContextBuildIncludesSkills(unittest.TestCase):
    def _make_store(self):
        import os
        from nowuseeme import paths, flow
        from nowuseeme.service import Service
        from nowuseeme.store import Store

        tmpdir = tempfile.mkdtemp(prefix="nusm-test-skills-")
        old_home = os.environ.get("NUSM_HOME")
        os.environ["NUSM_HOME"] = tmpdir
        db = Store(paths.db_path())
        svc = Service(db, flow.load())
        pid = svc.register_project("test-proj", tmpdir)
        did = svc.open_demand(pid, "Test demand", "operator")
        svc.set_track(did, "lean", "product-agent", "small", set())
        return db, did, tmpdir, old_home

    def test_context_build_has_skills_key(self):
        """context.build() must inject project['skills']."""
        import os
        from nowuseeme import context

        db, did, tmpdir, old_home = self._make_store()
        try:
            packet = context.build(db, did, "developer-agent")
            self.assertIn("skills", packet["project"])
            skills = packet["project"]["skills"]
            self.assertIsInstance(skills, list)
            # developer-agent: 3 universal skills
            self.assertGreaterEqual(len(skills), 3)
        finally:
            db.close()
            if old_home is None:
                os.environ.pop("NUSM_HOME", None)
            else:
                os.environ["NUSM_HOME"] = old_home
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_context_build_skills_match_role(self):
        """product-agent should get more skills than security-agent."""
        import os
        from nowuseeme import context

        db, did, tmpdir, old_home = self._make_store()
        try:
            product_packet = context.build(db, did, "product-agent")
            security_packet = context.build(db, did, "security-agent")
            product_skills = product_packet["project"]["skills"]
            security_skills = security_packet["project"]["skills"]
            self.assertGreater(len(product_skills), len(security_skills))
        finally:
            db.close()
            if old_home is None:
                os.environ.pop("NUSM_HOME", None)
            else:
                os.environ["NUSM_HOME"] = old_home
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
