#!/usr/bin/env python3
"""CI skills-lint: validates catalog.json entries, paths, pins, and licenses.

Exit codes:
  0  all checks passed
  1  one or more checks failed
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SKILLS_DIR = Path(__file__).parent.parent / "src" / "nowuseeme" / "skills"
CATALOG_FILE = SKILLS_DIR / "catalog.json"

KNOWN_ROLES = {
    "architect-agent",
    "data-agent",
    "developer-agent",
    "manager-agent",
    "planner-agent",
    "product-agent",
    "qa-agent",
    "scout-agent",
    "security-agent",
    "*",  # universal
}

REQUIRED_FIELDS = {"id", "path", "roles", "license", "pin"}
REQUIRED_NONEMPTY = {"id", "path", "roles", "license"}


def error(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)


def main() -> int:
    if not CATALOG_FILE.exists():
        error(f"catalog.json not found at {CATALOG_FILE}")
        return 1

    try:
        data = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        error(f"catalog.json is not valid JSON: {exc}")
        return 1

    entries = data.get("entries")
    if not isinstance(entries, list):
        error("catalog.json missing 'entries' array")
        return 1

    failures = 0
    seen_ids: set[str] = set()

    for i, entry in enumerate(entries):
        prefix = f"entry[{i}] id={entry.get('id', '?')!r}"

        # Required fields present
        for field in REQUIRED_FIELDS:
            if field not in entry:
                error(f"{prefix}: missing field '{field}'")
                failures += 1

        # Required non-empty fields
        for field in REQUIRED_NONEMPTY:
            val = entry.get(field)
            if not val:
                error(f"{prefix}: field '{field}' must be non-empty")
                failures += 1

        # Duplicate ids
        eid = entry.get("id", "")
        if eid in seen_ids:
            error(f"{prefix}: duplicate id '{eid}'")
            failures += 1
        seen_ids.add(eid)

        # Path must resolve to an existing file
        rel_path = entry.get("path", "")
        if rel_path:
            full_path = SKILLS_DIR / rel_path
            if not full_path.exists():
                error(f"{prefix}: path '{rel_path}' does not exist ({full_path})")
                failures += 1

        # Roles must be a non-empty list of known role strings
        roles = entry.get("roles", [])
        if not isinstance(roles, list) or not roles:
            error(f"{prefix}: 'roles' must be a non-empty list")
            failures += 1
        else:
            for role in roles:
                if role not in KNOWN_ROLES:
                    error(f"{prefix}: unknown role '{role}' (known: {sorted(KNOWN_ROLES)})")
                    failures += 1

        # License must be a non-empty string
        license_ = entry.get("license", "")
        if not isinstance(license_, str) or not license_.strip():
            error(f"{prefix}: 'license' must be a non-empty string")
            failures += 1

        # pin: must be present (may be null for in-repo skills; non-null for external)
        if "pin" not in entry:
            error(f"{prefix}: 'pin' field missing (use null for in-repo skills)")
            failures += 1

    if failures == 0:
        print(f"skills-lint: OK ({len(entries)} entries)")
        return 0
    else:
        print(f"skills-lint: FAILED ({failures} error(s) in {len(entries)} entries)")
        return 1


if __name__ == "__main__":
    sys.exit(main())
