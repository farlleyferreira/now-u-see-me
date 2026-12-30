#!/usr/bin/env python3
"""scripts/semver.py — conventional commits → next SemVer.

Usage:
    python scripts/semver.py              # print next version to stdout
    python scripts/semver.py --current    # print latest tag (or 0.0.0)
    python scripts/semver.py --validate <version>  # exit 0 if valid SemVer

Conventional commit prefixes that bump version:
    BREAKING CHANGE / feat!  → major
    feat                     → minor
    fix / perf / refactor    → patch

Exits non-zero when git is not available or the computed version is 0.0.0
(no commits found).
"""
from __future__ import annotations

import re
import subprocess
import sys
from typing import NamedTuple

SEMVER_RE = re.compile(
    r"^v?(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<pre>[a-zA-Z0-9._-]+))?(?:\+(?P<build>[a-zA-Z0-9._-]+))?$"
)

BREAKING_RE = re.compile(
    r"^(\w+)(\(.+\))?!:|BREAKING[- ]CHANGE", re.IGNORECASE
)
FEAT_RE = re.compile(r"^feat(\(.+\))?:", re.IGNORECASE)
PATCH_RE = re.compile(r"^(fix|perf|refactor)(\(.+\))?:", re.IGNORECASE)


class Version(NamedTuple):
    major: int
    minor: int
    patch: int

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"

    def bump_major(self) -> "Version":
        return Version(self.major + 1, 0, 0)

    def bump_minor(self) -> "Version":
        return Version(self.major, self.minor + 1, 0)

    def bump_patch(self) -> "Version":
        return Version(self.major, self.minor, self.patch + 1)


def _run(cmd: list[str]) -> str:
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def latest_tag() -> str | None:
    """Return the most recent vX.Y.Z tag reachable from HEAD, or None."""
    out = _run(["git", "tag", "--sort=-version:refname", "--list", "v*"])
    for line in out.splitlines():
        line = line.strip()
        if SEMVER_RE.match(line):
            return line
    return None


def parse_version(tag: str) -> Version:
    m = SEMVER_RE.match(tag)
    if not m:
        raise ValueError(f"not a valid SemVer tag: {tag!r}")
    return Version(int(m.group("major")), int(m.group("minor")), int(m.group("patch")))


def commits_since(tag: str | None) -> list[str]:
    """Return list of commit subject lines since *tag* (or all commits).

    When *tag* already points at HEAD — the release workflow checks out the tag it is
    publishing — that tag is skipped and the previous version tag is used, so the
    changelog still lists the commits that went into the release.
    """
    if tag:
        tag_sha = _run(["git", "rev-parse", f"{tag}^{{commit}}"])
        head_sha = _run(["git", "rev-parse", "HEAD"])
        if tag_sha and tag_sha == head_sha:
            prior = _run([
                "git", "tag", "--sort=-version:refname", "--list", "v*", "--merged", "HEAD~1",
            ])
            tag = next(
                (t.strip() for t in prior.splitlines() if SEMVER_RE.match(t.strip())),
                None,
            )
    log_range = f"{tag}..HEAD" if tag else "HEAD"
    out = _run(["git", "log", log_range, "--format=%s"])
    return [line for line in out.splitlines() if line.strip()]


def classify_bump(messages: list[str]) -> str:
    """Return 'major', 'minor', 'patch', or 'none'."""
    bump = "none"
    for msg in messages:
        if BREAKING_RE.search(msg):
            return "major"
        if FEAT_RE.match(msg):
            bump = "minor"
        elif bump != "minor" and PATCH_RE.match(msg):
            bump = "patch"
    return bump


def next_version(current: Version, messages: list[str]) -> Version:
    bump = classify_bump(messages)
    if bump == "major":
        return current.bump_major()
    if bump == "minor":
        return current.bump_minor()
    if bump == "patch":
        return current.bump_patch()
    # No conventional commits found — bump patch by default
    return current.bump_patch()


def build_changelog(messages: list[str]) -> str:
    """Format commit messages as a simple markdown changelog block."""
    if not messages:
        return "No conventional commits since last release.\n"
    lines = ["### Changes\n"]
    for msg in messages:
        lines.append(f"- {msg}")
    return "\n".join(lines) + "\n"


def validate(version_str: str) -> bool:
    return bool(SEMVER_RE.match(version_str))


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv

    if "--validate" in args:
        idx = args.index("--validate")
        try:
            v = args[idx + 1]
        except IndexError:
            print("ERROR: --validate requires a version argument", file=sys.stderr)
            return 2
        if validate(v):
            print(f"valid: {v}")
            return 0
        print(f"ERROR: {v!r} is not valid SemVer", file=sys.stderr)
        return 1

    tag = latest_tag()

    if "--current" in args:
        print(tag or "0.0.0")
        return 0

    if "--changelog" in args:
        messages = commits_since(tag)
        print(build_changelog(messages), end="")
        return 0

    base = parse_version(tag) if tag else Version(0, 0, 0)
    messages = commits_since(tag)
    nxt = next_version(base, messages)

    if nxt == Version(0, 0, 0):
        print("ERROR: computed version is 0.0.0 — no commits found", file=sys.stderr)
        return 1

    print(str(nxt))
    return 0


if __name__ == "__main__":
    sys.exit(main())
