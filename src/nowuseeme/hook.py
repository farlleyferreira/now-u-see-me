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

from . import paths, profiles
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
    # Running the launcher is the kit's own control plane — not a data-dir write.
    # Strip all variants of the launcher path before checking so that `run-agent`
    # commands (which mention the launcher by its full path) are not blocked.
    _lp = paths.data_dir() / "bin" / "nusm_launch.py"
    for _lv in {str(_lp), _lp.as_posix(), str(_lp).lower(), _lp.as_posix().lower()}:
        if _lv:
            low = re.sub(re.escape(_lv), "", low, flags=re.IGNORECASE)
    return any(v and (v in low or v in low.lower()) for v in variants)


def decide_tool(tool: str | None, args, cwd: str | None, agent: str, git_branch=current_branch) -> dict | None:
    """Policy for one tool call, computed without touching the database.

    agent == "operator" is the operator's own (host) session: their terminal and files are theirs; only the kit's
    MCP tools are restricted (the host relays, it never acts as an agent).
    """
    if not isinstance(args, dict):
        args = {"raw": str(args)}
    tool = tool or ""
    prefix = next((p for p in AGENT_TOOLS_PREFIXES if tool.startswith(p)), None)
    if agent != "operator":
        guard = _infra_guard(tool, args, cwd, agent, prefix)
        if guard:
            return guard
        if tool in ("terminal", "execute_code", "process", "shell"):
            text = "\n".join(str(args.get(k, "")) for k in ("command", "code", "cmd", "raw"))
            return decide_terminal(text, cwd, git_branch)
        if tool in ("write_file", "patch", "edit_file", "delete_file"):
            if _touches_data_dir(str(args.get("path", ""))):
                return {"action": _BLOCK, "message": "Now U See Me: the kit's data folder is written only by the kit."}
            return None
    if prefix:
        name = tool[len(prefix):]
        declared = {f: args.get(f) for f in _ACTOR_FIELDS if args.get(f)}
        if agent == "operator":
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

# ---- infrastructure guard (agents only) -----------------------------------------------------------------
# Agents that hit friction have "fixed" the infrastructure on their own: test projects in the real database,
# a wrapper MCP server in %TEMP% wired into their own profile, a rewritten launcher. Instructions did not stop
# it, so the hook does: agents may not touch Hermes, the kit's launcher/data, or files outside their project.
_INFRA_MSG = ("Now U See Me: agents do not change the kit's or the runtime's installation "
              "(Hermes config/profiles, the launcher, the kit's data, files outside the project). "
              "Report the problem in your handoff; the operator fixes infrastructure.")
_HOST_ONLY_MCP = {"nusm_register_project", "nusm_open_demand"}
# Kit CLI subcommands an agent may run (read-only or sandboxed); everything else is the operator's.
AGENT_CLI = {"status", "report", "doctor", "export", "export-history", "secret-scan", "sandbox", "health",
             "export-agents-md", "notify-list", "--version", "--help", "-h"}
_HERMES_FILES = re.compile(r"(?i)hermes[\\/]+(?:[^\s\\/'\"]+[\\/]+)*?(?:config\.ya?ml|\.env|auth\.json|SOUL\.md|"
                           r"mcp[_-]?servers|shell-hooks-allowlist\.json)")
_PY = re.compile(r"(?i)^(?:.*[\\/])?(?:python(?:\d+(?:\.\d+)?)?|py|pythonw|uv|uvx)(?:\.exe)?$")
_WRITE_TOOLS = ("write_file", "patch", "edit_file", "delete_file")
_SHELL_TOOLS = ("terminal", "execute_code", "process", "shell")


def _is_launcher(tok: str) -> bool:
    base = re.split(r"[\\/]", tok)[-1].lower()
    return base in ("nusm_launch.py", "now-u-see-me", "now-u-see-me.exe", "nusm", "nusm.exe")


def _scratch_ok(p: Path) -> bool:
    """Hermes gives every session a scratch folder (…/hermes/[profiles/<p>/]cache/scratch); probes may live there."""
    parts = [x.lower() for x in p.parts]
    try:
        h = parts.index("hermes")
        c = parts.index("cache", h)
        s = parts.index("scratch", c)
    except ValueError:
        return False
    return s == c + 1


_WIN_ABS = re.compile(r"^[A-Za-z]:[\\/]|^\\\\")


def _write_violation(path: str, cwd: str | None) -> bool:
    if not path:
        return False
    if _touches_data_dir_raw(path) or _HERMES_FILES.search(path):
        return True
    if os.name != "nt" and _WIN_ABS.match(path):
        # A Windows absolute path is not inside a POSIX project: same rule as any other outside path.
        return not _scratch_ok(Path(path))
    if not cwd:
        return False
    try:
        base = Path(cwd).resolve()
        p = Path(os.path.expanduser(path))
        p = (p if p.is_absolute() else base / p).resolve()
    except (OSError, ValueError):
        return True
    try:
        p.relative_to(base)
        return False
    except ValueError:
        return not _scratch_ok(p)


def _touches_data_dir_raw(text: str) -> bool:
    """Like _touches_data_dir but the launcher is *not* exempt: nobody but the kit writes it."""
    d = paths.data_dir()
    low = text.replace("\\\\", "\\").lower()
    return any(v and v.lower() in low for v in {str(d), d.as_posix()})


_LAUNCH_RUN = re.compile(r"""(?ix)(?:^|[\s;&|(])(?:"[^"]*?(?:python[\d.]*|py|pythonw)(?:\.exe)?"|\S*?(?:python[\d.]*|py|pythonw)(?:\.exe)?)
                         \s+["']?[^"'\s]*nusm_launch\.py["']?""")


def _shell_violation(text: str, agent: str, tool: str) -> str | None:
    if _HERMES_FILES.search(text):
        return _INFRA_MSG
    if tool == "execute_code" and ("nusm_launch" in text.lower() or _touches_data_dir_raw(text)):
        return _INFRA_MSG  # agents reach the kit through its MCP tools, not by scripting it
    if "nusm_launch" in _LAUNCH_RUN.sub(" ", text).lower():
        return _INFRA_MSG  # the launcher is mentioned without being executed: a write, a copy, an edit
    toks = _tokens(text)
    for i, t in enumerate(toks):
        base = re.split(r"[\\/]", t)[-1].lower()
        if base in ("hermes", "hermes.exe"):
            return _INFRA_MSG
        if not _is_launcher(t):
            continue
        if tool == "execute_code":
            return _INFRA_MSG  # agents reach the kit through its MCP tools, not by scripting the launcher
        if base == "nusm_launch.py" and not (i > 0 and _PY.match(toks[i - 1])):
            return _INFRA_MSG  # mentioned but not executed: a write, a copy, an edit
        rest = []
        for a in toks[i + 1:]:
            if a in _SEPARATORS:
                break
            rest.append(a)
        sub = next((a for a in rest if not a.startswith("-") or a in ("--version", "--help", "-h")), None)
        if sub not in AGENT_CLI:
            return (f"Now U See Me: `{sub}` is the operator's command; agents use the kit's MCP tools "
                    f"(allowed here: {', '.join(sorted(AGENT_CLI))}).")
        for j, a in enumerate(rest):
            val = a.split("=", 1)[1] if a.startswith("--actor=") else (rest[j + 1] if a == "--actor" and
                                                                        j + 1 < len(rest) else None)
            if val is not None and val != agent:
                return f"Now U See Me: you are {agent}; you cannot act as {val}."
    return None


def _infra_guard(tool: str, args: dict, cwd: str | None, agent: str, prefix: str | None) -> dict | None:
    if prefix and tool[len(prefix):] in _HOST_ONLY_MCP:
        return {"action": _BLOCK, "message": "Now U See Me: only the operator's session registers projects and "
                                             "opens demands. Verify with the test suite or `now-u-see-me sandbox`."}
    if tool in _WRITE_TOOLS:
        paths_ = [str(args.get(k, "")) for k in ("path", "file_path", "target") if args.get(k)]
        if any(_write_violation(p, cwd) for p in paths_):
            return {"action": _BLOCK, "message": _INFRA_MSG}
    if tool in _SHELL_TOOLS:
        text = "\n".join(str(args.get(k, "")) for k in ("command", "code", "cmd", "raw"))
        msg = _shell_violation(text, agent, tool)
        if msg:
            return {"action": _BLOCK, "message": msg}
    return None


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


def agent_of(payload: dict) -> str | None:
    """The agent a hook payload belongs to, from the runtime profile that fired it (a prompt cannot forge it)."""
    return profiles.agent_for_profile(payload.get("profile"))


def _identity(service, session, event, extra, by_profile):
    """Agent sessions are known by their profile (or, for runtimes that report no profile, by the header run-agent
    writes at the top of the first prompt). The demand always comes from that header."""
    row = None
    if session:
        row = service.store.conn.execute("SELECT agent, demand_id FROM sessions WHERE session_id=?",
                                         (session,)).fetchone()
    if row and row[0] != "host" and (by_profile is None or row[0] == by_profile):
        return row[0], row[1]
    if event == "pre_llm_call" and extra.get("user_message") and session:
        m = _HEADER.match(str(extra["user_message"]))
        if m:
            agent = by_profile or m.group("agent")
            card = None if m.group("card") == "-" else m.group("card")
            service.bind_session(session, agent, m.group("demand"), card)
            return agent, m.group("demand")
    if by_profile:
        return by_profile, None
    return "operator", None


_NOTICE = re.compile(r"^\s*\[(IMPORTANT|INTERNAL|ASYNC|SYSTEM|CONTEXT|STILL IN PROGRESS|OUT-OF-BAND)\b")


def _is_runtime_notice(text: str) -> bool:
    """Runtimes inject their own notices as user turns (background results, compaction notes): not the operator."""
    return bool(_NOTICE.match(text or ""))


def _handle_host(payload, service) -> dict | None:
    """The operator's own session. Silent unless it works on a demand: nothing is recorded for unrelated chats."""
    event = payload.get("hook_event_name") or ""
    tool = payload.get("tool_name") or ""
    args = payload.get("tool_input") or {}
    session = payload.get("session_id")
    extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else {}
    if event == "pre_tool_call":
        if tool in ("terminal", "execute_code", "process", "shell"):
            # the host relays for the team; once it works on a demand, git rules apply here too
            try:
                bound = session and service.store.conn.execute(
                    "SELECT 1 FROM sessions WHERE session_id=? AND agent='host'", (session,)).fetchone()
                if not bound:
                    return None
                a = args if isinstance(args, dict) else {"raw": str(args)}
                text = "\n".join(str(a.get(k, "")) for k in ("command", "code", "cmd", "raw"))
                verdict = decide_terminal(text, payload.get("cwd"))
                if (verdict is None or verdict["action"] != _BLOCK) and any(
                        s in ("merge", "commit", "rebase", "cherry-pick", "reset", "am")
                        for s, *_ in _git_invocations(text)):
                    verdict = {"action": _BLOCK, "message": "Now U See Me: this session hosts the team and does not "
                               "change the repository; the agents work on the demand branch and the operator merges."}
                if verdict and verdict["action"] == _BLOCK:
                    verdict["message"] += " (Merging, pushing and PRs are done by the operator, outside the team.)"
                return verdict
            except Exception as exc:  # noqa: BLE001 - fail closed for shell tools in a bound host session
                return {"action": _BLOCK, "message": f"Now U See Me: policy check failed ({type(exc).__name__})."}
        if not any(tool.startswith(p) for p in AGENT_TOOLS_PREFIXES):
            return None
        try:
            decision = decide_tool(tool, args, payload.get("cwd"), "operator")
        except Exception as exc:  # noqa: BLE001 - fail closed
            return {"action": _BLOCK, "message": f"Now U See Me: policy check failed ({type(exc).__name__})."}
        if decision is None and session and isinstance(args, dict) and args.get("demand_id"):
            try:
                service.bind_host(session, str(args["demand_id"]))
            except Exception:  # noqa: BLE001
                pass
        return decision
    if event == "pre_llm_call" and session and extra.get("user_message"):
        try:
            row = service.store.conn.execute("SELECT demand_id FROM sessions WHERE session_id=? AND agent='host'",
                                             (session,)).fetchone()
            text = str(extra["user_message"])
            if row and not _is_runtime_notice(text):
                last = service.store.conn.execute(
                    "SELECT text FROM messages WHERE kind='operator' AND session_id IS ? ORDER BY id DESC LIMIT 1",
                    (session,)).fetchone()
                if not last or last[0] != mask(text.replace("\r\n", "\n")):  # fires on every model call of a turn
                    service.record_operator_message(text, session_id=session, demand_id=row[0])
        except Exception:  # noqa: BLE001
            pass
    return None


def handle(payload: dict, service, git_branch=current_branch) -> dict | None:
    event = payload.get("hook_event_name") or ""
    tool = payload.get("tool_name")
    extra = payload.get("extra") or {}
    if not isinstance(extra, dict):
        extra = {}
    session = payload.get("session_id")
    args = payload.get("tool_input") or {}
    cwd = payload.get("cwd")
    by_profile = agent_of(payload)

    # 1) identity. A known agent profile stays that agent even if the lookup fails.
    try:
        agent, demand = _identity(service, session, event, extra, by_profile)
    except Exception:  # noqa: BLE001
        agent, demand = (by_profile or "operator"), None
    if agent == "operator":
        return _handle_host(payload, service)

    # 2) policy first, no writes involved
    decision = None
    if event == "pre_tool_call":
        try:
            decision = decide_tool(tool, args, cwd, agent, git_branch)
        except Exception as exc:  # noqa: BLE001 - fail closed
            decision = {"action": _BLOCK, "message": f"Now U See Me: policy check failed ({type(exc).__name__})."}

    # 2b) work happens only during execution: block commits/merges by agents before that
    if event == "pre_tool_call" and (decision is None or decision["action"] != _BLOCK) and demand and \
            (tool or "") in ("terminal", "execute_code", "process", "shell") and isinstance(args, dict):
        try:
            text = "\n".join(str(args.get(k, "")) for k in ("command", "code", "cmd"))
            subs = {s for s, _a, _t, _al in _git_invocations(text)}
            if subs & {"commit", "merge", "cherry-pick", "am", "rebase", "revert"}:
                row = service.store.conn.execute("SELECT phase FROM demands WHERE id=?", (demand,)).fetchone()
                if row and row[0] not in ("execution", "validation"):
                    decision = {"action": _BLOCK, "message": f"Now U See Me: no commits before execution; the demand "
                                                             f"is in phase {row[0]} (a gate may need the operator)."}
        except Exception:  # noqa: BLE001
            pass

    # 3) journaling, best effort
    try:
        short = ({k: mask(str(v))[:300] for k, v in args.items()} if isinstance(args, dict)
                 else {"raw": mask(str(args))[:300]})
        detail: dict = {"args": short, "agent": agent}
        for k in ("duration_ms", "status"):
            if k in extra:
                detail[k] = str(extra[k])[:50] if k == "status" else extra[k]
        if decision:
            detail["decision"] = decision["action"]
        service.record_checkpoint(event, session_id=session, tool=tool, detail=detail)
        if event == "post_api_request" and _usage(extra.get("usage")) is not None:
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
