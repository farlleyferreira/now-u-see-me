"""Hermes adapter.

Layout it installs (and removes on uninstall):
- one Hermes profile per agent (`nusm-product`, `nusm-architect`, ...), each with its own SOUL, the kit's MCP server
  and hooks. Every agent run is a fresh headless session in that profile, so it shows up under the agent's name;
- in the operator's default profile: the `/now-u-see-me` entry skill, the MCP server and two narrow hooks
  (kit tool calls, and operator messages of sessions that work on a demand). Unrelated chats are never recorded.

Facts this relies on are recorded in docs/phase0-report.md (Hermes v0.23).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from importlib import resources
from pathlib import Path

from .. import context, paths, profiles

HOST_PROFILE = "default"
# Kit tools, plus shell tools: a host session that works on a demand gets the git rules too (no push, no merge or
# commit on main). Unrelated sessions exit after one read-only lookup.
HOST_MATCHER = "mcp__(nusm|nowuseeme)__.*|terminal|execute_code|process"
MCP_NAME = "nusm"  # tool names become mcp__nusm__<tool>
LEGACY_MCP_NAMES = ("nowuseeme",)
LEGACY_PROFILES = ("nowuseeme", "nusm-phase0")
CAPABILITIES = {
    "isolated_windows": "supported",
    "event_hooks": "supported",
    "headless": "supported",
    "quota_reading": "degraded",
    "thread_mentions": "supported",
    "model_per_role": "supported",
}
AGENT_HOOK_EVENTS = ["pre_tool_call", "post_tool_call", "pre_llm_call", "post_api_request", "api_request_error",
                     "subagent_start", "subagent_stop", "on_session_start", "on_session_end", "post_compaction"]
# Provider order chosen by the operator: Anthropic -> OpenAI (Codex subscription) -> Nous Portal. Never Ollama.
PROVIDERS = ["anthropic", "openai-codex", "nous"]
# Every provider in the chain needs its own model name: without one, the runtime falls back to the profile's
# default (an Anthropic model) even on the Codex/Nous attempt, and the whole chain fails with Anthropic's quota
# message. Overridable per installation in <data>/config.json: {"models": {"strong": {...}, "cheap": {...}}}.
STRONG = {"anthropic": "claude-sonnet-4-6", "openai-codex": "gpt-6.2-astra",
          "nous": "deepseek/deepseek-v4.1-flash-1214"}
CHEAP = {"anthropic": "claude-haiku-4-5", "openai-codex": "gpt-6.2-astra",
         "nous": "deepseek/deepseek-v4.1-flash-1214"}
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
_QUOTA = re.compile(r"(usage[ _]limit|rate[- ]limit|quota|429|insufficient credits|credit balance|resets? at|"
                    r"retry after)", re.I)
_KW: dict = dict(capture_output=True, text=True, encoding="utf-8", errors="replace")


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


def command_line(launcher: Path | None = None) -> str:
    """How the operator's session calls the kit (quoted for any shell)."""
    return f'"{_py()}" "{(launcher or launcher_path()).as_posix()}"'


def hook_command(launcher: Path) -> str:
    return f"{_py()} {launcher.as_posix()} hook"


def agent_hooks(launcher: Path) -> dict:
    cmd = hook_command(launcher)
    cfg = {}
    for ev in AGENT_HOOK_EVENTS:
        entry = {"command": cmd, "timeout": 30}
        if ev == "pre_tool_call":
            entry["fail_closed"] = True
        cfg[ev] = [entry]
    return cfg


def host_hooks(launcher: Path) -> dict:
    cmd = hook_command(launcher)
    # Hermes applies matchers with re.fullmatch, so the pattern must cover the whole tool name.
    return {"pre_tool_call": [{"matcher": HOST_MATCHER, "command": cmd, "timeout": 30,
                               "fail_closed": True}],
            "pre_llm_call": [{"command": cmd, "timeout": 15}]}


# Backwards-compatible name used by older tests/tools.
hooks_config = agent_hooks


def hermes_root(runner=subprocess.run) -> Path:
    r = runner(["hermes", "-p", HOST_PROFILE, "config", "path"], **_KW)
    return Path((r.stdout or "").strip().splitlines()[-1]).parent


def _profiles(runner) -> str:
    return runner(["hermes", "profile", "list"], **_KW).stdout or ""


def _has_profile(listed: str, name: str) -> bool:
    return re.search(rf"(^|\s|◆){re.escape(name)}(\s|$)", listed, re.M) is not None


def _only_kit_hooks(yaml_text: str, launcher: Path) -> bool:
    """`config get hooks` prints YAML; without a YAML parser we only replace hooks that are all ours."""
    flat = " ".join((yaml_text or "").split())
    if flat in ("", "{}", "null", "None"):
        return True
    return flat.count("command:") == flat.count(launcher.as_posix() + " hook")


def _must(runner, cmd, **kw):
    """Run a configuration command and fail loudly: Hermes reports some refusals only on stderr."""
    r = runner(cmd, **{**_KW, **kw})
    if getattr(r, "returncode", 0) != 0:
        raise RuntimeError(f"`{' '.join(cmd[:6])} ...` failed: {(r.stderr or r.stdout or '').strip()[:400]}")
    return r


def _set_hooks(runner, profile, hooks: dict) -> None:
    # --force: `hooks` is a section; without it Hermes refuses to replace an existing one
    _must(runner, ["hermes", "-p", profile, "config", "set", "--force", "hooks", json.dumps(hooks)])


def _register_mcp(runner, profile, launcher):
    for name in (MCP_NAME, *LEGACY_MCP_NAMES):
        runner(["hermes", "-p", profile, "mcp", "remove", name], input="y\n", **_KW)
    _must(runner, ["hermes", "-p", profile, "mcp", "add", MCP_NAME, "--command", _py(), "--args", launcher.as_posix(),
                   "mcp"], input="Y\n")


def _allowlist(root: Path, launcher: Path, add: bool, events=None) -> None:
    """Approve exactly our hook commands (the gateway never prompts; unapproved hooks are silently skipped)."""
    f = root / "shell-hooks-allowlist.json"
    data = {"approvals": []}
    if f.exists():
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            return  # never clobber a file we cannot read
    cmd = hook_command(launcher)
    approvals = [a for a in data.get("approvals", []) if a.get("command") != cmd]
    if add:
        approvals += [{"event": ev, "command": cmd} for ev in (events or host_hooks(launcher))]
    data["approvals"] = approvals
    f.write_text(json.dumps(data, indent=2), encoding="utf-8")


def entry_skill_text(launcher: Path) -> str:
    raw = resources.files("nowuseeme").joinpath("skills/now-u-see-me/SKILL.md").read_text(encoding="utf-8")
    return raw.replace("{{NUSM}}", command_line(launcher))


def install(runner=subprocess.run) -> list:
    steps = []
    launcher = write_launcher()
    root = hermes_root(runner)
    listed = _profiles(runner)
    for legacy in LEGACY_PROFILES:
        if _has_profile(listed, legacy):
            runner(["hermes", "profile", "delete", legacy, "-y"], input="y\n", **_KW)
            steps.append(f"removed old profile {legacy}")

    # one profile per agent
    for agent in profiles.AGENTS:
        name = profiles.profile_name(agent)
        if not _has_profile(listed, name):
            _must(runner, ["hermes", "profile", "create", name, "--clone-from", HOST_PROFILE, "--no-alias",
                           "--description", f"Now U See Me {agent}: {profiles.AGENTS[agent]['role'].split('.')[0]}."])
            steps.append(f"profile {name} created")
        pdir = root / "profiles" / name
        skills = pdir / "skills"
        if skills.exists():  # lean: an agent gets its role and the kit's tools, not the operator's skill library
            shutil.rmtree(skills, ignore_errors=True)
        skills.mkdir(parents=True, exist_ok=True)
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "SOUL.md").write_text(profiles.render(agent), encoding="utf-8")
        _register_mcp(runner, name, launcher)
        _set_hooks(runner, name, agent_hooks(launcher))
        _must(runner, ["hermes", "-p", name, "config", "set", "hooks_auto_accept", "true"])
        _allowlist(pdir, launcher, add=True, events=AGENT_HOOK_EVENTS)
    steps.append(f"{len(profiles.AGENTS)} agent profiles ready (nusm-*)")

    # the operator's default profile hosts the thread
    _register_mcp(runner, HOST_PROFILE, launcher)
    current = runner(["hermes", "-p", HOST_PROFILE, "config", "get", "hooks"], **_KW).stdout or ""
    if _only_kit_hooks(current, launcher):
        _set_hooks(runner, HOST_PROFILE, host_hooks(launcher))
        _allowlist(root, launcher, add=True)
        steps.append("default profile: MCP server and hooks registered")
    else:
        steps.append("WARNING: your default profile already has other hooks; add the Now U See Me hooks by hand: "
                     + json.dumps(host_hooks(launcher)))
    sd = root / "skills" / "now-u-see-me"
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "SKILL.md").write_text(entry_skill_text(launcher), encoding="utf-8")
    steps.append(f"entry skill installed in {sd}")
    return steps


def uninstall(runner=subprocess.run) -> list:
    steps = []
    launcher = launcher_path()
    try:
        root = hermes_root(runner)
    except (OSError, IndexError):
        return ["hermes not found; nothing to remove there"]
    listed = _profiles(runner)
    for agent in profiles.AGENTS:
        name = profiles.profile_name(agent)
        if _has_profile(listed, name):
            runner(["hermes", "profile", "delete", name, "-y"], input="y\n", **_KW)
            steps.append(f"profile {name} deleted")
    for name in (MCP_NAME, *LEGACY_MCP_NAMES):
        runner(["hermes", "-p", HOST_PROFILE, "mcp", "remove", name], input="y\n", **_KW)
    current = runner(["hermes", "-p", HOST_PROFILE, "config", "get", "hooks"], **_KW).stdout or ""
    if current.strip() not in ("", "{}") and _only_kit_hooks(current, launcher):
        runner(["hermes", "-p", HOST_PROFILE, "config", "unset", "hooks"], **_KW)
    _allowlist(root, launcher, add=False)
    shutil.rmtree(root / "skills" / "now-u-see-me", ignore_errors=True)
    steps.append("default profile cleaned (entry skill, MCP server, hooks)")
    return steps


def _window_flags(window: bool) -> dict:
    """On Windows hide the console window per task unless the operator asked to see it."""
    if window or sys.platform != "win32":
        return {}
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}


def model_for(agent: str, provider: str) -> str | None:
    tier = "cheap" if agent in CHEAP_ROLES else "strong"
    table = dict(CHEAP if tier == "cheap" else STRONG)
    try:
        from ..app import load_config
        override = (load_config().get("models") or {}).get(tier) or {}
        if isinstance(override, dict):
            table.update({k: v for k, v in override.items() if isinstance(v, str) and v.strip()})
    except Exception:  # noqa: BLE001 - a bad config never stops an agent; the built-in table applies
        pass
    return table.get(provider)


def build_prompt(svc, demand_id: str, agent: str, task: str, card_id: str | None) -> str:
    packet = context.build(svc.store, demand_id, agent, card_id, profile_text=profiles.render(agent))
    root = svc.store.conn.execute("SELECT p.root FROM demands d JOIN projects p ON p.id=d.project_id WHERE d.id=?",
                                  (demand_id,)).fetchone()
    head = (f"demand_id: {demand_id}\ncard_id: {card_id or '-'}\nproject_root: {root[0] if root else '-'}\n"
            f"your_name: {agent}\n\n## Your task now\n{task}\n\n")
    return head + context.render(packet)


HEADLESS_COMMAND = ("hermes",)


def run_agent(svc, demand_id: str, agent: str, task: str, card_id: str | None = None, cwd: str | None = None,
              runner=subprocess.run, timeout: int = 1800, consult: bool = False, window: bool = False,
              *, auto_session_id=None, session_secret=None) -> dict:
    if agent not in profiles.AGENTS:
        raise ValueError(f"unknown agent {agent}")
    svc.check_turn(demand_id, agent, card_id, consult=consult)  # raises Refused (exit 3) before any session starts
    if consult:
        task = ("CONSULTATION (read-only): answer with nusm_post(kind='consult'). Do not change files, cards, "
                "documents or scope.\n" + task)
    if cwd is None:
        row = svc.store.conn.execute("SELECT p.root FROM demands d JOIN projects p ON p.id=d.project_id WHERE d.id=?",
                                     (demand_id,)).fetchone()
        cwd = row[0] if row and Path(row[0]).is_dir() else None
    prompt = build_prompt(svc, demand_id, agent, task, card_id)
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write(prompt)
        qfile = f.name
    env = dict(os.environ, NUSM_AGENT=agent, NUSM_DEMAND=demand_id)
    attempts = []
    try:
        if auto_session_id is not None:
            env["NUSM_AUTO_SESSION_ID"] = auto_session_id
        for provider in PROVIDERS:
            cmd = [*HEADLESS_COMMAND, "-p", profiles.profile_name(agent), "chat", "-Q", "--query-file", qfile,
                   "--provider", provider, "--source", "cli", "--accept-hooks", "--ignore-rules",
                   "-t", TOOLSETS[agent], "--max-turns", "80"]
            model = model_for(agent, provider)
            if model:
                cmd += ["-m", model]
            if session_secret is not None:
                # Private pipe to this child only: never argv, shared environment or persisted data.
                r = runner(cmd, input=session_secret, text=True, env=env, cwd=cwd, timeout=timeout,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_window_flags(window))
                return {'ok': r.returncode == 0}
            r = runner(cmd, capture_output=True, text=True, env=env, cwd=cwd, timeout=timeout,
                       encoding="utf-8", errors="replace", **_window_flags(window))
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
