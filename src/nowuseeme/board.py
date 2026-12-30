"""Local board: follow every demand live (phases, cards, the agents' thread, documents, cost) and decide the
PRD/TRD/summary gates. Standard library only, bound to 127.0.0.1, protected by a session token and Origin/Host checks.

Every action goes through the same service rules as the chat: the board can never move a card to done or skip a gate.
"""
from __future__ import annotations

import getpass
import hashlib
import http.server
import json
import os
import re
import secrets
import socket
import sqlite3
import stat
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from importlib import resources
from pathlib import Path

from . import flow as flow_mod
from . import paths
from . import auto_session as auto_session_mod
from .service import Refused, Service
from .store import Store, new_id

DEFAULT_PORT = 8765
COOKIE = "nusm_board"


def get_operator_id() -> str:
    """Return the operator identifier from NUSM_OPERATOR env (default='default')."""
    return os.environ.get("NUSM_OPERATOR", "default") or "default"


def state_file(operator_id: str = "default") -> Path:
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in (operator_id or "default"))
    return paths.data_dir() / f"board-{safe}.json"


BOARD_TOKEN_MIGRATION_KEY = "board_token_migration"
BOARD_TOKEN_MIGRATION_VERSION = 1


def _icacls(args: list[str]):
    return subprocess.run(["icacls", *args], capture_output=True)


# Built-in principals that are not "another user": SYSTEM, Administrators and OWNER RIGHTS may keep an ACE
# (GitHub-hosted Windows runners inherit explicit ACEs for them on %TEMP%), everyone else denies the check.
_ACL_SYSTEM = {"nt authority\\system", "nt authority\\sistema", "builtin\\administrators", "builtin\\administradores",
               "owner rights"}


def _windows_acl_restricted(path: Path) -> bool:
    r = _icacls([str(path)])
    if r.returncode != 0:
        return False
    text = r.stdout.decode("mbcs", errors="replace")
    user = (os.environ.get("USERNAME") or getpass.getuser()).lower()
    # FINDING-L11: principals may contain spaces ("DOMAIN\John Smith"); parse one ACE per line after
    # dropping the path, and compare the account name exactly instead of by substring.
    body = text.replace(str(path), "", 1)
    principals = []
    for line in body.splitlines():
        m = re.match(r"\s*(.+?):((?:\([^)]*\))+)\s*$", line)
        if m:
            principals.append((m.group(1).strip(), m.group(2)))
    if not principals:
        return False
    found = False
    for principal, _ in principals:
        low = principal.lower()
        if low.rsplit("\\", 1)[-1] == user or low in _ACL_SYSTEM:
            found = True
        else:
            return False
    return found


def _restrict_windows_acl(path: Path, directory: bool) -> None:
    user = os.environ.get("USERNAME") or getpass.getuser()
    perm = f"{user}:(OI)(CI)F" if directory else f"{user}:(F)"
    r = _icacls([str(path), "/inheritance:r", "/grant:r", perm])
    if r.returncode != 0:
        raise OSError(f"could not restrict permissions on {path}")


def _ensure_private_dir(path: Path) -> None:
    """Create/tighten the dedicated directory itself (never recursively, never through symlinks)."""
    path = Path(path)
    try:
        st = path.lstat()
    except FileNotFoundError:
        if os.name == "posix":
            path.mkdir(parents=True, mode=0o700, exist_ok=True)
        else:
            path.mkdir(parents=True, exist_ok=True)
        st = path.lstat()
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise OSError(f"refusing non-directory or symlink path: {path}")
    if os.name == "posix":
        if st.st_uid != os.getuid():
            raise OSError(f"directory is not owned by current user: {path}")
        os.chmod(path, 0o700)
        st = path.lstat()
        if (st.st_mode & 0o777) != 0o700 or st.st_uid != os.getuid():
            raise OSError(f"directory permissions are not restricted: {path}")
    else:
        _restrict_windows_acl(path, directory=True)
        if not _windows_acl_restricted(path):
            raise OSError(f"directory ACL is not restricted: {path}")


def _restrict_private_file(path: Path) -> None:
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise OSError(f"refusing non-regular file or symlink: {path}")
    if os.name == "posix":
        if st.st_uid != os.getuid():
            raise OSError(f"file is not owned by current user: {path}")
        os.chmod(path, 0o600)
        st = os.lstat(path)
        if (st.st_mode & 0o777) != 0o600 or st.st_uid != os.getuid():
            raise OSError(f"file permissions are not restricted: {path}")
    else:
        _restrict_windows_acl(path, directory=False)
        if not _windows_acl_restricted(path):
            raise OSError(f"file ACL is not restricted: {path}")


def _state_file_secure(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return False
    if os.name == "posix":
        return st.st_uid == os.getuid() and (st.st_mode & 0o077) == 0 and (st.st_mode & 0o600) == 0o600
    return _windows_acl_restricted(path)


def _publish_state(sf: Path, state: dict) -> None:
    """Publish board state atomically, private from creation (0600 POSIX / user-only ACL Windows)."""
    sf = Path(sf)
    _ensure_private_dir(sf.parent)
    data = json.dumps(state).encode("utf-8")
    tmp = sf.parent / f".{sf.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
    open_mode = 0o600 if os.name == "posix" else 0o666
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), open_mode)
    try:
        _restrict_private_file(tmp)
        if os.name == "posix":
            st = os.fstat(fd)
            if (st.st_mode & 0o777) != 0o600:
                raise OSError("state temp file mode is not 0600")
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            view = view[n:]
        os.fsync(fd)
        os.close(fd)
        fd = -1
        if not _state_file_secure(tmp):
            raise OSError("state temp file is not private")
        os.replace(tmp, sf)
        if not _state_file_secure(sf):
            raise OSError("state file is not private after publish")
    except BaseException:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _read_state(sf: Path) -> dict:
    if not _state_file_secure(sf):
        raise ValueError(f"refusing unsecured board state file: {sf}")
    info = json.loads(Path(sf).read_text(encoding="utf-8"))
    if not isinstance(info, dict):
        raise ValueError("invalid board state")
    return info


def _token_is_digest(value: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{64}", value or ""))


def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _secure_backup(store: Store, backup_dir: Path) -> Path:
    _ensure_private_dir(backup_dir)
    target = backup_dir / (
        f"nowuseeme-pre-board-token-migration-{int(time.time() * 1000)}-{secrets.token_hex(4)}.db")
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if os.name == "posix" else 0o666)
    os.close(fd)
    try:
        _restrict_private_file(target)
        dst = sqlite3.connect(str(target))
        try:
            store.conn.backup(dst)
            if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("backup integrity check failed")
        finally:
            dst.close()
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


def migrate_board_tokens(store: Store, backup_dir: Path | None = None) -> bool:
    """Versioned, transactional migration of legacy plaintext board tokens to SHA-256 digests.

    Bare 64-hex values are treated as already-digested and preserved intact. An ambiguous legacy
    plaintext token in that shape is not hashed twice and can never authenticate over HTTP: the
    HTTP check only accepts the in-memory token, never a stored digest.
    """
    key = BOARD_TOKEN_MIGRATION_KEY
    row = store.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    current = int(row[0]) if row and str(row[0]).isdigit() else 0
    rows = store.conn.execute("SELECT session_id, token FROM board_sessions").fetchall()
    plaintext = [r for r in rows if r["token"] and not _token_is_digest(r["token"])]
    if not plaintext and current >= BOARD_TOKEN_MIGRATION_VERSION:
        return False
    if plaintext:
        _secure_backup(store, Path(backup_dir) if backup_dir is not None else paths.backups_dir())
    with store.write() as c:
        row = c.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        current = int(row[0]) if row and str(row[0]).isdigit() else 0
        changed = False
        for r in c.execute("SELECT session_id, token FROM board_sessions").fetchall():
            tok = r["token"]
            if tok and not _token_is_digest(tok):
                c.execute("UPDATE board_sessions SET token=? WHERE session_id=?",
                          (_token_digest(tok), r["session_id"]))
                changed = True
        if current < BOARD_TOKEN_MIGRATION_VERSION:
            c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                      (key, str(BOARD_TOKEN_MIGRATION_VERSION)))
            changed = True
        return changed


def _open_runtime_store() -> Store:
    store = Store(paths.db_path(), backup_dir=paths.backups_dir())
    try:
        migrate_board_tokens(store, paths.backups_dir())
    except BaseException:
        store.close()
        raise
    return store


# ---- read model ----------------------------------------------------------------------------------
def demands(store: Store) -> list:
    rows = store.conn.execute(
        "SELECT d.id, d.title, d.track, d.phase, d.status, d.created_at, p.name project, p.root, "
        "(SELECT count(*) FROM messages m WHERE m.demand_id=d.id) messages, "
        "(SELECT max(created_at) FROM messages m WHERE m.demand_id=d.id) last_activity "
        "FROM demands d JOIN projects p ON p.id=d.project_id ORDER BY d.created_at DESC").fetchall()
    columns = flow_mod.load().card_columns
    out = []
    for row in rows:
        d = dict(row)
        counts = {c: 0 for c in columns}
        # Match the kanban: every non-epic card is displayed in its column.
        for r in store.conn.execute(
                "SELECT column_name, count(*) n FROM cards WHERE demand_id=? AND level!='epic' "
                "GROUP BY column_name", (d["id"],)):
            counts[r["column_name"]] = r["n"]
        d["task_counts"] = counts
        out.append(d)
    return out


def pending_gate(store: Store, fl, d) -> dict | None:
    gate = fl.gate_for(d["phase"])
    late = False
    if not gate and d["status"] == "open":
        # A gate the demand passed without approval (added to the flow later) is offered for a late decision.
        try:
            gates = Service(store, fl).late_gates(d["id"])
        except Refused:
            gates = []
        if gates:
            gate, late = gates[0], True
    if not gate or d["status"] != "open":
        return None
    kind = fl.gate_documents[gate]  # human kinds only: prd, trd, summary (never *_agent mirrors)
    mirror_kind = kind + "_agent"
    mirror = store.conn.execute("SELECT 1 FROM documents WHERE demand_id=? AND kind=? LIMIT 1",
                                (d["id"], mirror_kind)).fetchone()
    mirror_available = mirror is not None
    doc = store.conn.execute("SELECT version, content, author, created_at FROM documents WHERE demand_id=? AND kind=? "
                             "ORDER BY version DESC LIMIT 1", (d["id"], kind)).fetchone()
    if doc is None:
        return {"gate": gate, "document": None, "human_missing": True,
                "agent_mirror_available": mirror_available, "only_mirror": mirror_available}
    dec = store.conn.execute("SELECT verdict, doc_version FROM decisions WHERE demand_id=? AND gate=? "
                             "ORDER BY created_at DESC LIMIT 1", (d["id"], gate)).fetchone()
    decided = dec is not None and dec["doc_version"] == doc["version"]
    return {"gate": gate, "document": dict(doc), "human_missing": False,
            "agent_mirror_available": mirror_available, "only_mirror": False, "late": late,
            "decided": decided, "verdict": dec["verdict"] if (decided and dec) else None}


def demand_detail(store: Store, fl, demand_id: str) -> dict:
    c = store.conn
    d = c.execute("SELECT d.*, p.name project, p.root FROM demands d JOIN projects p ON p.id=d.project_id "
                  "WHERE d.id=?", (demand_id,)).fetchone()
    if d is None:
        raise KeyError(demand_id)
    track = d["track"] or "standard"
    out = {"demand": dict(d), "phases": fl.phases(track), "track_known": bool(d["track"]),
           "columns": fl.card_columns, "agents": fl.agents}
    out["gate"] = pending_gate(store, fl, d)
    out["cards"] = [dict(r) for r in c.execute(
        "SELECT c.*, (SELECT count(*) FROM criteria k WHERE k.card_id=c.id) criteria_total, "
        "(SELECT count(*) FROM criteria k WHERE k.card_id=c.id AND k.status='verified') criteria_verified "
        "FROM cards c WHERE c.demand_id=? ORDER BY c.priority DESC, c.created_at", (demand_id,))]
    out["messages"] = [dict(r) for r in c.execute(
        "SELECT id, author, kind, text, mentions, created_at FROM messages WHERE demand_id=? ORDER BY id DESC LIMIT 400",
        (demand_id,))][::-1]
    out["documents"] = [dict(r) for r in c.execute(
        "SELECT kind, version, author, created_at, content FROM documents WHERE demand_id=? ORDER BY kind, version",
        (demand_id,))]
    out["decisions"] = [dict(r) for r in c.execute(
        "SELECT gate, verdict, condition, actor, by_proxy, doc_version, reason, created_at FROM decisions "
        "WHERE demand_id=? ORDER BY created_at", (demand_id,))]
    out["transitions"] = [dict(r) for r in c.execute(
        "SELECT card_id, from_state, to_state, actor, reason, created_at FROM transitions WHERE demand_id=? "
        "ORDER BY id DESC LIMIT 100", (demand_id,))]
    agents = {}
    for r in c.execute("SELECT agent, count(*) calls, sum(input_tokens) i, sum(output_tokens) o, sum(cache_read) cr, "
                       "max(created_at) last FROM runs WHERE demand_id=? GROUP BY agent", (demand_id,)):
        agents[r["agent"]] = {"calls": r["calls"], "input": r["i"], "output": r["o"], "cache_read": r["cr"],
                              "last": r["last"]}
    for r in c.execute("SELECT s.agent, max(k.created_at) last FROM sessions s JOIN checkpoints k "
                       "ON k.session_id=s.session_id WHERE s.demand_id=? AND s.agent!='host' GROUP BY s.agent",
                       (demand_id,)):
        a = agents.setdefault(r["agent"], {"calls": 0, "input": None, "output": None, "cache_read": None, "last": None})
        a["last"] = max(a["last"] or 0, r["last"] or 0)
    now = time.time()
    for a in agents.values():
        a["working"] = bool(a["last"] and now - a["last"] < 90)
    out["agent_activity"] = agents
    out["evidence"] = [dict(r) for r in c.execute(
        "SELECT id, card_id, kind, size, truncated, commit_sha, author, created_at FROM evidence WHERE demand_id=? "
        "ORDER BY created_at DESC LIMIT 100", (demand_id,))]
    return out


# Board-facing pt-BR display for gates/documents (technical identifiers stay in the API).
GATE_LABEL = {"prd": "PRD", "trd": "TRD", "summary": "Resumo", "plan_review": "Revisão do Plano"}

# Service refusals reachable from a board decision, translated at the HTTP boundary only.
REFUSAL_MESSAGES = {
    "unknown_demand": "demanda não encontrada",
    "wrong_phase": "a demanda não está no portão informado",
    "invalid": "dados inválidos para a decisão",
    "reason_missing": "explique o motivo da rejeição para o agente poder corrigir",
    "document_missing": "ainda não há documento neste portão para decidir",
    "not_operator": "somente o operador decide os portões",
    "message_used": "essa mensagem de operador já embasou outra decisão",
    "not_an_approval": "a mensagem do operador não diz que aprova; pergunte a ele explicitamente",
    "condition_missing": "aprovação com condição precisa do texto da condição",
    "conflict": "outra gravação chegou antes; recarregue e tente de novo",
    "busy": "banco ocupado; a gravação foi registrada no diário e será aplicada depois",
}


def refusal_message(exc: Refused) -> str:
    return REFUSAL_MESSAGES.get(exc.code, "a decisão foi recusada")


def decide(svc: Service, demand_id: str, gate: str, verdict: str, reason: str | None,
           operator_id: str = "default", auto_session: bool = True) -> str:
    """A board click is the operator's decision: it is recorded as an operator message, then decided on it.

    When *auto_session* is True and the verdict is an approval, mode-B auto-session is triggered
    in the background (best-effort; never rolls back the decision on failure).
    """
    if verdict not in ("approved", "rejected"):
        raise Refused("invalid", "o veredito deve ser aprovado ou rejeitado")
    reason_text = reason.strip() if isinstance(reason, str) else ("" if reason is None else str(reason).strip())
    if verdict == "rejected" and not reason_text:
        raise Refused("reason_missing", "explique o motivo da rejeição para o agente poder corrigir")
    d = svc._demand(demand_id)
    if gate not in svc.flow.gate_documents or (d["phase"] != _phase_of_gate(svc.flow, gate)
                                               and gate not in svc.late_gates(demand_id)):
        raise Refused("wrong_phase", f"a demanda está na fase {d['phase']}, não no portão {gate}")
    doc = svc.latest_document(demand_id, svc.flow.gate_documents[gate])
    if doc is None:
        raise Refused("document_missing", f"ainda não há documento de {GATE_LABEL.get(gate, gate)} para decidir")
    word = "Aprovado" if verdict == "approved" else "Rejeitado"
    text = f"{word} pelo painel: {GATE_LABEL.get(gate, gate)} v{doc['version']}." + (
        f" Motivo: {reason_text}" if reason_text else "")
    sid = f"board:{operator_id}" if operator_id and operator_id != "default" else "board"
    mid = svc.record_operator_message(text, session_id=sid, demand_id=demand_id)
    dec_id = svc.decide(demand_id, gate, verdict, "operator", message_id=mid, reason=reason_text or None)
    if auto_session:
        auto_session_mod.auto_dispatch_after_decision(
            svc.store, demand_id, gate, verdict)
    return dec_id


def _phase_of_gate(fl, gate):
    return next((p for p, g in fl.gates.items() if g == gate), None)


# ---- HTTP ----------------------------------------------------------------------------------------
class _Handler(http.server.BaseHTTPRequestHandler):
    server_version = "NowUSeeMeBoard/1"
    token = ""
    port = 0
    operator_id = "default"

    def log_message(self, format, *args):  # noqa: A002 - quiet
        pass

    def _allowed_host(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        return host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}")

    def _authed(self) -> bool:
        cookies = self.headers.get("Cookie") or ""
        jar = dict(p.strip().split("=", 1) for p in cookies.split(";") if "=" in p)
        supplied = jar.get(COOKIE) or self.headers.get("X-NUSM-Token") or ""
        return secrets.compare_digest(supplied, self.token)

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _open(self):
        store = _open_runtime_store()
        return store, Service(store, flow_mod.load())

    def do_GET(self):
        if not self._allowed_host():
            return self._send(403, {"error": "host inválido"})
        url = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(url.query)
        if url.path == "/":
            t = (q.get("t") or [""])[0]
            if t and secrets.compare_digest(t, self.token):
                # move the token into an HttpOnly cookie and drop it from the address bar
                return self._send(303, b"", "text/plain", {
                    "Set-Cookie": f"{COOKIE}={self.token}; HttpOnly; SameSite=Strict; Path=/", "Location": "/"})
            if not self._authed():
                return self._send(401, b"Abra o painel com o link impresso por `now-u-see-me board`.",
                                  "text/plain; charset=utf-8")
            page = resources.files("nowuseeme").joinpath("board.html").read_bytes()
            return self._send(200, page, "text/html; charset=utf-8")
        if not self._authed():
            return self._send(401, {"error": "não autorizado"})
        store = None
        try:
            store, _svc = self._open()
            fl = flow_mod.load()
            if url.path == "/api/ping":
                return self._send(200, {"ok": True})
            if url.path == "/api/demands":
                return self._send(200, {"demands": demands(store)})
            if url.path == "/api/sessions":
                rows = store.conn.execute(
                    "SELECT session_id, operator_id, port, pid, started_at FROM board_sessions "
                    "ORDER BY started_at DESC").fetchall()
                return self._send(200, {"sessions": [dict(r) for r in rows]})
            if url.path.startswith("/api/demand/"):
                did = urllib.parse.unquote(url.path[len("/api/demand/"):])
                try:
                    return self._send(200, demand_detail(store, fl, did))
                except KeyError:
                    return self._send(404, {"error": "demanda não encontrada"})
            return self._send(404, {"error": "não encontrado"})
        finally:
            if store:
                store.close()

    def do_POST(self):
        try:  # always drain the body first: rejecting early makes Windows abort the client's connection
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(min(n, 65536)) if n > 0 else b""
        except (ValueError, OSError):
            raw = b""
        if not self._allowed_host():
            return self._send(403, {"error": "host inválido"})
        origin = self.headers.get("Origin") or ""
        if origin not in (f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"):
            return self._send(403, {"error": "origem inválida"})
        if not self._authed():
            return self._send(401, {"error": "não autorizado"})
        if urllib.parse.urlparse(self.path).path != "/api/decide":
            return self._send(404, {"error": "não encontrado"})
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return self._send(400, {"error": "JSON inválido"})
        store = None
        try:
            store, svc = self._open()
            dec = decide(svc, str(body.get("demand_id")), str(body.get("gate")), str(body.get("verdict")),
                         body.get("reason"), self.operator_id)
            return self._send(200, {"decision_id": dec})
        except Refused as exc:
            return self._send(409, {"error": refusal_message(exc), "code": exc.code})
        finally:
            if store:
                store.close()


def make_server(port: int = DEFAULT_PORT, token: str | None = None, operator_id: str = "default"):
    token = token or secrets.token_urlsafe(24)
    try:
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    except OSError:
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)  # port taken: any free one
    real_port = srv.server_address[1]
    handler = type("Handler", (_Handler,), {"token": token, "port": real_port, "operator_id": operator_id})
    srv.RequestHandlerClass = handler
    return srv, real_port, token


def url_for(port: int, token: str) -> str:
    return f"http://127.0.0.1:{port}/?t={token}"


def serve_forever(port: int = DEFAULT_PORT, operator_id: str | None = None) -> None:
    operator_id = operator_id or get_operator_id()
    # Migrate legacy rows and take a private pre-migration backup before serving.
    _ensure_private_dir(paths.data_dir())
    pre = _open_runtime_store()
    pre.close()
    srv, real_port, token = make_server(port, operator_id=operator_id)
    sf = state_file(operator_id)
    state = {"port": real_port, "token": token, "pid": os.getpid(), "operator_id": operator_id}
    try:
        _publish_state(sf, state)
    except BaseException:
        srv.server_close()
        raise
    # Register in board_sessions table so GET /sessions can list all running boards.
    _db_register_session(operator_id, real_port, token)
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
        _db_unregister_session(real_port)


def _db_register_session(operator_id: str, port: int, token: str) -> None:
    try:
        store = _open_runtime_store()
        sid = new_id("brd")
        # H3: store sha256(token) so DB exposure does not leak usable tokens.
        token_hash = _token_digest(token)
        with store.write() as c:
            c.execute(
                "INSERT OR REPLACE INTO board_sessions(session_id, operator_id, port, token, pid, started_at) "
                "VALUES (?,?,?,?,?,?)",
                (sid, operator_id, port, token_hash, os.getpid(), time.time()))
        store.close()
    except Exception:  # noqa: BLE001 - best-effort registration
        pass


def _db_unregister_session(port: int) -> None:
    try:
        store = _open_runtime_store()
        with store.write() as c:
            c.execute("DELETE FROM board_sessions WHERE port=?", (port,))
        store.close()
    except Exception:  # noqa: BLE001 - best-effort cleanup
        pass


def _alive(info: dict) -> bool:
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{info['port']}/api/ping",
                                     headers={"X-NUSM-Token": info["token"]})
        with urllib.request.urlopen(req, timeout=2) as r:
            return r.status == 200
    except (OSError, KeyError, ValueError):
        return False


CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def _spawn_detached(cmd: list, env: dict, kw: dict, popen=None):
    """Start the board so it outlives whoever asked for it.

    On Windows, agents, MCP servers and terminal tools often run inside a job object that kills every process
    in it when the job closes; DETACHED_PROCESS alone does not leave the job, so the board died with the agent
    or MCP server that started it. Break away from the job when the job allows it; otherwise start normally.
    """
    popen = popen or subprocess.Popen  # looked up at call time: a test (or a runtime) can replace subprocess.Popen
    if os.name == "nt":
        try:
            return popen(cmd, env=env, **dict(kw, creationflags=kw.get("creationflags", 0) | CREATE_BREAKAWAY_FROM_JOB))
        except OSError:
            pass  # the job forbids breakaway: still start the board, it lives as long as the job does
    return popen(cmd, env=env, **kw)


def ensure(launcher_cmd: list | None = None, timeout: float = 15.0, operator_id: str | None = None) -> str:
    """Start the board in the background if it is not running; return its URL."""
    operator_id = operator_id or get_operator_id()
    sf = state_file(operator_id)
    if sf.exists():
        try:
            info = _read_state(sf)
            if _alive(info):
                return url_for(info["port"], info["token"])
        except (ValueError, OSError, KeyError):
            pass
        sf.unlink(missing_ok=True)
    cmd = launcher_cmd or [sys.executable, "-m", "nowuseeme", "board", "--serve"]
    kw: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED | NEW_GROUP | NO_WINDOW
    else:
        kw["start_new_session"] = True
    env = dict(os.environ, NUSM_HOME=str(paths.data_dir()), NUSM_OPERATOR=operator_id)
    src = str(Path(__file__).resolve().parents[1])
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    _spawn_detached(cmd, env, kw)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if sf.exists():
            try:
                info = _read_state(sf)
                if _alive(info):
                    return url_for(info["port"], info["token"])
            except (ValueError, OSError, KeyError):
                pass
        time.sleep(0.2)
    raise RuntimeError("o painel não iniciou; rode `now-u-see-me board --serve` para ver o motivo")


def stop(operator_id: str | None = None) -> bool:
    operator_id = operator_id or get_operator_id()
    sf = state_file(operator_id)
    if not sf.exists():
        return False
    try:
        info = _read_state(sf)
        pid = int(info["pid"])
    except (ValueError, KeyError, OSError):
        sf.unlink(missing_ok=True)
        return False
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        else:
            os.kill(pid, 15)
    except OSError:
        pass
    sf.unlink(missing_ok=True)
    return True


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
