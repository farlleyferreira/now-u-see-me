"""Tests for scripts/semver.py — conventional commits → SemVer."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

# Make scripts/ importable from tests run at the repo root
SCRIPTS_DIR = Path(__file__).parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from semver import (  # noqa: E402
    Version,
    build_changelog,
    classify_bump,
    next_version,
    parse_version,
    validate,
)


class TestVersion(unittest.TestCase):
    def test_bump_major(self):
        self.assertEqual(Version(1, 2, 3).bump_major(), Version(2, 0, 0))

    def test_bump_minor(self):
        self.assertEqual(Version(1, 2, 3).bump_minor(), Version(1, 3, 0))

    def test_bump_patch(self):
        self.assertEqual(Version(1, 2, 3).bump_patch(), Version(1, 2, 4))

    def test_str(self):
        self.assertEqual(str(Version(0, 1, 0)), "0.1.0")


class TestParseVersion(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(parse_version("1.2.3"), Version(1, 2, 3))

    def test_v_prefix(self):
        self.assertEqual(parse_version("v2.0.1"), Version(2, 0, 1))

    def test_invalid(self):
        with self.assertRaises(ValueError):
            parse_version("not-a-version")


class TestValidate(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(validate("1.0.0"))
        self.assertTrue(validate("v2.3.4"))
        self.assertTrue(validate("0.0.1-alpha"))

    def test_invalid(self):
        self.assertFalse(validate(""))
        self.assertFalse(validate("1.2"))
        self.assertFalse(validate("abc"))


class TestClassifyBump(unittest.TestCase):
    def test_breaking_bang(self):
        self.assertEqual(classify_bump(["feat!: drop Python 3.9"]), "major")

    def test_breaking_body(self):
        self.assertEqual(classify_bump(["BREAKING CHANGE: removed API"]), "major")

    def test_feat(self):
        self.assertEqual(classify_bump(["feat: add dark mode"]), "minor")

    def test_fix(self):
        self.assertEqual(classify_bump(["fix: null pointer in doctor"]), "patch")

    def test_perf(self):
        self.assertEqual(classify_bump(["perf: faster route lookup"]), "patch")

    def test_refactor(self):
        self.assertEqual(classify_bump(["refactor: extract helper"]), "patch")

    def test_mixed_minor_wins_over_patch(self):
        msgs = ["fix: typo", "feat: new flag"]
        self.assertEqual(classify_bump(msgs), "minor")

    def test_breaking_wins_over_feat(self):
        msgs = ["feat: some feature", "feat!: big breaking change"]
        self.assertEqual(classify_bump(msgs), "major")

    def test_no_conventional(self):
        self.assertEqual(classify_bump(["chore: bump deps", "docs: update readme"]), "none")

    def test_empty(self):
        self.assertEqual(classify_bump([]), "none")

    def test_scoped_feat(self):
        self.assertEqual(classify_bump(["feat(cli): add --json flag"]), "minor")


class TestNextVersion(unittest.TestCase):
    def test_major(self):
        v = next_version(Version(1, 2, 3), ["feat!: breaking"])
        self.assertEqual(v, Version(2, 0, 0))

    def test_minor(self):
        v = next_version(Version(1, 2, 3), ["feat: new thing"])
        self.assertEqual(v, Version(1, 3, 0))

    def test_patch(self):
        v = next_version(Version(1, 2, 3), ["fix: a bug"])
        self.assertEqual(v, Version(1, 2, 4))

    def test_no_conventional_bumps_patch(self):
        v = next_version(Version(1, 2, 3), ["chore: cleanup"])
        self.assertEqual(v, Version(1, 2, 4))

    def test_from_zero(self):
        v = next_version(Version(0, 0, 0), ["feat: first feature"])
        self.assertEqual(v, Version(0, 1, 0))


class TestBuildChangelog(unittest.TestCase):
    def test_empty(self):
        cl = build_changelog([])
        self.assertIn("No conventional commits", cl)

    def test_contains_messages(self):
        cl = build_changelog(["feat: alpha", "fix: beta"])
        self.assertIn("alpha", cl)
        self.assertIn("beta", cl)
        self.assertIn("Changes", cl)


class TestMainCli(unittest.TestCase):
    """Test the main() CLI entry point with --validate."""

    def test_validate_good(self):
        import semver as sv
        self.assertEqual(sv.main(["--validate", "1.2.3"]), 0)

    def test_validate_bad(self):
        import semver as sv
        self.assertEqual(sv.main(["--validate", "bad"]), 1)

    def test_validate_missing_arg(self):
        import semver as sv
        self.assertEqual(sv.main(["--validate"]), 2)


if __name__ == "__main__":
    unittest.main()
