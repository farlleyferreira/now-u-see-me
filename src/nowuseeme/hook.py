"""Runtime hook entry point (`now-u-see-me hook`).

Order matters: the policy decision is computed first, with no database access, so a broken journal or a
locked database can never turn a block into an allow. Journaling happens afterwards, best effort.
"""
from __future__ import annotations

import ast
import json
import os
import re
import shlex
import subprocess
from pathlib import Path

from . import paths
from .redact import mask

_PROTECTED = {"main", "master"}
_MUTATING = {"commit", "merge", "rebase", "reset", "cherry-pick", "revert", "am", "pull", "update-ref"}
_SEPARATORS = {";", "&&", "||", "|", "&", "(", ")", "{", "}", "`", "$(", "\n"}
AGENT_TOOLS_PREFIXES = ("mcp__nusm__", "mcp__nowuseeme__")
_ACTOR_FIELDS = ("actor", "author", "agent")
# MCP tools the operator's own (host) session may call; every other kit tool belongs to the agents.
HOST_TOOLS = {"nusm_register_project", "nusm_open_demand", "nusm_post", "nusm_read_thread", "nusm_decide",
              "nusm_export_documents", "nusm_report", "nusm_context"}


def current_branch(cwd: str | None) -> str | None:
    try:
        r = subprocess.run(["git", "-C", cwd or ".", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True,
                           text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _tokens(cmd: str, depth: int = 0) -> list:
    """Shell-ish tokens. Nested shells (`sh -c '...'`, `$( ... )`) are flattened by re-tokenizing quoted parts."""
    spaced = re.sub(r"(\$\(|&&|\|\||[;|&()`{}\n])", r" \1 ", cmd)
    try:
        toks = shlex.split(spaced, posix=os.name != "nt")
    except ValueError:
        toks = spaced.split()
    out = []
    for t in toks:
        t = t.strip("'\"")
        if depth < 4 and (" " in t or ";" in t) and not _is_git(t):
            inner = _tokens(t, depth + 1)
            out.extend(inner if inner != [t] else [t])  # a quoted script: inspect it too
        else:
            out.append(t)
    return out


def _is_git(tok: str) -> bool:
    base = re.split(r"[\\/]", tok)[-1].lower()
    return base in ("git", "git.exe")


def _git_invocations(cmd: str):
    """Yield (subcommand, args, -C dir, aliases_used) for every git call anywhere in the command."""
    toks = _tokens(cmd)
    for i, tok in enumerate(toks):
        if not _is_git(tok):
            continue
        j, target, alias = i + 1, None, False
        sub = None
        while j < len(toks) and toks[j] not in _SEPARATORS:
            a = toks[j]
            if a in ("-C", "--git-dir", "--work-tree", "-c", "--namespace") and j + 1 < len(toks):
                if a == "-C":
                    target = toks[j + 1]
                if a == "-c" and toks[j + 1].lower().startswith("alias."):
                    alias = True
                j += 2
                continue
            if a.startswith("--git-dir=") or a.startswith("--work-tree="):
                j += 1
                continue
            if a.startswith("-"):
                j += 1
                continue
            sub = a
            break
        args = []
        k = j + 1
        while sub and k < len(toks) and toks[k] not in _SEPARATORS:
            args.append(toks[k])
            k += 1
        yield sub, args, target, alias


def _resolve(target: str | None, cwd: str | None) -> str | None:
    if not target:
        return cwd
    p = Path(target)
    return str(p if p.is_absolute() else Path(cwd or ".") / p)


_BLOCK, _APPROVE = "block", "approve"


def decide_terminal(cmd: str, cwd: str | None, git_branch=current_branch) -> dict | None:
    """Return the strictest verdict found anywhere in the command: block > approve > None."""
    verdicts = []
    switches_to_protected = bool(re.search(r"\bgit(?:\.exe)?\b[^;&|\n]*\b(checkout|switch)\b[^;&|\n]*\b(main|master)\b",
                                           cmd))
    for sub, args, target, alias in _git_invocations(cmd):
        where = _resolve(target, cwd)
        if alias:
            verdicts.append((_BLOCK, "Now U See Me: git aliases are not allowed for agents."))
            continue
        if sub is None:
            continue
        if sub in ("push", "send-pack") or (sub == "subtree" and "push" in args):
            verdicts.append((_BLOCK, "Now U See Me: agents never push. The operator pushes."))
            continue
        if sub == "branch" and any(a in ("-f", "--force", "-D", "-M") for a in args) and \
                any(a in _PROTECTED for a in args):
            verdicts.append((_BLOCK, "Now U See Me: never move or delete main/master."))
            continue
        if sub == "fetch" and any(re.search(r":(refs/heads/)?(main|master)$", a) for a in args):
            verdicts.append((_BLOCK, "Now U See Me: never update main/master."))
            continue
        if sub == "update-ref" and any(re.search(r"(^|/)(main|master)$", a) for a in args):
            verdicts.append((_BLOCK, "Now U See Me: never update main/master."))
            continue
        if sub in ("checkout", "switch") and any(a in _PROTECTED for a in args):
            continue  # reading main is fine; mutating after the switch is caught below
        rewrite = sub in ("filter-branch", "rebase") or (sub == "reset" and "--hard" in args) or \
            (sub == "push" and "--force" in args)
        if sub in _MUTATING or rewrite:
            branch = git_branch(where)
            if switches_to_protected or branch in _PROTECTED:
                verdicts.append((_BLOCK, f"Now U See Me: never {sub} on main/master; work on the demand branch."))
            elif branch is None:
                verdicts.append((_APPROVE, f"git {sub}: could not determine the branch; the operator must approve."))
            elif rewrite:
                verdicts.append((_APPROVE, f"History rewrite (git {sub}) needs the operator's approval."))
    if _rm_outside(cmd, cwd):
        verdicts.append((_APPROVE, "Recursive delete outside the working tree needs the operator's approval."))
    if _touches_data_dir(cmd):
        verdicts.append((_BLOCK, "Now U See Me: the kit's data folder is written only by the kit."))
    for v in (_BLOCK, _APPROVE):
        for verdict, msg in verdicts:
            if verdict == v:
                return {"action": v, "message": msg}
    return None


def _rm_outside(cmd: str, cwd: str | None) -> bool:
    toks = _tokens(cmd)
    for i, t in enumerate(toks):
        if re.split(r"[\/]", t)[-1] not in ("rm", "rm.exe"):
            continue
        flags, targets = "", []
        for a in toks[i + 1:]:
            if a in _SEPARATORS:
                break
            if a.startswith("--"):
                flags += {"--recursive": "r", "--force": "f"}.get(a, "")
            elif a.startswith("-"):
                flags += a[1:]
            else:
                targets.append(a)
        if "r" not in flags.lower():
            continue
        for target in targets:
            if target.startswith("$") or not cwd:
                return True
            try:
                base = Path(cwd).resolve()
                p = Path(os.path.expanduser(target))
                (p if p.is_absolute() else base / p).resolve().relative_to(base)
            except (ValueError, OSError):
                return True
    return False


def _touches_data_dir(text: str) -> bool:
    d = str(paths.data_dir())
    variants = {d, d.replace("\\", "/"), d.lower(), d.replace("\\", "/").lower()}
    low = text.replace("\\\\", "\\")
    return any(v and (v in low or v in low.lower()) for v in variants)


def decide_tool(tool: str | None, args, cwd: str | None, agent: str, git_branch=current_branch) -> dict | None:
    """Policy for one tool call, computed without touching the database."""
    if not isinstance(args, dict):
        args = {"raw": str(args)}
    tool = tool or ""
    if tool in ("terminal", "execute_code", "process", "shell"):
        text = "\n".join(str(args.get(k, "")) for k in ("command", "code", "cmd", "raw"))
        return decide_terminal(text, cwd, git_branch)
    if tool in ("write_file", "patch", "edit_file", "delete_file"):
        if _touches_data_dir(str(args.get("path", ""))):
            return {"action": _BLOCK, "message": "Now U See Me: the kit's data folder is written only by the kit."}
        return None
    prefix = next((p for p in AGENT_TOOLS_PREFIXES if tool.startswith(p)), None)
    if prefix:
        name = tool[len(prefix):]
        declared = {f: args.get(f) for f in _ACTOR_FIELDS if args.get(f)}
        if agent == "operator":  # the host session: relay only, never act as an agent
            if name not in HOST_TOOLS:
                return {"action": _BLOCK, "message": f"Now U See Me: {name} is for the agents, not the host session."}
            bad = [v for v in declared.values() if v not in ("operator", "host")]
            if bad:
                return {"action": _BLOCK, "message": f"Now U See Me: the host session cannot act as {bad[0]}."}
            if name == "nusm_post" and args.get("author") not in (None, "host"):
                return {"action": _BLOCK, "message": "Now U See Me: the host posts as author=host."}
        else:
            if name == "nusm_decide":
                return {"action": _BLOCK, "message": "Now U See Me: agents never record gate decisions."}
            bad = [v for v in declared.values() if v != agent]
            if bad:
                return {"action": _BLOCK, "message": f"Now U See Me: you are {agent}; you cannot act as {bad[0]}."}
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
    """Agent sessions are bound by the header run-agent puts at the top of their first prompt.

    Runtime hooks run with a filtered environment, so identity cannot travel in env vars. A session with no
    binding is the operator's own (host) session.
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
    return "operator", None


def _host_demand(service, session):
    """The demand the operator's session is working on: the latest one it touched, else the latest open one."""
    row = service.store.conn.execute(
        "SELECT demand_id FROM messages WHERE session_id IS ? AND demand_id IS NOT NULL ORDER BY id DESC LIMIT 1",
        (session,)).fetchone()
    if row:
        return row[0]
    row = service.store.conn.execute("SELECT id FROM demands WHERE status='open' ORDER BY created_at DESC LIMIT 1").fetchone()
    return row[0] if row else None


def handle(payload: dict, service, git_branch=current_branch) -> dict | None:
    event = payload.get("hook_event_name") or ""
    tool = payload.get("tool_name")
    extra = payload.get("extra") or {}
    if not isinstance(extra, dict):
        extra = {}
    session = payload.get("session_id")
    args = payload.get("tool_input") or {}
    cwd = payload.get("cwd")

    # 1) identity (read-only lookup; a failure means "treat as operator": the stricter host rules apply)
    try:
        agent, demand = _identity(service, session, event, extra)
    except Exception:  # noqa: BLE001
        agent, demand = "operator", None

    # 2) policy first, no writes involved
    decision = None
    if event == "pre_tool_call":
        try:
            decision = decide_tool(tool, args, cwd, agent, git_branch)
        except Exception as exc:  # noqa: BLE001 - fail closed
            decision = {"action": _BLOCK, "message": f"Now U See Me: policy check failed ({type(exc).__name__})."}

    # 3) journaling, best effort
    try:
        short = ({k: mask(str(v))[:300] for k, v in args.items()} if isinstance(args, dict)
                 else {"raw": mask(str(args))[:300]})
        detail: dict = {"args": short}
        for k in ("duration_ms", "status"):
            if k in extra:
                detail[k] = str(extra[k])[:50] if k == "status" else extra[k]
        if decision:
            detail["decision"] = decision["action"]
        service.record_checkpoint(event, session_id=session, tool=tool, detail=detail)
        if event == "pre_llm_call" and extra.get("user_message") and agent == "operator":
            text = str(extra["user_message"])
            last = service.store.conn.execute(
                "SELECT text FROM messages WHERE kind='operator' AND session_id IS ? ORDER BY id DESC LIMIT 1",
                (session,)).fetchone()
            if not last or last[0] != mask(text.replace("\r\n", "\n")):  # fires on every model call of a turn
                service.record_operator_message(text, session_id=session, demand_id=_host_demand(service, session))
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
    except Exception:  # noqa: BLE001 - never let bookkeeping change the policy outcome
        pass
    return decision
