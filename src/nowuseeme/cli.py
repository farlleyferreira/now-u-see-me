"""`now-u-see-me` command line. Exit codes: 0 ok, 1 failure, 2 usage error, 3 refused by rule."""
from __future__ import annotations

import argparse
import json
import sys

from . import __version__, backup, doctor, docs_export, paths, report, uninstall

SCHEMA_VERSION = 1


def _out(args, data, text):
    if getattr(args, "json", False):
        print(json.dumps({"schema_version": SCHEMA_VERSION, **data}, ensure_ascii=False, default=str))
    else:
        print(text)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="now-u-see-me", description="Now U See Me — nine AI agents, one thread.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("doctor", "status"):
        sp = sub.add_parser(name)
        sp.add_argument("--json", action="store_true")
    sub._name_parser_map["doctor"].add_argument("--fix", action="store_true",
                                                help="attempt safe fixes for failed fixable checks")
    sub.add_parser("hook", help="read a runtime hook payload (JSON) from stdin")
    sub.add_parser("mcp", help="serve the MCP server over stdio")
    sp = sub.add_parser("report")
    sp.add_argument("demand_id", nargs="?")
    fmt = sp.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true")
    fmt.add_argument("--html", action="store_true", help="print the report as a standalone pt-BR HTML page")
    sp.add_argument("--kit-history", dest="kit_history", action="store_true",
                    help="exibe apenas os ciclos do próprio kit (demands.is_kit_cycle=1) — autoauditoria")
    sp = sub.add_parser("export")
    sp.add_argument("demand_id")
    sp.add_argument("--root", required=True)
    sp = sub.add_parser("export-history", help="exporta os snapshots de ciclos para "
                                              "docs/now-u-see-me/history/<demand_id>/")
    sp.add_argument("--demand", help="exporta apenas o ciclo desta demanda")
    sp.add_argument("--json", action="store_true")
    sp = sub.add_parser("secret-scan", help="varre arquivo ou diretório em busca de segredos; "
                                            "a saída é sempre mascarada (nunca imprime o segredo) — "
                                            "exit 0 limpo, 1 achou")
    sp.add_argument("path", help="arquivo ou diretório a varrer")
    sp.add_argument("--json", action="store_true")
    sp = sub.add_parser("backup")
    sp.add_argument("--dest")
    sp.add_argument("--json", action="store_true")
    sp = sub.add_parser("restore")
    sp.add_argument("file")
    sp = sub.add_parser("uninstall")
    sp.add_argument("--yes", action="store_true")
    sp.add_argument("--json", action="store_true")
    sp = sub.add_parser("install", help="install the runtime adapter")
    sp.add_argument("runtime", choices=["hermes"])
    sp = sub.add_parser("board", help="open the local board (starts it in the background if needed)")
    sp.add_argument("--no-open", action="store_true", help="print the link without opening a browser")
    sp.add_argument("--serve", action="store_true", help="run the board server in the foreground")
    sp.add_argument("--stop", action="store_true")
    sp.add_argument("--port", type=int, default=8765)
    sp = sub.add_parser("run-agent", help="run one agent on one task in the background (no console window on Windows)")
    sp.add_argument("agent")
    sp.add_argument("--demand", required=True)
    sp.add_argument("--task", required=True)
    sp.add_argument("--card")
    sp.add_argument("--cwd")
    sp.add_argument("--consult", action="store_true", help="a read-only consultation (any agent, any phase)")
    sp.add_argument("--window", action="store_true",
                    help="forçar janela de console visível no Windows, para depuração")
    sp.add_argument("--json", action="store_true")
    sp = sub.add_parser("delete", help="delete a demand on a manager's execution of an operator order")
    sp.add_argument("demand_id")
    sp.add_argument("--order-message-id", type=int, required=True)
    sp.add_argument("--actor", default="manager-agent")
    sp.add_argument("--json", action="store_true")
    sp = sub.add_parser("restart-phase", help="roll back a demand to its previous phase (manager-agent only)")
    sp.add_argument("demand_id")
    sp.add_argument("--actor", default="manager-agent")
    sp.add_argument("--json", action="store_true")
    # --- operator card commands ---
    sp = sub.add_parser("card", help="operator card management (create/block/prioritize/move)")
    card_sub = sp.add_subparsers(dest="card_cmd", required=True)
    # create
    cs = card_sub.add_parser("create", help="create a new card")
    cs.add_argument("demand_id", help="demand the card belongs to")
    cs.add_argument("title", help="card title")
    cs.add_argument("--level", default="task", choices=["epic", "task", "subtask"],
                    help="card level (default: task)")
    cs.add_argument("--assignee", help="agent assignee")
    cs.add_argument("--complexity", choices=["low", "medium", "high"])
    cs.add_argument("--impact", choices=["low", "medium", "high"])
    cs.add_argument("--risk", choices=["low", "medium", "high"])
    cs.add_argument("--justification", help="non-blank justification (required for tasks)")
    cs.add_argument("--parent-id", dest="parent_id", help="parent epic/task id")
    cs.add_argument("--json", action="store_true")
    # block
    bs = card_sub.add_parser("block", help="flag a card as blocked")
    bs.add_argument("card_id", help="card to block")
    bs.add_argument("--reason", help="reason for the block")
    bs.add_argument("--json", action="store_true")
    # prioritize
    ps = card_sub.add_parser("prioritize", help="set card priority (higher = more urgent)")
    ps.add_argument("card_id", help="card to reprioritize")
    ps.add_argument("priority", type=int, help="priority value (integer; higher = more urgent)")
    ps.add_argument("--json", action="store_true")
    # move
    ms = card_sub.add_parser("move", help="move a card to a column (operator-allowed: planned->dev, validation->done)")
    ms.add_argument("card_id", help="card to move")
    ms.add_argument("to_column", help="destination column")
    ms.add_argument("--reason", help="reason for the move")
    ms.add_argument("--json", action="store_true")
    # audited stuck-card touch (#79)
    us = card_sub.add_parser("unlock", help="audited unlock of a blocked card")
    us.add_argument("card_id", help="blocked card to unlock")
    us.add_argument("--reason", help="reason for the unlock")
    us.add_argument("--actor", default="operator", help="operator or manager-agent")
    us.add_argument("--json", action="store_true")
    rs = card_sub.add_parser("retry", help="audited retry of a stuck card (returns post-dev cards to dev)")
    rs.add_argument("card_id", help="stuck card to retry")
    rs.add_argument("--reason", help="reason for the retry")
    rs.add_argument("--actor", default="operator", help="operator or manager-agent")
    rs.add_argument("--json", action="store_true")
    vs = card_sub.add_parser("verify", help="audited artifact verification for a stuck card")
    vs.add_argument("card_id", help="card to verify")
    vs.add_argument("--actor", default="operator", help="operator or manager-agent")
    vs.add_argument("--json", action="store_true")
    sp = sub.add_parser(
        "sandbox",
        help="run a command inside a fresh disposable NUSM_HOME (deleted after, even on error)",
    )
    sp.add_argument(
        "command",
        nargs=argparse.REMAINDER,
        help="command to run (after --); exit code of the command is forwarded",
    )
    sp = sub.add_parser("health", help="gerar health.html com saúde por iniciativa/membro/global")
    sp.add_argument("--root", required=True, help="raiz do projeto para escrita de docs/now-u-see-me/health.html")
    sp.add_argument("--project", dest="project_id", help="project_id — omitir para agregar todos os projetos")
    sp.add_argument("--json", action="store_true")
    sp = sub.add_parser("export-agents-md",
                         help="exportar contexto do projeto para o bloco nowuseeme em AGENTS.md")
    sp.add_argument("--root", required=True, help="raiz do projeto (onde está ou será criado o AGENTS.md)")
    sp.add_argument("--project", dest="project_id", required=True, help="project_id do projeto")
    sp.add_argument("--check", action="store_true",
                    help="verificar se o bloco está atualizado sem escrever (sai 1 se desatualizado)")
    sp.add_argument("--json", action="store_true")
    sp = sub.add_parser("notify", help="emitir lembretes locais para pendências com mais de 8h")
    sp.add_argument("--json", action="store_true")
    sp = sub.add_parser("notify-list", help="listar recibos de lembretes")
    sp.add_argument("--demand")
    sp.add_argument("--unacked-only", action="store_true")
    sp.add_argument("--json", action="store_true")
    sp = sub.add_parser("notify-ack", help="confirmar recebimento de um lembrete")
    sp.add_argument("notification_id")
    sp.add_argument("--json", action="store_true")
    return p


def main(argv=None) -> int:
    from .service import Refused
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:  # pipes on Windows default to the ANSI code page; the protocol and our texts are UTF-8
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code not in (0, None) else 0
    try:
        return _run(args)
    except Refused as exc:
        print(f"refused ({exc.code}): {exc.reason}", file=sys.stderr)
        return 3
    except Exception as exc:  # readable error, no stack trace
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


def _state_footer(svc, demand_id) -> str:
    """The database's view after a turn, so the host never reports more than what is recorded."""
    from . import context
    d = svc.store.conn.execute("SELECT track, phase, status FROM demands WHERE id=?", (demand_id,)).fetchone()
    cards = svc.store.conn.execute("SELECT column_name, count(*) FROM cards WHERE demand_id=? AND level!='epic' "
                                   "GROUP BY column_name", (demand_id,)).fetchall()
    gates = svc.gate_status(demand_id)
    g = ", ".join(f"{k}: {'approved' if v['approved'] else 'NOT approved'}" for k, v in gates.items()) or "none yet"
    c = ", ".join(f"{r[0]}={r[1]}" for r in cards) or "none"
    return (f"[demand state] phase={d['phase']} track={d['track'] or '-'} status={d['status']} | gates: {g} | "
            f"cards: {c}\n[next] {context.next_step(d['track'], d['phase'])}")


def _host_bound(payload) -> bool:
    """Read-only: is this operator session already working on a demand?"""
    import sqlite3
    db = paths.db_path()
    if not db.exists() or not payload.get("session_id"):
        return False
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=5)
        try:
            return con.execute("SELECT 1 FROM sessions WHERE session_id=? AND agent='host'",
                               (payload["session_id"],)).fetchone() is not None
        finally:
            con.close()
    except sqlite3.Error:
        return True  # unsure: take the full path


def _run(args) -> int:
    from .app import open_service
    from .service import Refused
    if args.cmd == "doctor":
        checks = doctor.run()
        if getattr(args, "fix", False):
            fix_results = doctor.fix(checks)
            # re-run checks after attempted fixes
            checks = doctor.run()
            fix_summary = "\n".join(fix_results) if fix_results else "nothing to fix"
            _out(args, {"checks": [c.__dict__ for c in checks], "fix_results": fix_results},
                 fix_summary + "\n" + doctor.render(checks))
        else:
            _out(args, {"checks": [c.__dict__ for c in checks]}, doctor.render(checks))
        return 0 if all(c.ok for c in checks) else 1
    if args.cmd == "status":
        svc = open_service()
        rows = svc.store.conn.execute("SELECT id, title, track, phase, status FROM demands ORDER BY created_at").fetchall()
        demands = [dict(r) for r in rows]
        _out(args, {"data_dir": str(paths.data_dir()), "demands": demands},
             "\n".join(f"{d['id']}  {d['status']:<16} {d['phase']:<16} {d['title']}" for d in demands) or "no demands")
        return 0
    if args.cmd == "hook":
        from . import hook
        try:
            payload = json.loads(sys.stdin.read() or "{}")
            if not isinstance(payload, dict):
                raise ValueError("payload is not an object")
        except ValueError:
            print(json.dumps({"action": "block", "message": "Now U See Me: unreadable hook payload."}))
            return 0
        if (paths.data_dir() / "hook-trace.on").exists():  # diagnostics: touch this file to trace hook payloads
            try:
                from .redact import mask_obj
                slim = {k: payload.get(k) for k in ("hook_event_name", "tool_name", "session_id", "profile", "cwd")}
                slim["tool_input"] = mask_obj(str(payload.get("tool_input"))[:300])
                with open(paths.data_dir() / "hook-trace.jsonl", "a", encoding="utf-8") as f:
                    f.write(json.dumps(slim, ensure_ascii=False) + "\n")
            except OSError:
                pass
        if hook.agent_of(payload) is None and payload.get("profile") is not None and not _host_bound(payload):
            # the operator's own session, not working on a demand: decide without opening (or writing) the database
            if payload.get("hook_event_name") == "pre_tool_call":
                res = hook.decide_tool(payload.get("tool_name"), payload.get("tool_input") or {}, payload.get("cwd"),
                                       "operator")
                if res:
                    print(json.dumps(res))
                    return 0
                if not str(payload.get("tool_name") or "").startswith(hook.AGENT_TOOLS_PREFIXES):
                    return 0  # shell tools in an unrelated session: the operator's own work
            else:
                return 0
        try:
            svc = open_service()
        except Exception:  # noqa: BLE001 - database unavailable: still enforce policy
            if payload.get("hook_event_name") == "pre_tool_call":
                res = hook.decide_tool(payload.get("tool_name"), payload.get("tool_input") or {}, payload.get("cwd"),
                                       hook.agent_of(payload) or "operator")
                if res:
                    print(json.dumps(res))
            return 0
        res = hook.handle(payload, svc)
        if res:
            print(json.dumps(res))
        return 0
    if args.cmd == "mcp":
        from . import mcp_server
        mcp_server.serve(open_service())
        return 0
    if args.cmd == "report":
        svc = open_service()
        if getattr(args, "kit_history", False):
            if args.html:
                print("error: --html não se aplica a --kit-history", file=sys.stderr)
                return 2
            if args.demand_id:
                drow = svc.store.conn.execute("SELECT is_kit_cycle FROM demands WHERE id=?",
                                              (args.demand_id,)).fetchone()
                if drow is None:
                    raise Refused("unknown_demand", f"no demand {args.demand_id}")
                if not drow[0]:
                    raise Refused("not_kit_cycle",
                                  f"demand {args.demand_id} is not a kit cycle (is_kit_cycle=0)")
            rows = report.kit_history(svc.store, args.demand_id)
            _out(args, {"kit_history": rows}, report.render_kit_history(rows))
            return 0
        if not args.demand_id:
            print("error: informe <demand_id> ou use --kit-history", file=sys.stderr)
            return 2
        data = report.compute(svc.store, args.demand_id)
        if args.html:
            print(report.render_html(data))
        else:
            _out(args, {"report": data}, report.render_markdown(data))
        return 0
    if args.cmd == "export-history":
        svc = open_service()
        if args.demand:
            svc._demand(args.demand)
        files = docs_export.export_history(svc.store, args.demand)
        _out(args, {"exported": [str(f) for f in files]},
             "\n".join(str(f) for f in files) if files else "no cycle snapshots found")
        return 0
    if args.cmd == "export":
        from pathlib import Path
        svc = open_service()
        for note in docs_export.scan_edits(svc.store, args.demand_id, Path(args.root), svc):
            print(note)
        for f in docs_export.export(svc.store, args.demand_id, Path(args.root)):
            print(f)
        return 0
    if args.cmd == "secret-scan":
        from . import security
        res = security.scan_path(args.path)
        findings = res["findings"]
        if not findings:
            text = f"Nenhum segredo encontrado em {res['scanned']} arquivo(s) de {args.path}."
        else:
            lines = [f"{len(findings)} possível(is) segredo(s) encontrado(s) em {args.path} (mascarados):"]
            for f in findings:
                lines.append(f"- [{f['severity']}] {f['pattern']} em {f['path']}:{f['line']}:{f['column']} "
                             f"(fingerprint {f['fingerprint']}): {f['redacted']}")
            text = "\n".join(lines)
        _out(args, res, text)
        return 0 if not findings else 1
    if args.cmd == "backup":
        from pathlib import Path
        open_service().store.close()
        p = backup.create(paths.db_path(), Path(args.dest) if args.dest else paths.backups_dir())
        _out(args, {"backup": str(p)}, str(p))
        return 0
    if args.cmd == "restore":
        from pathlib import Path
        safety = backup.restore(Path(args.file), paths.db_path(), paths.backups_dir())
        print(f"restored; previous state saved at {safety}")
        return 0
    if args.cmd == "uninstall":
        if not args.yes:
            info = uninstall.plan()
            _out(args, info, f"This removes the database {info['database']} ({info['database_bytes']} bytes) and the "
                             f"journal, keeps backups in {info['backups_kept']}, then runs: "
                             f"{' '.join(info['package_command'])}\nRe-run with --yes to confirm.")
            return 0
        info = uninstall.run(yes=True)
        _out(args, info, "uninstalled" if info.get("package_removed") else "data removed; package removal failed")
        return 0 if info.get("package_removed") else 1
    if args.cmd == "install":
        from .adapters import hermes
        for step in hermes.install():
            print(step)
        return 0
    if args.cmd == "board":
        from . import board
        if args.stop:
            print("board stopped" if board.stop() else "board was not running")
            return 0
        if args.serve:
            open_service().store.close()  # create/migrate the database before serving
            board.serve_forever(args.port)
            return 0
        from .adapters import hermes
        url = board.ensure([sys.executable, str(hermes.launcher_path()), "board", "--serve", "--port", str(args.port)]
                           if hermes.launcher_path().exists() else None)
        if not args.no_open:
            import webbrowser
            webbrowser.open(url)
        print(url)
        return 0
    if args.cmd == "run-agent":
        from .adapters import hermes
        svc = open_service()
        last = svc.store.conn.execute("SELECT coalesce(max(id), 0) FROM messages").fetchone()[0]
        res = hermes.run_agent(svc, args.demand, args.agent, args.task, args.card, args.cwd, consult=args.consult,
                               window=args.window)
        posted = [dict(r) for r in svc.store.conn.execute(
            "SELECT id, author, kind, text FROM messages WHERE id>? AND demand_id=? AND author!='operator' ORDER BY id",
            (last, args.demand))]
        res["posted"] = posted
        if posted:
            text = "\n\n".join(f"**{m['author']}** ({m['kind']}, message {m['id']}):\n{m['text']}" for m in posted)
        else:
            text = f"{args.agent} posted nothing to the thread. Its final output:\n{res['output']}"
        if not res["ok"]:
            text = f"run-agent FAILED ({res.get('provider')}):\n{res['output']}\n\n" + (text if posted else "")
        text += "\n\n" + _state_footer(svc, args.demand)
        _out(args, res, text)
        return 0 if res["ok"] else 1
    if args.cmd == "delete":
        svc = open_service()
        n = svc.delete({"demand_id": args.demand_id}, args.actor, args.order_message_id)
        _out(args, {"demand_id": args.demand_id, "deleted_rows": n},
             f"deleted demand {args.demand_id}: {n} rows removed")
        return 0
    if args.cmd == "restart-phase":
        svc = open_service()
        prev = svc.restart_phase(args.demand_id, args.actor)
        _out(args, {"demand_id": args.demand_id, "phase": prev},
             f"demand {args.demand_id} rolled back to phase {prev!r}")
        return 0
    if args.cmd == "card":
        svc = open_service()
        if args.card_cmd == "create":
            cid = svc.create_card(
                args.demand_id, args.level, args.title,
                parent_id=args.parent_id, assignee=args.assignee,
                complexity=args.complexity, impact=args.impact, risk=args.risk,
                justification=args.justification,
            )
            _out(args, {"card_id": cid}, f"card {cid} created")
            return 0
        if args.card_cmd == "block":
            svc.block_card(args.card_id, actor="operator", reason=args.reason)
            _out(args, {"card_id": args.card_id, "blocked": True}, f"card {args.card_id} blocked")
            return 0
        if args.card_cmd == "prioritize":
            svc.prioritize_card(args.card_id, args.priority, actor="operator")
            _out(args, {"card_id": args.card_id, "priority": args.priority},
                 f"card {args.card_id} priority set to {args.priority}")
            return 0
        if args.card_cmd == "move":
            svc.move_card(args.card_id, args.to_column, actor="operator", reason=args.reason)
            _out(args, {"card_id": args.card_id, "to_column": args.to_column},
                 f"card {args.card_id} moved to {args.to_column}")
            return 0
        if args.card_cmd == "unlock":
            aid = svc.unlock_card(args.card_id, actor=args.actor, reason=args.reason)
            _out(args, {"card_id": args.card_id, "blocked": False, "audit_id": aid},
                 f"card {args.card_id} unlocked (audit {aid})")
            return 0
        if args.card_cmd == "retry":
            out = svc.retry_card(args.card_id, actor=args.actor, reason=args.reason)
            _out(args, {"card_id": args.card_id, **out},
                 f"card {args.card_id} retried -> {out['to_column']} (audit {out['audit_id']})")
            return 0
        if args.card_cmd == "verify":
            out = svc.verify_card(args.card_id, actor=args.actor)
            _out(args, out,
                 f"card {args.card_id} healthy={out['healthy']} ({'; '.join(out['problems']) or 'ok'})")
            return 0
    if args.cmd == "sandbox":
        from .sandbox import run_in_sandbox
        cmd = [c for c in (args.command or []) if c != "--"]
        if not cmd:
            print("error: sandbox requires a command after --", file=sys.stderr)
            return 2
        return run_in_sandbox(cmd)
    if args.cmd in ("notify", "notify-list", "notify-ack"):
        from . import notify
        store = open_service().store
        try:
            if args.cmd == "notify":
                data = {"batches": notify.run_watchdog(store)}
            elif args.cmd == "notify-list":
                data = {"notifications": notify.list_notifications(store, args.demand, args.unacked_only)}
            else:
                notify.acknowledge(store, args.notification_id)
                data = {"acknowledged": args.notification_id}
            _out(args, data, json.dumps(data, indent=2, ensure_ascii=False))
        finally:
            store.close()
        return 0
    if args.cmd == "health":
        from pathlib import Path
        svc = open_service()
        files = docs_export.export_health(svc.store, Path(args.root), args.project_id)
        _out(args, {"written": [str(f) for f in files]},
             "\n".join(str(f) for f in files))
        return 0
    if args.cmd == "export-agents-md":
        from pathlib import Path
        svc = open_service()
        try:
            notes = docs_export.export_agents_md(svc.store, args.project_id, Path(args.root),
                                                  check=args.check)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        _out(args, {"notes": notes}, "\n".join(notes))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
