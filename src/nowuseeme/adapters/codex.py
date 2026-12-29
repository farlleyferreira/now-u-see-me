"""Codex adapter.

OpenAI Codex (codex CLI / API) can serve as a runtime for Now U See Me agents.
Codex reads AGENTS.md from the project root, which is the file this adapter
generates.

Capability matrix (assessment for card CARD-README-CODEX / parity #160):

    status     meaning
    ---------  ---------------------------------------------------------------
    supported  adapter implements it end to end
    degraded   runtime supports it, but this adapter wires it partially or
               leaves a manual step
    absent     adapter does not implement it and there is no documented
               supported path used here

    capability          status    basis
    ------------------  --------  ---------------------------------------------
    isolated_windows    degraded  Codex CLI runs one session per terminal/cwd;
                                  no isolated per-agent window is created by
                                  this adapter (AGENTS.md is shared).
    event_hooks         degraded  Codex lifecycle hooks exist (PreToolUse,
                                  PostToolUse, SessionStart, Stop, ... via
                                  .codex/hooks.json or [hooks] in config.toml),
                                  but this adapter does not install hooks.
    headless            degraded  `codex exec` (incl. `codex exec --json`) is
                                  documented non-interactive mode, but
                                  open_headless_session() returns None (not
                                  wired).
    quota_reading       absent    no quota/rate-limit introspection in the
                                  adapter; Codex docs do not document a stable
                                  CLI read API for remaining quota.
    thread_mentions     degraded  thread handoffs use the nusm_* MCP tools;
                                  Codex supports MCP servers via [mcp_servers]
                                  in config.toml, but this adapter does not
                                  write that config (AGENTS.md asks for manual
                                  setup).
    model_per_role      absent    Codex CLI accepts --model/--profile (profile
                                  config files), but this adapter has no
                                  per-role model mapping.

Sources (public OpenAI Codex documentation, read 2026-12-28; the codex CLI is
NOT installed on the assessment machine, so nothing here is runtime-verified):
    - AGENTS.md discovery: https://developers.openai.com/codex/agent-configuration/agents-md
    - Non-interactive mode (`codex exec`): https://developers.openai.com/codex/non-interactive-mode
    - Hooks: https://developers.openai.com/codex/hooks
    - MCP configuration: https://developers.openai.com/codex/config-file/config-reference
    - Model/profile selection: https://developers.openai.com/codex/config-file/config-reference

Interface (matches adapters/hermes.py contract):
    install(project_root)                        -> list[str]  steps performed
    uninstall(project_root)                      -> list[str]  steps performed
    generate_agents(project_root, check=False)   -> list[Path] files written / checked
    open_headless_session(demand_id, agent)      -> None       (degraded — not wired)
"""
from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

from .. import profiles

# Capabilities assessed from this adapter's implementation plus public Codex
# CLI documentation (see module docstring). Public docs only: the codex CLI is
# not installed on the assessment machine, so no runtime verification is
# claimed. Update this table if a later runtime evaluation contradicts it.
CAPABILITIES: dict[str, str] = {
    "isolated_windows": "degraded",
    "event_hooks": "degraded",
    "headless": "degraded",
    "quota_reading": "absent",
    "thread_mentions": "degraded",
    "model_per_role": "absent",
}

# Evidence basis for each capability entry: short note + public source URL.
CAPABILITY_NOTES: dict[str, dict[str, str]] = {
    "isolated_windows": {
        "note": "Codex runs one session per terminal/cwd; adapter creates no isolated per-agent window.",
        "source": "https://developers.openai.com/codex/agent-configuration/agents-md",
    },
    "event_hooks": {
        "note": "Codex hooks exist (PreToolUse/PostToolUse/SessionStart/Stop via .codex/hooks.json or [hooks]); adapter installs none.",
        "source": "https://developers.openai.com/codex/hooks",
    },
    "headless": {
        "note": "codex exec (--json) is documented non-interactive mode; adapter open_headless_session() returns None (not wired).",
        "source": "https://developers.openai.com/codex/non-interactive-mode",
    },
    "quota_reading": {
        "note": "No quota reading in adapter; no stable documented CLI read API for remaining quota.",
        "source": "https://developers.openai.com/codex/config-file/config-reference",
    },
    "thread_mentions": {
        "note": "Handoffs use nusm_* MCP tools; Codex supports [mcp_servers] but adapter does not write config.toml.",
        "source": "https://developers.openai.com/codex/config-file/config-reference",
    },
    "model_per_role": {
        "note": "Codex CLI accepts --model/--profile; adapter has no per-role model mapping.",
        "source": "https://developers.openai.com/codex/config-file/config-reference",
    },
}

AGENTS_MD_NAME = "AGENTS.md"
_BACKUP_SUFFIX = ".bak"


def _backup_path(target: Path) -> Path:
    """Return the backup path: AGENTS.md -> AGENTS.md.bak (not AGENTS.bak)."""
    return target.parent / (target.name + _BACKUP_SUFFIX)


# ---------------------------------------------------------------------------
# Content generation
# ---------------------------------------------------------------------------

def _agents_md_content() -> str:
    """Generate AGENTS.md content deterministically from the profiles module.

    Codex reads AGENTS.md from the project root.  The content is identical to
    the Claude Code adapter's; only the preamble notes the runtime.
    """
    lines: list[str] = []
    lines.append("# Now U See Me — Agent Instructions for Codex\n")
    lines.append(
        "This file is generated by `now-u-see-me install --adapter codex`.\n"
        "Do not edit by hand; run `now-u-see-me install --adapter codex` to regenerate.\n"
    )
    lines.append(
        "\n## MCP Server\n\n"
        "Connect the Now U See Me MCP server with:\n"
        "```\nnow-u-see-me mcp-server --stdio\n```\n"
        "All `nusm_*` tools are available via stdio transport.\n"
    )
    caps = ", ".join(f"{k}={v}" for k, v in CAPABILITIES.items())
    lines.append(
        "\n## Capability Notice\n\n"
        "Codex adapter capabilities (assessed from adapter code plus public Codex CLI "
        f"documentation, not runtime-verified): {caps}.  "
        "See CAPABILITIES and CAPABILITY_NOTES in adapters/codex.py.\n"
    )
    lines.append("\n## Agent Roles\n")
    for agent in profiles.AGENTS:
        soul = profiles.render(agent)
        lines.append(f"\n---\n\n### {agent}\n\n")
        lines.append(soul)
    return "\n".join(lines)


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

def generate_agents(project_root: Path, check: bool = False) -> list[Path]:
    """Return the list of files this adapter manages.

    When *check* is True: compare each file's current hash against what would
    be generated and raise AssertionError if any file is stale or missing.
    When *check* is False: write (or overwrite with backup) the files and return
    the list of Paths written.
    """
    project_root = Path(project_root)
    target = project_root / AGENTS_MD_NAME
    content = _agents_md_content()

    if check:
        if not target.exists():
            raise AssertionError(f"{target} does not exist; run install to generate it")
        if _file_hash(target) != _content_hash(content):
            raise AssertionError(
                f"{target} is stale; run `now-u-see-me install --adapter codex` to regenerate"
            )
        return [target]

    # Write with backup if the file already exists and differs.
    if target.exists() and _file_hash(target) != _content_hash(content):
        shutil.copy2(target, _backup_path(target))

    # Use LF line endings on all platforms so the hash is deterministic.
    with open(target, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    return [target]


def install(project_root: Path) -> list[str]:
    """Write AGENTS.md into *project_root*.  Returns a list of human-readable steps."""
    project_root = Path(project_root).expanduser().resolve()
    if not project_root.is_dir():  # FINDING-L7: never create directories from a caller-supplied path
        raise ValueError(f"project root is not an existing directory: {project_root}")
    target = project_root / AGENTS_MD_NAME
    backed_up = target.exists()
    generate_agents(project_root, check=False)
    steps: list[str] = []
    if backed_up:
        backup = _backup_path(target)
        if backup.exists():
            steps.append(f"existing {AGENTS_MD_NAME} backed up to {backup.name}")
    steps.append(
        f"{AGENTS_MD_NAME} written to {project_root} ({len(profiles.AGENTS)} agents) — "
        "NOTE: Codex capabilities assessed from docs + adapter code (not runtime-verified); "
        "headless stays unwired (degraded)"
    )
    return steps


def uninstall(project_root: Path) -> list[str]:
    """Remove AGENTS.md from *project_root* if it was installed by this adapter."""
    project_root = Path(project_root)
    target = project_root / AGENTS_MD_NAME
    steps: list[str] = []
    if not target.exists():
        steps.append(f"{AGENTS_MD_NAME} not found in {project_root}; nothing to remove")
        return steps
    content = _agents_md_content()
    if _file_hash(target) == _content_hash(content):
        target.unlink()
        steps.append(f"{AGENTS_MD_NAME} removed from {project_root}")
    else:
        steps.append(
            f"WARNING: {AGENTS_MD_NAME} in {project_root} has been modified; "
            "not removing — delete manually if intended"
        )
    # FINDING-L6: the user's own file (kept as .bak when we installed) comes back when ours is removed;
    # when our file was modified it stays, and so does the backup.
    backup = _backup_path(target)
    if backup.exists() and not target.exists():
        backup.replace(target)
        steps.append(f"{AGENTS_MD_NAME} restored from {backup.name}")
    elif backup.exists():
        steps.append(f"{backup.name} kept (your previous {AGENTS_MD_NAME})")
    return steps


def open_headless_session(
    demand_id: str,
    agent: str,
    runner=subprocess.run,  # noqa: ARG001  (kept for interface parity)
) -> "subprocess.Popen | None":
    """Open a headless Codex session.

    Headless is *degraded*: Codex documents `codex exec` as non-interactive
    mode, but this adapter does not wire it yet.  Returns None so callers
    degrade gracefully.
    """
    return None
