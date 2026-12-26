"""Hermes adapter: dedicated profile, MCP registration, hooks, skills, and one fresh headless session per task.

Facts this relies on are recorded in docs/phase0-report.md (Hermes v0.23).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from importlib import resources
from pathlib import Path

from .. import context, paths, profiles

PROFILE = "nowuseeme"
MCP_NAME = "nusm"  # tool names become mcp__nusm__<tool>
LEGACY_MCP_NAMES = ("nowuseeme",)
CAPABILITIES = {
    "isolated_windows": "supported",
    "event_hooks": "supported",
    "headless": "supported",
    "quota_reading": "degraded",
    "thread_mentions": "supported",
    "model_per_role": "supported",
}
HOOK_EVENTS = ["pre_tool_call", "post_tool_call", "pre_llm_call", "post_api_request", "api_request_error",
               "subagent_start", "subagent_stop", "on_session_start", "on_session_end", "post_compaction"]
# Provider order chosen by the operator: Anthropic -> OpenAI (Codex subscription) -> Nous Portal. Never Ollama.
PROVIDERS = ["anthropic", "openai-codex", "nous"]
STRONG = {"anthropic": "claude-sonnet-4-6"}
CHEAP = {"anthropic": "claude-haiku-4-5"}
CHEAP_ROLES = {"scout-agent", "planner-agent", "data-agent"}
TOOLSETS = {
    "product-agent": "terminal,file,web",
    "scout-agent": "terminal,file",
    "architect-agent": "terminal,file,web",
    "planner-agent": "file",
    "developer-agent": "terminal,file",
    "security-agent": "terminal,file",
    "qa-agent": "terminal,file",
    "manager-agent": "terminal,file",
    "data-agent": "terminal,file",
}
_QUOTA = re.compile(r"(usage limit|rate limit|quota|429|insufficient credits|credit balance|resets? at)", re.I)


def launcher_path() -> Path:
    return paths.data_dir() / "bin" / "nusm_launch.py"


def write_launcher() -> Path:
    """A tiny launcher so hooks/MCP find this exact package (dev checkout or installed) and data dir."""
    pkg_parent = Path(__file__).resolve().parents[2]
    home = str(paths.data_dir())  # resolved now: runtimes may start MCP servers/hooks with a filtered environment
    p = launcher_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        "import os, sys, traceback\n"
        f"sys.path.insert(0, {str(pkg_parent)!r})\n"
        + f"os.environ['NUSM_HOME'] = {home!r}  # pinned at install; never inherit a stray value\n"
        + "try:\n"
        "    from nowuseeme.cli import main\n"
        "    sys.exit(main())\n"
        "except SystemExit:\n"
        "    raise\n"
        "except BaseException:\n"
        "    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'launcher-error.log'), 'a') as f:\n"
        "        traceback.print_exc(file=f)\n"
        "    raise\n", encoding="utf-8")
    return p


def _py() -> str:
    return sys.executable.replace("\\", "/")


def hooks_config(launcher: Path) -> dict:
    cmd = f"{_py()} {launcher.as_posix()} hook"
    cfg = {}
    for ev in HOOK_EVENTS:
        entry = {"command": cmd, "timeout": 30}
        if ev == "pre_tool_call":
            entry["fail_closed"] = True
        cfg[ev] = [entry]
    return cfg


def profile_skills_dir(runner=subprocess.run) -> Path:
    r = runner(["hermes", "-p", PROFILE, "config", "path"], capture_output=True, text=True)
    return Path(r.stdout.strip()).parent / "skills" / "nowuseeme"


def install(runner=subprocess.run) -> list:
    """Create/refresh the dedicated Hermes profile. Never touches the operator's other profiles."""
    steps = []
    listed = runner(["hermes", "profile", "list"], capture_output=True, text=True).stdout or ""
    if not re.search(rf"\b{PROFILE}\b", listed):
        runner(["hermes", "profile", "create", PROFILE, "--clone", "--no-alias", "--description",
                "Now U See Me: nine-agent team, one thread"], capture_output=True, text=True)
        steps.append("profile created")
    launcher = write_launcher()
    sub_kw = dict(capture_output=True, text=True, encoding="utf-8", errors="replace")
    for name in (MCP_NAME, *LEGACY_MCP_NAMES):
        runner(["hermes", "-p", PROFILE, "mcp", "remove", name], input="y\n", **sub_kw)
    runner(["hermes", "-p", PROFILE, "mcp", "add", MCP_NAME, "--command", _py(), "--args", launcher.as_posix(), "mcp"],
           input="Y\n", **sub_kw)
    steps.append("mcp registered")
    runner(["hermes", "-p", PROFILE, "config", "set", "hooks", json.dumps(hooks_config(launcher))],
           capture_output=True, text=True)
    runner(["hermes", "-p", PROFILE, "config", "set", "hooks_auto_accept", "true"], capture_output=True, text=True)
    steps.append("hooks configured")
    sd = profile_skills_dir(runner)
    (sd / "now-u-see-me").mkdir(parents=True, exist_ok=True)
    entry = resources.files("nowuseeme").joinpath("skills/now-u-see-me/SKILL.md").read_text(encoding="utf-8")
    (sd / "now-u-see-me" / "SKILL.md").write_text(entry, encoding="utf-8")
    for agent in profiles.AGENTS:
        (sd / f"nusm-{agent}").mkdir(parents=True, exist_ok=True)
        (sd / f"nusm-{agent}" / "SKILL.md").write_text(profiles.skill_markdown(agent), encoding="utf-8")
    steps.append(f"skills installed in {sd}")
    return steps


def model_for(agent: str, provider: str) -> str | None:
    table = CHEAP if agent in CHEAP_ROLES else STRONG
    return table.get(provider)


def build_prompt(svc, demand_id: str, agent: str, task: str, card_id: str | None) -> str:
    packet = context.build(svc.store, demand_id, agent, card_id, profile_text=profiles.render(agent))
    root = svc.store.conn.execute("SELECT p.root FROM demands d JOIN projects p ON p.id=d.project_id WHERE d.id=?",
                                  (demand_id,)).fetchone()
    head = (f"demand_id: {demand_id}\ncard_id: {card_id or '-'}\nproject_root: {root[0] if root else '-'}\n"
            f"your_name: {agent}\n\n## Your task now\n{task}\n\n")
    return head + context.render(packet)


def run_agent(svc, demand_id: str, agent: str, task: str, card_id: str | None = None, cwd: str | None = None,
              runner=subprocess.run, timeout: int = 1800) -> dict:
    if agent not in profiles.AGENTS:
        raise ValueError(f"unknown agent {agent}")
    prompt = build_prompt(svc, demand_id, agent, task, card_id)
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write(prompt)
        qfile = f.name
    env = dict(os.environ, NUSM_AGENT=agent, NUSM_DEMAND=demand_id)
    attempts = []
    try:
        for provider in PROVIDERS:
            cmd = ["hermes", "-p", PROFILE, "chat", "-Q", "--query-file", qfile, "--provider", provider,
                   "--source", "tool", "--accept-hooks", "--ignore-rules", "-t", TOOLSETS[agent], "--max-turns", "80"]
            model = model_for(agent, provider)
            if model:
                cmd += ["-m", model]
            r = runner(cmd, capture_output=True, text=True, env=env, cwd=cwd, timeout=timeout,
                       encoding="utf-8", errors="replace")
            out = (r.stdout or "") + (r.stderr or "")
            attempts.append({"provider": provider, "returncode": r.returncode})
            if r.returncode == 0 and not _QUOTA.search(r.stderr or ""):
                return {"ok": True, "provider": provider, "output": r.stdout, "attempts": attempts}
            if not _QUOTA.search(out):
                return {"ok": False, "provider": provider, "output": out[-4000:], "attempts": attempts}
            svc.record_run(agent, status="operational_failure", demand_id=demand_id, provider=provider)
        return {"ok": False, "provider": None, "output": "all providers hit their limits", "attempts": attempts}
    finally:
        os.unlink(qfile)
