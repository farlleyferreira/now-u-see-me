"""Mask well-known secret shapes before anything is persisted."""
from __future__ import annotations

import re

MASK = "***"

_TOKEN_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"xox[abprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
]
_ASSIGN = re.compile(
    r"(?i)\b([A-Z0-9_]*(?:password|passwd|secret|token|api[_-]?key)[A-Z0-9_]*)(\s*[:=]\s*)([^\s'\"]+)"
)
_URL_CRED = re.compile(r"(\b[a-z][a-z0-9+.\-]*://[^/\s:@]+:)([^@\s/]+)(@)")


def mask(text: str) -> str:
    if not text:
        return text
    out = _URL_CRED.sub(lambda m: m.group(1) + MASK + m.group(3), text)
    for pat in _TOKEN_PATTERNS:
        out = pat.sub(MASK, out)
    out = _ASSIGN.sub(lambda m: m.group(1) + m.group(2) + MASK, out)
    return out


def mask_obj(obj):
    """Recursively mask strings inside JSON-like structures."""
    if isinstance(obj, str):
        return mask(obj)
    if isinstance(obj, dict):
        return {k: mask_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask_obj(v) for v in obj]
    return obj
