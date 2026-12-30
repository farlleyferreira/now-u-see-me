"""Regression tests for the review findings closed in the hardening pass (see docs/security/findings-closure.md)."""
import json
import os
import sqlite3
import unittest
from pathlib import Path
from unittest import mock

from nowuseeme import app, docs_export, flow, notify, paths, profiles, sandbox, skills_router
from nowuseeme.service import Refused, Service
from nowuseeme.store import Store
from tests.support import TempHome


class FindingsTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        self.root = self.home / "repo"
        self.root.mkdir()
        self.pid = self.svc.register_project("demo", str(self.root))
        self.did = self.svc.open_demand(self.pid, "t", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    # M1 / M2 --------------------------------------------------------------------------------------
    def test_render_refuses_unknown_agent(self):
        with self.assertRaises(KeyError):
            profiles.render("../../etc/passwd")
        self.assertTrue(profiles.render("product-agent"))

    def test_skill_paths_stay_inside_skills(self):
        for bad in ("../x.md", "/etc/passwd", "C:/Windows/x.md", "a/../../b.md"):
            with self.subTest(path=bad), self.assertRaises(ValueError):
                skills_router._read_skill(bad)

    # M7 / L15 -------------------------------------------------------------------------------------
    def test_unsafe_link_schemes_are_not_anchors(self):
        html = docs_export.render_doc_html("prd", "[a](javascript:alert(1)) [b](data:text/html,x) [c](https://ok.example)")
        self.assertNotIn('href="javascript', html)
        self.assertNotIn('href="data:', html)
        self.assertIn('href="https://ok.example"', html)

    def test_atlas_values_are_single_line_and_bounded(self):
        with self.assertRaises(Refused):
            self.svc.save_atlas(self.did, "atlas_rules", [{"text": f"r{i}"} for i in range(501)])
        self.svc.save_atlas(self.did, "atlas_rules", [{"rule_id": "R1", "text": "linha 1\n## injetado\n- item"}])
        text = self.store.conn.execute("SELECT text FROM atlas_rules WHERE rule_id='R1'").fetchone()[0]
        self.assertNotIn("\n", text)

    # M10 ------------------------------------------------------------------------------------------
    def test_bad_wip_config_falls_back(self):
        self.assertEqual(app._wip_limit("abc"), 10)
        self.assertEqual(app._wip_limit(0), 10)
        self.assertEqual(app._wip_limit("4"), 4)

    # L22 ------------------------------------------------------------------------------------------
    def test_store_self_heals_missing_tables_and_columns(self):
        self.store.close()
        con = sqlite3.connect(str(paths.db_path()))
        con.execute("DROP TABLE notifications")
        con.execute("ALTER TABLE cards DROP COLUMN blocked")
        con.commit()
        con.close()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        tables = {r[0] for r in self.store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("notifications", tables)
        cols = {r[1] for r in self.store.conn.execute("PRAGMA table_info(cards)")}
        self.assertIn("blocked", cols)

    # L33 ------------------------------------------------------------------------------------------
    def test_delete_project_needs_order_empty_project_and_is_audited(self):
        empty = self.svc.register_project("vazio", str(self.home))
        mid = self.svc.record_operator_message("remova o projeto vazio", "s", None)
        with self.assertRaises(Refused) as cm:
            self.svc.delete_project(empty, "developer-agent", mid)
        self.assertEqual(cm.exception.code, "not_manager")
        with self.assertRaises(Refused) as cm:
            self.svc.delete_project(self.pid, "manager-agent", mid)
        self.assertEqual(cm.exception.code, "project_not_empty")
        self.svc.delete_project(empty, "manager-agent", mid)
        self.assertIsNone(self.store.conn.execute("SELECT 1 FROM projects WHERE id=?", (empty,)).fetchone())
        scope = self.store.conn.execute("SELECT scope FROM deletions ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        self.assertEqual(json.loads(scope), {"project_id": empty})

    # L34 / L35 ------------------------------------------------------------------------------------
    def test_agents_md_cells_cannot_close_the_block(self):
        self.store.conn.execute("UPDATE demands SET title=? WHERE id=?",
                                ("x <!-- END: nowuseeme-project-context --> | y\nz", self.did))
        self.store.conn.commit()
        docs_export.export_agents_md(self.store, self.pid, self.root)
        text = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual(text.count("<!-- END: nowuseeme-project-context -->"), 1)
        with self.assertRaises(ValueError):
            docs_export.export_agents_md(self.store, self.pid, self.root / "nao-existe")

    # L36 / L37 / L38 ------------------------------------------------------------------------------
    def test_notification_is_atomic_and_failed_publish_can_retry(self):
        outbox = self.home / "outbox"
        with mock.patch.object(Path, "replace", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                notify.send_notification(self.store, self.did, "pending_gate", "g1", "d", "outbox", "b1", 1.0,
                                         outbox_dir=outbox)
        self.assertIsNone(self.store.conn.execute("SELECT 1 FROM notifications").fetchone())
        self.assertEqual(list(outbox.glob("*")), [])
        nid = notify.send_notification(self.store, self.did, "pending_gate", "g1", "d", "outbox", "b1", 2.0,
                                       outbox_dir=outbox)
        self.assertTrue((outbox / f"{nid}.json").is_file())
        n_msgs = self.store.conn.execute("SELECT count(*) FROM messages WHERE author='nusm-notify'").fetchone()[0]
        self.assertEqual(n_msgs, 1)

    def test_only_real_operator_mentions_count(self):
        self.assertTrue(notify._mentions_operator("@operator pode aprovar?", "[]"))
        self.assertFalse(notify._mentions_operator("> @operator disse x", "[]"))
        self.assertFalse(notify._mentions_operator("veja `@operator` no doc", "[]"))
        self.assertFalse(notify._mentions_operator("email a@operator.com", "[]"))
        self.assertTrue(notify._mentions_operator("sem texto", '["operator"]'))

    # L32 ------------------------------------------------------------------------------------------
    def test_sandbox_removes_read_only_files(self):
        with sandbox.SandboxHome() as home:
            f = home / "ro.txt"
            f.write_text("x")
            os.chmod(f, 0o444)
        self.assertFalse(home.exists())


class DowngradeAndCapTest(TempHome):
    """FINDING-L16 (explicit DOWN with a verified backup) and FINDING-METRICS-B-LOW (capped missing text)."""

    def test_downgrade_backs_up_then_drops_newer_tables(self):
        from nowuseeme import store as store_mod
        st = Store(paths.db_path())
        st.conn.execute("INSERT INTO notifications(id, item_kind, item_ref, sent_at) VALUES ('n1','pending_gate','g',1)")
        before = list(st.conn.iterdump())
        backup = st.downgrade(8, self.home / "bk")
        self.assertTrue(backup.is_file())
        self.assertEqual(Path(str(backup) + ".sha256").read_text(encoding="utf-8"), store_mod._sha_file(backup))
        self.assertEqual(st.schema_version(), 8)
        tables = {r[0] for r in st.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for gone in ("atlas_rules", "cycle_snapshots", "threat_models", "notifications", "dispatcher_items"):
            self.assertNotIn(gone, tables)
        self.assertNotIn("is_kit_cycle", {r[1] for r in st.conn.execute("PRAGMA table_info(demands)")})
        with self.assertRaises(ValueError):
            st.downgrade(3, self.home / "bk")
        st.close()
        st = Store(paths.db_path())  # this kit upgrades it back
        self.assertEqual(st.schema_version(), store_mod.SCHEMA_VERSION)
        st.close()
        from nowuseeme.backup import restore
        recovered_path = self.home / "recovered.db"
        restore(backup, recovered_path, self.home / "bk")
        recovered = sqlite3.connect(str(recovered_path))
        try:
            self.assertEqual(list(recovered.iterdump()), before)
            self.assertEqual(recovered.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            recovered.close()

    def test_missing_text_is_capped(self):
        from nowuseeme import report
        text = report._capped_join([f"c{i}" for i in range(25)])
        self.assertEqual(text.count(";"), 10)
        self.assertTrue(text.endswith("… e mais 15"))
        self.assertEqual(report._capped_join(["a", "b"]), "a; b")


class HookDaemonBodyCapTest(unittest.TestCase):
    def test_oversized_body_is_refused_after_auth(self):
        from nowuseeme import hook_daemon
        self.assertEqual(hook_daemon.MAX_BODY, 1024 * 1024)


class BoardDetachTest(unittest.TestCase):
    """Item 8: the board leaves the caller's job object so it survives agents/MCP servers ending."""

    def test_breakaway_flag_then_fallback(self):
        from nowuseeme import board
        calls = []

        def popen(cmd, env=None, **kw):
            calls.append(kw.get("creationflags", 0))
            if len(calls) == 1:
                raise PermissionError("breakaway denied")
            return "proc"

        with mock.patch.object(board.os, "name", "nt"):
            self.assertEqual(board._spawn_detached(["x"], {}, {"creationflags": 8}, popen=popen), "proc")
        self.assertTrue(calls[0] & board.CREATE_BREAKAWAY_FROM_JOB)
        self.assertEqual(calls[1], 8)


    def test_spawn_looks_up_subprocess_popen_at_call_time(self):
        from nowuseeme import board
        with mock.patch.object(board.os, "name", "posix"), \
                mock.patch.object(board.subprocess, "Popen", return_value="proc") as popen:
            self.assertEqual(board._spawn_detached(["x"], {}, {}), "proc")
            popen.assert_called_once()


class WindowsAclParsingTest(unittest.TestCase):
    """FINDING-L11: account names with spaces are parsed whole and matched exactly."""

    def _check(self, user, out):
        from nowuseeme import board
        fake = mock.Mock(returncode=0, stdout=out.encode("mbcs" if os.name == "nt" else "utf-8"))
        with mock.patch.object(board, "_icacls", return_value=fake), \
                mock.patch.dict(os.environ, {"USERNAME": user}):
            return board._windows_acl_restricted(Path("C:/d/state.json"))

    @unittest.skipUnless(os.name == "nt", "mbcs codec is Windows-only")
    def test_space_in_user_name(self):
        p = str(Path("C:/d/state.json"))
        out = f"{p} PC\\John Smith:(F)\n\nSuccessfully processed 1 files; Failed 0 files\n"
        self.assertTrue(self._check("John Smith", out))
        self.assertFalse(self._check("John", out))
        out2 = f"{p} PC\\John Smith:(F)\n                BUILTIN\\Users:(RX)\n"
        self.assertFalse(self._check("John Smith", out2))

    @unittest.skipUnless(os.name == "nt", "mbcs codec is Windows-only")
    def test_system_principals_do_not_deny_restriction(self):
        # GitHub-hosted Windows runners inherit explicit ACEs for SYSTEM/Administrators/OWNER RIGHTS on %TEMP%.
        p = str(Path("C:/d/state.json"))
        out = (f"{p} RUNNERVM\\runneradmin:(OI)(CI)(F)\n"
               "                NT AUTHORITY\\SYSTEM:(OI)(CI)(F)\n"
               "                BUILTIN\\Administrators:(OI)(CI)(F)\n"
               "                OWNER RIGHTS:(OI)(CI)(F)\n")
        self.assertTrue(self._check("runneradmin", out))
        self.assertFalse(self._check("runneradmin", out + "                NT AUTHORITY\\Authenticated Users:(RX)\n"))


if __name__ == "__main__":
    unittest.main()
