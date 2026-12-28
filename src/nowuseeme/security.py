"""Security hardening: secret scanning, severity policy and STRIDE-lite threat model storage.

Secrets are never returned or persisted raw: the scanner reports only a masked excerpt and a
fingerprint derived from pattern + location. Every human-facing text here is pt-BR.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from .redact import mask, find_secret_spans

SEVERITIES = ("critical", "high", "medium", "low")
BLOCKING_SEVERITIES = ("critical", "high")
FINDING_KINDS = ("secret", "injection", "authz", "dependency", "other")
FINDING_STATUSES = ("open", "resolved", "false_positive", "accepted", "redacted")
FINDING_ACTORS = ("security-agent", "operator")

STRIDE = (
    "spoofing", "tampering", "repudiation",
    "information_disclosure", "denial_of_service", "elevation_of_privilege",
)
STRIDE_LABELS = {
    "spoofing": "Falsificação de identidade",
    "tampering": "Adulteração",
    "repudiation": "Repúdio",
    "information_disclosure": "Divulgação de informação",
    "denial_of_service": "Negação de serviço",
    "elevation_of_privilege": "Elevação de privilégio",
}
SEVERITY_LABELS = {"critical": "Crítica", "high": "Alta", "medium": "Média", "low": "Baixa"}
FINDING_STATUS_LABELS = {
    "open": "Aberto", "resolved": "Resolvido", "false_positive": "Falso positivo",
    "accepted": "Aceite registrado", "redacted": "Redigido",
}
FINDING_KIND_LABELS = {
    "secret": "Segredo", "injection": "Injeção", "authz": "Autorização",
    "dependency": "Dependência", "other": "Outro",
}

# Severity policy (parity #177): high/critical with evidence blocks the card; medium/low is a suggestion
# or a registered acceptance. Enforced by Service.move_card (security -> qa) and Service.triage_finding.
SEVERITY_POLICY = {
    "critical": {
        "blocks_card": True,
        "action": "Bloqueia o card; devolver ao developer-agent e notificar o operador é recomendado.",
    },
    "high": {"blocks_card": True, "action": "Bloqueia o card; devolver ao developer-agent."},
    "medium": {"blocks_card": False, "action": "Registrar como sugestão ou aceite registrado; o card pode seguir."},
    "low": {"blocks_card": False, "action": "Registrar como sugestão; o card segue."},
}

# Mapping from the redaction pattern name to the initial severity of a scanned occurrence.
PATTERN_SEVERITY = {
    "anthropic_key": "high",
    "openai_key": "high",
    "github_token": "high",
    "github_pat": "high",
    "slack_token": "high",
    "aws_access_key": "high",
    "google_api_key": "high",
    "private_key_block": "critical",
    "secret_assignment": "high",
    "url_credentials": "high",
}

SKIP_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__",
    ".pytest_cache", "dist", "build", ".worktrees", ".mypy_cache", ".ruff_cache",
}
MAX_SCAN_BYTES = 2 * 1024 * 1024


def severity_blocks(severity: str) -> bool:
    return severity in BLOCKING_SEVERITIES


def _fingerprint(pattern: str, path: str, line: int, column: int) -> str:
    key = f"{pattern}|{path}|{line}|{column}".encode("utf-8", "replace")
    return hashlib.sha256(key).hexdigest()[:16]


def scan_text(text: str, path: str = "<text>") -> list[dict]:
    """Return masked secret occurrences found in text. Never returns the raw secret."""
    findings: list[dict] = []
    for pattern, start, excerpt in find_secret_spans(text):
        line = text.count("\n", 0, start) + 1
        column = start - (text.rfind("\n", 0, start) + 1) + 1
        findings.append({
            "pattern": pattern,
            "severity": PATTERN_SEVERITY.get(pattern, "high"),
            "path": path,
            "line": line,
            "column": column,
            "fingerprint": _fingerprint(pattern, path, line, column),
            "redacted": excerpt,
        })
    findings.sort(key=lambda f: (f["line"], f["column"], f["pattern"]))
    return findings


def _iter_files(root: Path):
    if root.is_file():
        yield root, root.name
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            p = Path(dirpath) / name
            rel = p.relative_to(root).as_posix()
            yield p, rel


def scan_path(path) -> dict:
    """Scan a file or directory. Skips known vendor/VCS directories and binary or huge files."""
    root = Path(path)
    if not root.exists():
        raise FileNotFoundError(f"path not found: {root}")
    scanned = 0
    findings: list[dict] = []
    for p, label in _iter_files(root):
        try:
            if not p.is_file() or p.is_symlink():
                continue
            if p.stat().st_size > MAX_SCAN_BYTES:
                continue
            data = p.read_bytes()
        except OSError:
            continue
        if b"\x00" in data[:1024]:
            continue  # binary file
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("utf-8", errors="ignore")
        scanned += 1
        findings.extend(scan_text(text, path=label))
    return {"scanned": scanned, "findings": findings}


def normalize_threat_entries(entries) -> list[dict]:
    """Validate and mask a STRIDE-lite threat model. Raises ValueError on invalid input."""
    if not isinstance(entries, list) or not entries:
        raise ValueError("entries must be a non-empty list")
    out: list[dict] = []
    for i, item in enumerate(entries):
        if not isinstance(item, dict):
            raise ValueError(f"entry {i} must be an object")
        category = str(item.get("category") or "").strip().lower().replace("-", "_").replace(" ", "_")
        if category not in STRIDE:
            raise ValueError(f"entry {i} category must be one of {list(STRIDE)}")
        threat = mask(str(item.get("threat") or "").strip())
        if not threat:
            raise ValueError(f"entry {i} needs a non-empty threat")
        mitigation = mask(str(item.get("mitigation") or "").strip())
        if not mitigation:
            raise ValueError(f"entry {i} needs a non-empty mitigation")
        boundary = mask(str(item.get("boundary") or "").strip())
        severity = str(item.get("severity") or "").strip().lower()
        if severity not in SEVERITIES:
            raise ValueError(f"entry {i} severity must be one of {list(SEVERITIES)}")
        acceptance = mask(str(item.get("acceptance") or "").strip())
        accepted_by = mask(str(item.get("accepted_by") or "").strip())
        if acceptance and severity_blocks(severity) and not accepted_by:
            raise ValueError(f"entry {i}: residual acceptance of a {severity} threat requires accepted_by")
        out.append({
            "category": category, "threat": threat, "boundary": boundary, "mitigation": mitigation,
            "severity": severity, "acceptance": acceptance, "accepted_by": accepted_by,
        })
    return out


def _cell(value) -> str:
    text = str(value or "").strip().replace("|", "\\|").replace("\n", " ")
    return text or "—"


def render_threat_model_markdown(entries: list[dict], title: str = "") -> str:
    """Render a structured threat model as pt-BR Markdown for the human document kind=threat."""
    heading = f"# Modelo de Ameaças — {title}" if title else "# Modelo de Ameaças"
    lines = [heading, "", "Modelo STRIDE-lite: fronteiras, ameaças, mitigações e aceites registrados.", ""]
    counts = {sev: sum(1 for e in entries if e.get("severity") == sev) for sev in SEVERITIES}
    lines.append("## Resumo por severidade")
    lines.append("")
    lines.append("| Severidade | Ameaças |")
    lines.append("|---|---|")
    for sev in SEVERITIES:
        lines.append(f"| {SEVERITY_LABELS[sev]} | {counts[sev]} |")
    lines.append("")
    lines.append("## Ameaças")
    lines.append("")
    lines.append("| Categoria | Severidade | Ameaça | Fronteira | Mitigação | Aceite / responsável |")
    lines.append("|---|---|---|---|---|---|")
    for e in entries:
        accept = e.get("acceptance") or ""
        if accept and e.get("accepted_by"):
            accept = f"{accept} ({e['accepted_by']})"
        lines.append(
            f"| {_cell(STRIDE_LABELS.get(e['category'], e['category']))} | "
            f"{_cell(SEVERITY_LABELS.get(e['severity'], e['severity']))} | "
            f"{_cell(e['threat'])} | {_cell(e['boundary'])} | {_cell(e['mitigation'])} | {_cell(accept)} |")
    return "\n".join(lines) + "\n"
