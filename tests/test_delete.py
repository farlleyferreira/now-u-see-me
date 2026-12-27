"""Tests for the nusm_delete MCP tool and Service.delete."""
import json
import unittest

from nowuseeme import mcp_server
from nowuseeme.app import open_service
from nowuseeme.service import Refused
from tests.support import TempHome


def _lean_demand(svc, root):
    """Create a minimal lean demand that reached ready_for_merge."""
    pid = svc.register_project("demo", str(root))
    did = svc.open_demand(pid, "Fix button label", "product-agent")
    svc.set_track(did, "lean", "product-agent", "small text change", set())
    svc.save_document(did, "summary", "# Summary\nSign in.", "product-agent")
    svc.advance_phase(did, "product-agent")
    svc.save_document(did, "summary", "# Summary\nSign in.", "product-agent")
    mid = svc.record_operator_message("sim, aprovado", "s1", did)
    svc.decide(did, "summary", "approved", "operator", mid)
    return did


class ServiceDeleteTest(TempHome):
    def setUp(self):
        super().setUp()
        self.svc = open_service()

    def tearDown(self):
        self.svc.store.close()
        super().tearDown()

    def _order(self, text="apagar tudo"):
        return self.svc.record_operator_message(text, "s_order")

    def test_delete_demand_ok(self):
        did = _lean_demand(self.svc, self.home)
        order_id = self._order()
        n = self.svc.delete({"demand_id": did}, "manager-agent", order_id)
        self.assertGreater(n, 0)
        # demand is gone
        self.assertIsNone(self.svc.store.conn.execute("SELECT 1 FROM demands WHERE id=?", (did,)).fetchone())
        # deletion row recorded
        row = self.svc.store.conn.execute("SELECT executed_by, ordered_by_message FROM deletions").fetchone()
        self.assertEqual(dict(row), {"executed_by": "manager-agent", "ordered_by_message": order_id})

    def test_delete_refused_if_not_manager(self):
        did = _lean_demand(self.svc, self.home)
        order_id = self._order()
        with self.assertRaises(Refused) as cm:
            self.svc.delete({"demand_id": did}, "developer-agent", order_id)
        self.assertEqual(cm.exception.code, "not_manager")

    def test_delete_refused_without_operator_order(self):
        did = _lean_demand(self.svc, self.home)
        # no order_message_id at all
        with self.assertRaises(Refused) as cm:
            self.svc.delete({"demand_id": did}, "manager-agent", None)
        self.assertEqual(cm.exception.code, "no_operator_order")

    def test_delete_refused_if_order_is_not_operator_message(self):
        did = _lean_demand(self.svc, self.home)
        # post a system message (not operator kind)
        sys_mid = self.svc.post(did, "product-agent", "some system note", kind="system")
        with self.assertRaises(Refused) as cm:
            self.svc.delete({"demand_id": did}, "manager-agent", sys_mid)
        self.assertEqual(cm.exception.code, "no_operator_order")

    def test_delete_refused_for_unknown_demand(self):
        order_id = self._order()
        with self.assertRaises(Refused) as cm:
            self.svc.delete({"demand_id": "dem_doesnotexist"}, "manager-agent", order_id)
        self.assertEqual(cm.exception.code, "unknown_demand")

    def test_delete_refused_for_bad_scope(self):
        order_id = self._order()
        with self.assertRaises(Refused) as cm:
            self.svc.delete({}, "manager-agent", order_id)
        self.assertEqual(cm.exception.code, "bad_scope")

    def test_same_order_message_reusable_across_demands(self):
        """The same operator order can authorise deletion of multiple demands."""
        did1 = _lean_demand(self.svc, self.home)
        did2 = _lean_demand(self.svc, self.home)
        order_id = self._order()
        self.svc.delete({"demand_id": did1}, "manager-agent", order_id)
        self.svc.delete({"demand_id": did2}, "manager-agent", order_id)
        rows = self.svc.store.conn.execute("SELECT count(*) FROM deletions").fetchone()[0]
        self.assertEqual(rows, 2)


class McpDeleteTest(TempHome):
    def setUp(self):
        super().setUp()
        self.svc = open_service()
        self.n = 0

    def tearDown(self):
        self.svc.store.close()
        super().tearDown()

    def tool(self, name, **args):
        self.n += 1
        res = mcp_server.handle(self.svc, {"jsonrpc": "2.0", "id": self.n,
                                           "method": "tools/call",
                                           "params": {"name": name, "arguments": args}})
        text = res["content"][0]["text"]
        return (json.loads(text) if not res.get("isError") else None), res

    def test_nusm_delete_in_tools_list(self):
        self.n += 1
        names = {t["name"] for t in mcp_server.handle(self.svc, {"jsonrpc": "2.0", "id": self.n,
                                                                   "method": "tools/list"})["tools"]}
        self.assertIn("nusm_delete", names)

    def test_mcp_delete_ok(self):
        pid = self.svc.register_project("demo", str(self.home))
        did = self.svc.open_demand(pid, "Remove old data", "product-agent")
        order_id = self.svc.record_operator_message("apagar tudo", "s_mcp")
        out, raw = self.tool("nusm_delete", demand_id=did, actor="manager-agent", order_message_id=order_id)
        self.assertFalse(raw.get("isError"), raw["content"][0]["text"])
        self.assertIn("deleted_rows", out)
        self.assertGreater(out["deleted_rows"], 0)

    def test_mcp_delete_refused_if_not_manager(self):
        pid = self.svc.register_project("demo", str(self.home))
        did = self.svc.open_demand(pid, "Remove old data", "product-agent")
        order_id = self.svc.record_operator_message("apagar", "s_mcp2")
        out, raw = self.tool("nusm_delete", demand_id=did, actor="developer-agent", order_message_id=order_id)
        self.assertIsNone(out)
        self.assertIn("REFUSED(not_manager)", raw["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
