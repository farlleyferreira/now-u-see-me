import unittest

from nowuseeme import flow, paths, report
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


class ReportFunnelCostTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load(), proxy_mode=True)
        self.pid = self.svc.register_project("demo", str(self.home))
        self.did = self.svc.open_demand(self.pid, "Funil e custo", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    # ---- helpers ---------------------------------------------------------------------------
    def _task_card(self, title="task", assignee="developer-agent", created=None, complexity="low"):
        cid = self.svc.create_card(self.did, "task", title, assignee=assignee, complexity=complexity,
                                   impact="low", risk="low", justification="tests")
        if created is not None:
            self.store.conn.execute("UPDATE cards SET created_at=? WHERE id=?", (created, cid))
        return cid

    def _card_tr(self, card_id, from_state, to_state, ts, actor="developer-agent"):
        self.store.conn.execute(
            "INSERT INTO transitions(demand_id, card_id, from_state, to_state, actor, created_at) "
            "VALUES(?,?,?,?,?,?)", (self.did, card_id, from_state, to_state, actor, ts))

    def _dsp_item(self, item_id, card_id, status, created, updated, claimed=None):
        self.store.conn.execute(
            "INSERT INTO dispatcher_items(id, demand_id, card_id, status, created_at, updated_at, "
            "available_at, claimed_at) VALUES(?,?,?,?,?,?,?,?)",
            (item_id, self.did, card_id, status, created, updated, created, claimed))

    def _run(self, agent, card_id, inp, out, cache_read=0, cache_write=0, ts=1_700_000_000.0):
        self.store.conn.execute(
            "INSERT INTO runs(demand_id, card_id, agent, input_tokens, output_tokens, cache_read, "
            "cache_write, status, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (self.did, card_id, agent, inp, out, cache_read, cache_write, "ok", ts))

    # ---- #92 flow funnel ------------------------------------------------------------------
    def test_funnel_missing_instrumentation_dash_names_sources(self):
        cid = self._task_card("Card sem dados", created=1_700_000_000.0)
        data = report.compute(self.store, self.did)
        funnel = data["flow_funnel"]
        card = funnel["cards"][cid]
        self.assertIsNone(card["dependency_wait_s"])
        self.assertIn("card_deps", card["missing"]["dependency_wait_s"])
        self.assertIsNone(card["queue_wait_s"])
        self.assertIn("dispatcher_items", card["missing"]["queue_wait_s"])
        self.assertIsNone(card["execution_s"])
        self.assertIn("done", card["missing"]["execution_s"])
        self.assertIsNone(card["human_wait_s"])
        self.assertIn("card_id", card["missing"]["human_wait_s"])
        stages = funnel["demand"]["stages"]
        self.assertIsNone(stages["dependency_wait_s"]["value"])
        self.assertIn("card_deps", stages["dependency_wait_s"]["missing"])
        self.assertIsNone(stages["queue_wait_s"]["value"])
        self.assertIn("dispatcher_items", stages["queue_wait_s"]["missing"])
        self.assertIsNone(stages["execution_s"]["value"])
        self.assertIn("transitions", stages["execution_s"]["missing"])
        self.assertIsNone(stages["human_wait_s"]["value"])
        self.assertIn("documents", stages["human_wait_s"]["missing"])
        html = report.render_html(data)
        md = report.render_markdown(data)
        self.assertIn("Funil de fluxo", html)
        self.assertIn("Funil de fluxo", md)
        self.assertIn("card_deps", html)
        self.assertIn("dispatcher_items", html)
        self.assertIn("—", html)
        self.assertIn("—", md)
        self.assertNotIn("<script", html.lower())
        self.assertNotIn("<link", html.lower())
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)

    def test_funnel_stages_dependency_queue_execution_human_wait(self):
        t0 = 1_700_000_000.0
        self.store.conn.execute(
            "UPDATE demands SET created_at=?, closed_at=?, status='ready_for_merge' WHERE id=?",
            (t0, t0 + 5000, self.did))
        c1 = self._task_card("base", created=t0)
        c2 = self._task_card("dependente <b>x</b>", created=t0)
        # c1 execution: dev at t0+100 -> done t0+1000 = 900s
        self._card_tr(c1, "planned", "dev", t0 + 100)
        self._card_tr(c1, "dev", "done", t0 + 1000, actor="product-agent")
        # c2 depends on c1 -> dependency wait = 1000 - 0 = 1000s
        self.store.conn.execute("INSERT INTO card_deps(card_id, depends_on) VALUES(?,?)", (c2, c1))
        # queue wait: claimed at t0+300 after creation at t0 -> 300s
        self._dsp_item("dsp_1", c2, "done", t0, t0 + 400, claimed=t0 + 300)
        # c2 execution: dev at t0+1300 -> done t0+2000 = 700s
        self._card_tr(c2, "planned", "dev", t0 + 1300)
        self._card_tr(c2, "dev", "done", t0 + 2000, actor="product-agent")
        # human wait: document v1 created at t0, operator decision at t0+600 -> 600s
        self.store.conn.execute(
            "INSERT INTO documents(demand_id, kind, version, content, sha256, author, created_at) "
            "VALUES(?,?,?,?,?,?,?)", (self.did, "prd", 1, "x", "sha", "product-agent", t0))
        self.store.conn.execute(
            "INSERT INTO decisions(id, demand_id, gate, verdict, actor, by_proxy, doc_version, created_at) "
            "VALUES(?,?,?,?,?,?,?,?)", ("dec_1", self.did, "prd", "approved", "operator", 0, 1, t0 + 600))
        data = report.compute(self.store, self.did)
        funnel = data["flow_funnel"]
        card1, card2 = funnel["cards"][c1], funnel["cards"][c2]
        self.assertIsNone(card1["dependency_wait_s"])
        self.assertEqual(card1["execution_s"], 900.0)
        self.assertEqual(card2["dependency_wait_s"], 1000.0)
        self.assertEqual(card2["queue_wait_s"], 300.0)
        self.assertEqual(card2["execution_s"], 700.0)
        self.assertIsNone(card2["human_wait_s"])
        demand = funnel["demand"]
        self.assertEqual(demand["cycle_s"], 5000.0)
        self.assertIsNone(demand["cycle_missing"])
        self.assertEqual(demand["human_wait_s"], 600.0)
        stages = demand["stages"]
        # c1 has no card_deps row and no dispatcher_items row: partial demand aggregates are NOT summed.
        self.assertIsNone(stages["dependency_wait_s"]["value"])
        self.assertEqual(stages["dependency_wait_s"]["cards"], 1)
        self.assertIn(c1, stages["dependency_wait_s"]["missing"])
        self.assertIn("card_deps", stages["dependency_wait_s"]["missing"])
        self.assertIsNone(stages["queue_wait_s"]["value"])
        self.assertEqual(stages["queue_wait_s"]["cards"], 1)
        self.assertIn(c1, stages["queue_wait_s"]["missing"])
        self.assertIn("dispatcher_items", stages["queue_wait_s"]["missing"])
        self.assertEqual(stages["execution_s"]["value"], 1600.0)
        self.assertEqual(stages["execution_s"]["cards"], 2)
        self.assertIsNone(stages["execution_s"]["missing"])
        self.assertEqual(stages["human_wait_s"]["value"], 600.0)
        self.assertIsNone(stages["human_wait_s"]["missing"])
        html = report.render_html(data)
        md = report.render_markdown(data)
        for text in (html, md):
            for expected in ("1000.00", "300.00", "700.00", "1600.00", "600.00"):
                self.assertIn(expected, text)
            self.assertNotIn("<b>x</b>", text)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", html)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", md)

    def test_queue_wait_queued_claimed_and_waiting(self):
        t0 = 1_700_000_000.0
        cid = self._task_card("q", created=t0)
        self._dsp_item("dsp_q", cid, "queued", t0, t0 + 250)
        data = report.compute(self.store, self.did)
        self.assertEqual(data["flow_funnel"]["cards"][cid]["queue_wait_s"], 250.0)
        self.store.conn.execute(
            "UPDATE dispatcher_items SET status='claimed', claimed_at=? WHERE id='dsp_q'", (t0 + 120,))
        data = report.compute(self.store, self.did)
        self.assertEqual(data["flow_funnel"]["cards"][cid]["queue_wait_s"], 120.0)
        self.store.conn.execute(
            "UPDATE dispatcher_items SET status='waiting', claimed_at=NULL WHERE id='dsp_q'")
        data = report.compute(self.store, self.did)
        card = data["flow_funnel"]["cards"][cid]
        self.assertIsNone(card["queue_wait_s"])
        self.assertIn("dispatcher_items", card["missing"]["queue_wait_s"])
        self.assertIsNone(data["flow_funnel"]["demand"]["stages"]["queue_wait_s"]["value"])

    def test_funnel_dependency_without_done_is_missing(self):
        t0 = 1_700_000_000.0
        c1 = self._task_card("dep", created=t0)
        c2 = self._task_card("succ", created=t0)
        self.store.conn.execute("INSERT INTO card_deps(card_id, depends_on) VALUES(?,?)", (c2, c1))
        data = report.compute(self.store, self.did)
        card2 = data["flow_funnel"]["cards"][c2]
        self.assertIsNone(card2["dependency_wait_s"])
        self.assertIn(c1, card2["missing"]["dependency_wait_s"])
        self.assertIsNone(data["flow_funnel"]["demand"]["stages"]["dependency_wait_s"]["value"])

    def test_demand_funnel_partial_aggregate_is_none_and_names_unmeasured_cards(self):
        t0 = 1_700_000_000.0
        ep = self.svc.create_card(self.did, "epic", "épico base")
        self._card_tr(ep, "dev", "done", t0 + 50, actor="product-agent")
        measured = self._task_card("medido", created=t0)
        pending = self._task_card("pendente", created=t0)
        blocker = self._task_card("bloqueador", created=t0)
        # measured card: dep on done epic = 50s, queue claimed at +100 = 100s, execution +200 -> +500 = 300s
        self.store.conn.execute("INSERT INTO card_deps(card_id, depends_on) VALUES(?,?)", (measured, ep))
        self._dsp_item("dsp_m", measured, "done", t0, t0 + 200, claimed=t0 + 100)
        self._card_tr(measured, "planned", "dev", t0 + 200)
        self._card_tr(measured, "dev", "done", t0 + 500, actor="product-agent")
        # pending card: pending dependency, queue waiting (unmeasured), execution still planned (no done)
        self.store.conn.execute("INSERT INTO card_deps(card_id, depends_on) VALUES(?,?)", (pending, blocker))
        self._dsp_item("dsp_p", pending, "waiting", t0, t0 + 10)
        data = report.compute(self.store, self.did)
        funnel = data["flow_funnel"]
        cm, cp = funnel["cards"][measured], funnel["cards"][pending]
        self.assertEqual(cm["dependency_wait_s"], 50.0)
        self.assertEqual(cm["queue_wait_s"], 100.0)
        self.assertEqual(cm["execution_s"], 300.0)
        self.assertIsNone(cp["dependency_wait_s"])
        self.assertIsNone(cp["queue_wait_s"])
        self.assertIsNone(cp["execution_s"])
        stages = funnel["demand"]["stages"]
        for key, source in (("dependency_wait_s", "transitions"),
                            ("queue_wait_s", "dispatcher_items"),
                            ("execution_s", "transitions")):
            stage = stages[key]
            self.assertIsNone(stage["value"], key)
            self.assertIsNotNone(stage["missing"], key)
            self.assertIn("demanda parcial", stage["missing"], key)
            self.assertIn(pending, stage["missing"], key)
            self.assertIn(source, stage["missing"], key)
            self.assertNotIn(measured, stage["missing"], key)
        html = report.render_html(data)
        md = report.render_markdown(data)
        for text in (html, md):
            self.assertIn("demanda parcial", text)
            self.assertIn(pending, text)
            self.assertIn("—", text)

    # ---- #100 price table + estimated cost ------------------------------------------------
    def test_price_table_set_get_validation_and_caps(self):
        self.assertIsNone(report.get_price_table(self.store))
        good = {"date": "2026-01-15", "currency": "USD",
                "prices": {"input": 2.0, "output": 10.0, "cache_read": 0.5, "cache_write": 1.0}}
        saved = report.set_price_table(self.store, good)
        self.assertEqual(saved["date"], "2026-01-15")
        self.assertEqual(saved["currency"], "USD")
        self.assertEqual(saved["prices"]["input"], 2.0)
        self.assertEqual(report.get_price_table(self.store), saved)
        bad_tables = [
            "no", {}, {"date": "2026-01-15"}, {"prices": {"input": 1}},
            {"date": "not-a-date", "prices": {"input": 1}},
            {"date": "20260115", "prices": {"input": 1}},
            {"date": "2026-1-5", "prices": {"input": 1}},
            {"date": "2026-01-15", "prices": {}},
            {"date": "2026-01-15", "prices": {"input": 0}},
            {"date": "2026-01-15", "prices": {"input": -1}},
            {"date": "2026-01-15", "prices": {"input": report.MAX_PRICE_VALUE + 1}},
            {"date": "2026-01-15", "prices": {"input": 1e308}},
            {"date": "2026-01-15", "prices": {"input": True}},
            {"date": "2026-01-15", "prices": {"input": float("nan")}},
            {"date": "2026-01-15", "prices": {"input": float("inf")}},
            {"date": "2026-01-15", "prices": {"audio": 1.0}},
            {"date": "2026-01-15", "prices": {"input": 1.0}, "extra": 1},
            {"date": "2026-01-15", "currency": "x" * (report.MAX_PRICE_CURRENCY_LEN + 1),
             "prices": {"input": 1.0}},
            {"date": "x" * (report.MAX_PRICE_DATE_LEN + 1), "prices": {"input": 1.0}},
            {"date": "2026-01-15",
             "prices": {f"k{i}": 1.0 for i in range(report.MAX_PRICE_TABLE_ENTRIES + 1)}},
        ]
        for bad in bad_tables:
            with self.assertRaises(ValueError):
                report.set_price_table(self.store, bad)
        # previous valid table preserved after rejected sets
        self.assertEqual(report.get_price_table(self.store)["date"], "2026-01-15")
        # corrupt meta is ignored: no hardcoded default prices
        report._meta_set(self.store, report.PRICE_TABLE_META_KEY,
                         {"date": "2026-01-15", "prices": {"input": "x"}})
        self.assertIsNone(report.get_price_table(self.store))

    def test_estimate_cost_guard_against_overflow(self):
        # price table validation rejects absurd magnitudes
        with self.assertRaises(ValueError):
            report.set_price_table(self.store, {
                "date": "2026-01-15", "prices": {"input": report.MAX_PRICE_VALUE + 0.01}})
        # direct guard: huge tokens x huge price must not return inf
        cost, missing = report._estimate_cost(
            {"input": 10 ** 18, "output": 0, "cache_read": 0, "cache_write": 0},
            {"prices": {"input": 1e300}})
        self.assertIsNone(cost)
        self.assertIn("overflow", missing)
        # int too large for float conversion is also guarded
        cost, missing = report._estimate_cost(
            {"input": 10 ** 400, "output": 0, "cache_read": 0, "cache_write": 0},
            {"prices": {"input": 1.0}})
        self.assertIsNone(cost)
        self.assertIn("overflow", missing)
        # valid price at the cap remains finite
        cost, missing = report._estimate_cost(
            {"input": 1_000_000, "output": 0, "cache_read": 0, "cache_write": 0},
            {"prices": {"input": report.MAX_PRICE_VALUE}})
        self.assertEqual(cost, report.MAX_PRICE_VALUE)
        self.assertIsNone(missing)

    def test_estimated_cost_per_card_and_member_with_dated_table(self):
        t0 = 1_700_000_000.0
        c1 = self._task_card("card custo <script>", created=t0)
        c2 = self._task_card("card 2", created=t0)
        report.set_price_table(self.store, {
            "date": "2026-01-15", "currency": "USD",
            "prices": {"input": 2.0, "output": 10.0, "cache_read": 0.5, "cache_write": 1.0}})
        # dev<&>: c1 = 1M input (2.0) + 500k output (5.0) = 7.0
        self._run("dev<&>", c1, 1_000_000, 500_000)
        # dev<&>: c2 = 100k input (0.2) + 200k cache_read (0.1) = 0.3
        self._run("dev<&>", c2, 100_000, 0, cache_read=200_000)
        # qa-agent: c2 = 100k output = 1.0
        self._run("qa-agent", c2, 0, 100_000)
        # manager-agent without card_id = 1M input = 2.0 (unattributed per card)
        self.store.conn.execute(
            "INSERT INTO runs(demand_id, card_id, agent, input_tokens, output_tokens, cache_read, "
            "cache_write, status, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (self.did, None, "manager-agent", 1_000_000, 0, 0, 0, "ok", t0))
        data = report.compute(self.store, self.did)
        est = data["estimated_cost"]
        self.assertEqual(est["label"], "estimado")
        self.assertEqual(est["table_date"], "2026-01-15")
        self.assertEqual(est["currency"], "USD")
        self.assertIsNone(est["table_missing"])
        self.assertAlmostEqual(est["by_card"][c1]["cost"], 7.0)
        self.assertAlmostEqual(est["by_card"][c2]["cost"], 1.3)
        self.assertAlmostEqual(est["by_member"]["dev<&>"]["cost"], 7.3)
        self.assertAlmostEqual(est["by_member"]["qa-agent"]["cost"], 1.0)
        self.assertAlmostEqual(est["by_member"]["manager-agent"]["cost"], 2.0)
        self.assertAlmostEqual(est["total_cost"], 10.3)
        unattributed = est["unattributed"]
        self.assertIsNotNone(unattributed)
        self.assertAlmostEqual(unattributed["cost"], 2.0)
        self.assertIsNone(est["card_missing"])
        html = report.render_html(data)
        md = report.render_markdown(data)
        for text in (html, md):
            self.assertIn("estimado", text)
            self.assertIn("2026-01-15", text)
            self.assertIn("Custo estimado", text)
            self.assertIn("10.300000", text)
            self.assertNotIn("<script>", text)
            self.assertNotIn("dev<&>", text)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("dev&lt;&amp;&gt;", html)
        self.assertIn("&lt;script&gt;", md)

    def test_estimated_cost_without_price_table_or_runs_is_dash_naming_missing(self):
        t0 = 1_700_000_000.0
        cid = self._task_card("card", created=t0)
        self._run("dev-agent", cid, 1_000_000, 10_000)
        data = report.compute(self.store, self.did)
        est = data["estimated_cost"]
        self.assertIsNone(est["table_date"])
        self.assertIn("metrics.price_table", est["table_missing"])
        self.assertIsNone(est["total_cost"])
        self.assertIn("metrics.price_table", est["total_missing"])
        self.assertIsNone(est["by_card"][cid]["cost"])
        self.assertIsNone(est["by_member"]["dev-agent"]["cost"])
        self.assertEqual(est["by_member"]["dev-agent"]["total_tokens"], 1_010_000)
        html = report.render_html(data)
        md = report.render_markdown(data)
        self.assertIn("—", html)
        self.assertIn("tabela de preços ausente", html)
        self.assertIn("tabela de preços ausente", md)
        # table without the output price: cost is not silently understated
        report.set_price_table(self.store, {"date": "2026-01-15", "prices": {"input": 1.0}})
        data = report.compute(self.store, self.did)
        est = data["estimated_cost"]
        self.assertIsNone(est["total_cost"])
        self.assertIn("output", est["by_member"]["dev-agent"]["missing"])
        self.assertIn("output", est["by_card"][cid]["missing"])
        self.assertIsNone(est["by_member"]["dev-agent"]["cost"])
        # no runs: em dash names the missing runs
        self.store.conn.execute("DELETE FROM runs WHERE demand_id=?", (self.did,))
        data = report.compute(self.store, self.did)
        est = data["estimated_cost"]
        self.assertIsNone(est["total_cost"])
        self.assertIn("runs", est["runs_missing"])
        self.assertEqual(est["by_card"], {})
        self.assertEqual(est["by_member"], {})
        html = report.render_html(data)
        md = report.render_markdown(data)
        self.assertIn("runs", html)
        self.assertIn("runs", md)
        # no raw project path leaks into the report
        self.assertNotIn(str(self.home), html)
        self.assertNotIn(str(self.home), md)


if __name__ == "__main__":
    unittest.main()
