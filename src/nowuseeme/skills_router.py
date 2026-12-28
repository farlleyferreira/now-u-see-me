"""Skills router: given a role and card_type, return the content of matching skills."""
from __future__ import annotations

import importlib.resources
import json
from pathlib import Path

_CATALOG_PATH = "catalog.json"
_SKILLS_PACKAGE = "nowuseeme.skills"


def _load_catalog() -> list[dict]:
    """Load catalog.json from the skills package."""
    try:
        ref = importlib.resources.files(_SKILLS_PACKAGE).joinpath(_CATALOG_PATH)
        text = ref.read_text(encoding="utf-8")
    except (FileNotFoundError, AttributeError):
        # Fallback for older Python / editable installs
        here = Path(__file__).parent / "skills" / _CATALOG_PATH
        text = here.read_text(encoding="utf-8")
    return json.loads(text).get("entries", [])


def _read_skill(path: str) -> str:
    """Read a SKILL.md file by its catalog path (relative to skills/)."""
    try:
        ref = importlib.resources.files(_SKILLS_PACKAGE).joinpath(path)
        return ref.read_text(encoding="utf-8")
    except (FileNotFoundError, AttributeError):
        here = Path(__file__).parent / "skills" / path
        return here.read_text(encoding="utf-8")


def route(role: str, card_type: str = "task") -> list[str]:  # noqa: ARG001
    """Return skill contents for *role* and *card_type*.

    card_type is accepted for forward compatibility; routing is currently
    role-only (every card type for a role gets the same skills).

    Returns a list of SKILL.md content strings, universal skills first.
    """
    entries = _load_catalog()
    result = []
    # universal skills ("*") first, then role-specific
    for universal in (True, False):
        for entry in entries:
            roles = entry.get("roles", [])
            is_universal = "*" in roles
            if is_universal != universal:
                continue
            if is_universal or role in roles:
                try:
                    content = _read_skill(entry["path"])
                    result.append(content)
                except OSError:
                    # Missing file: skip gracefully (lint will catch it)
                    pass
    return result
