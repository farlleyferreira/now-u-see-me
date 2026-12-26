"""Runtime hook entry point (`now-u-see-me hook`): journal every event, enforce git rules by code."""
from __future__ import annotations

import ast
import json
import os
import re
import shlex
import subprocess
from pathlib import Path

from .redact import mask

_GIT = re.compile(r"(?:^|[;&|]\s*|\s)git(?:\.exe)?\b(?P<rest>[^;&|]*)")
_MUTATING_ON_MAIN = {"commit", "merge", "rebase", "reset", "cherry-pick", "revert", "am"}
_PROTECTED = {"main", "master"}


def current_branch(cwd: str | None) -> str | None:
    try:
        r = subprocess.run(["git", "-C", cwd or ".", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True,
                           text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _git_invocations(cmd: str):
    for m in _GIT.finditer(cmd):
        try:
            argv = shlex.split(m.group("rest"), posix=True)
        except ValueError:
            argv = m.group("rest").split()
        # skip global options like -C <dir>, -c k=v
        sub, target_dir, i = None, None, 0
        while i < len(argv):
            a = argv[i]
            if a in ("-C", "-c", "--git-dir", "--work-tree") and i + 1 < len(argv):
                if a == "-C":
                    target_dir = argv[i + 1]
                i += 2
                continue
            if a.startswith("-"):
                i += 1
                continue
            sub = a
            break
        yield sub, argv[i + 1:] if sub else [], target_dir


def _rm_outside(cmd: str, cwd: str | None) -> bool:
    for m in re.finditer(r"\brm\s+(-[a-zA-Z]*r[a-zA-Z]*f?|-[a-zA-Z]*f[a-zA-Z]*r)[a-zA-Z]*\s+(?P<target>\S+)", cmd):
        target = m.group("target").strip("'\"")
        if not cwd:
            return True
        try:
            Path(cwd, target).resolve().relative_to(Path(cwd).resolve())
        except ValueError:
            return True
    return False


def decide_terminal(cmd: str, cwd: str | None, git_branch=current_branch) -> dict | None:
    for sub, args, target_dir in _git_invocations(cmd):
        if sub is None:
            continue
        if sub == "push":
            return {"action": "block", "message": "Now U See Me: agents never push. The operator pushes."}
        if sub in ("filter-branch",) or (sub == "reset" and "--hard" in args) or sub == "rebase":
            branch = git_branch(target_dir or cwd)
            if branch in _PROTECTED:
                return {"action": "block", "message": f"Now U See Me: never rewrite or change {branch}."}
            return {"action": "approve", "message": f"History rewrite (git {sub}) needs the operator's approval."}
        if sub in _MUTATING_ON_MAIN:
            branch = git_branch(target_dir or cwd)
            if branch in _PROTECTED:
                return {"action": "block",
                        "message": f"Now U See Me: never {sub} on {branch}; work on the demand branch (nusm/...)."}
    if _rm_outside(cmd, cwd):
        return {"action": "approve", "message": "Recursive delete outside the working tree needs the operator's approval."}
    return None


_HEADER = re.compile(r"^demand_id: (?P<demand>\S+)\ncard_id: (?P<card>\S+)\nproject_root: .*\nyour_name: (?P<agent>[a-z-]+-agent)\n")


def _usage(u):
    """Runtimes may hand usage over as a dict or as its string form."""
    if isinstance(u, dict):
        return u
    if isinstance(u, str) and u.startswith("{"):
        try:
            v = ast.literal_eval(u)
        except (ValueError, SyntaxError):
            try:
                v = json.loads(u)
            except ValueError:
                return None
        return v if isinstance(v, dict) else None
    return None


def _identity(service, session, event, extra):
    """Agent sessions are bound by the header that run-agent puts at the top of their first prompt.

    Runtime hooks run with a filtered environment, so identity cannot travel in env vars. Anything
    without a binding is the operator's own session.
    """
    if session:
        row = service.store.conn.execute("SELECT agent, demand_id FROM sessions WHERE session_id=?",
                                         (session,)).fetchone()
        if row:
            return row[0], row[1]
    if event == "pre_llm_call" and extra.get("user_message"):
        m = _HEADER.match(str(extra["user_message"]))
        if m and session:
            card = None if m.group("card") == "-" else m.group("card")
            service.bind_session(session, m.group("agent"), m.group("demand"), card)
            return m.group("agent"), m.group("demand")
    return "operator", os.environ.get("NUSM_DEMAND") or None


def handle(payload: dict, service, git_branch=current_branch) -> dict | None:
    event = payload.get("hook_event_name") or ""
    tool = payload.get("tool_name")
    extra = payload.get("extra") or {}
    session = payload.get("session_id")
    args = payload.get("tool_input") or {}
    short = {k: (str(v)[:300]) for k, v in args.items()} if isinstance(args, dict) else {"raw": str(args)[:300]}
    detail: dict = {"args": short}
    if "duration_ms" in extra:
        detail["duration_ms"] = extra["duration_ms"]
    if "status" in extra:
        detail["status"] = str(extra["status"])[:50]
    service.record_checkpoint(event, session_id=session, tool=tool, detail=detail)

    agent, demand = _identity(service, session, event, extra)
    if event == "pre_llm_call" and extra.get("user_message") and agent == "operator":
        text = str(extra["user_message"])
        last = service.store.conn.execute(
            "SELECT text FROM messages WHERE kind='operator' AND session_id IS ? ORDER BY id DESC LIMIT 1",
            (session,)).fetchone()
        if not last or last[0] != mask(text):  # pre_llm_call fires on every model call of the same turn
            service.record_operator_message(text, session_id=session, demand_id=demand)
    elif event == "post_api_request" and _usage(extra.get("usage")) is not None:
        u = _usage(extra.get("usage")) or {}
        service.record_run(agent, demand_id=demand, session_id=session, provider=extra.get("provider"),
                           model=extra.get("model"), input_tokens=u.get("input_tokens"),
                           output_tokens=u.get("output_tokens"), cache_read=u.get("cache_read_tokens"),
                           cache_write=u.get("cache_write_tokens"),
                           duration_ms=int(float(extra.get("api_duration") or 0) * 1000) or None)
    elif event == "api_request_error":
        service.record_run(agent, status="operational_failure", demand_id=demand, session_id=session,
                           provider=extra.get("provider"), model=extra.get("model"))
    elif event == "pre_tool_call" and tool == "terminal":
        return decide_terminal(str(args.get("command", "")), payload.get("cwd"), git_branch)
    return None
