"""Mask well-known secret shapes before free text is persisted.

Only free text is masked (messages, document content, text evidence, checkpoint details, claims).
Identifiers, paths, refs and hashes never go through here.
"""
from __future__ import annotations

import re

MASK = "***"
_B = r"(?<![A-Za-z0-9_\-])"  # a token starts at a boundary, so 'risk-…' or 'task-…' never match

_TOKEN_PATTERNS = [
    re.compile(_B + r"sk-ant-[A-Za-z0-9_\-]{16,}"),
    re.compile(_B + r"sk-(?:proj-)?[A-Za-z0-9]{20,}"),
    re.compile(_B + r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(_B + r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(_B + r"xox[abprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(_B + r"AKIA[0-9A-Z]{16}"),
    re.compile(_B + r"AIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]
# KEY=value / KEY: value where KEY names a secret. 'max_tokens' or 'token_count' do not match.
_ASSIGN = re.compile(
    r"(?i)(?<![A-Za-z0-9])((?:[A-Za-z0-9]+[_-])*(?:password|passwd|pwd|secret|api[_-]?key|apikey|"
    r"access[_-]?token|auth[_-]?token|token|client[_-]?secret))(?![A-Za-z0-9])(\s*[:=]\s*)([\"']?)([^\s'\"]{4,})"
)
_URL_CRED = re.compile(r"(\b[a-z][a-z0-9+.\-]*://[^/\s:@]+:)([^@\s/]+)(@)")


def mask(text: str) -> str:
    if not text or not isinstance(text, str):
        return text
    out = _URL_CRED.sub(lambda m: m.group(1) + MASK + m.group(3), text)
    for pat in _TOKEN_PATTERNS:
        out = pat.sub(MASK, out)
    out = _ASSIGN.sub(lambda m: m.group(1) + m.group(2) + m.group(3) + MASK, out)
    return out


def mask_obj(obj):
    """Recursively mask strings inside JSON-like structures (before serialising them)."""
    if isinstance(obj, str):
        return mask(obj)
    if isinstance(obj, dict):
        return {k: mask_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask_obj(v) for v in obj]
    return obj
