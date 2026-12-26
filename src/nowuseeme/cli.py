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
    sub.add_parser("hook", help="read a runtime hook payload (JSON) from stdin")
    sub.add_parser("mcp", help="serve the MCP server over stdio")
    sp = sub.add_parser("report")
    sp.add_argument("demand_id")
    sp.add_argument("--json", action="store_true")
    sp = sub.add_parser("export")
    sp.add_argument("demand_id")
    sp.add_argument("--root", required=True)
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
    sp = sub.add_parser("run-agent", help="run one agent on one task in a fresh window")
    sp.add_argument("agent")
    sp.add_argument("--demand", required=True)
    sp.add_argument("--task", required=True)
    sp.add_argument("--card")
    sp.add_argument("--cwd")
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


def _run(args) -> int:
    from .app import open_service
    if args.cmd == "doctor":
        checks = doctor.run()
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
        try:
            svc = open_service()
        except Exception:  # noqa: BLE001 - database unavailable: still enforce policy (as host, the strict side)
            if payload.get("hook_event_name") == "pre_tool_call":
                res = hook.decide_tool(payload.get("tool_name"), payload.get("tool_input") or {}, payload.get("cwd"),
                                       "operator")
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
        data = report.compute(svc.store, args.demand_id)
        _out(args, {"report": data}, report.render_markdown(data))
        return 0
    if args.cmd == "export":
        from pathlib import Path
        svc = open_service()
        for note in docs_export.scan_edits(svc.store, args.demand_id, Path(args.root), svc):
            print(note)
        for f in docs_export.export(svc.store, args.demand_id, Path(args.root)):
            print(f)
        return 0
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
    if args.cmd == "run-agent":
        from .adapters import hermes
        svc = open_service()
        res = hermes.run_agent(svc, args.demand, args.agent, args.task, args.card, args.cwd)
        _out(args, res, res["output"])
        return 0 if res["ok"] else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
