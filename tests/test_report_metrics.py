import json
import time
import unittest

from nowuseeme import flow, paths, report
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


class ReportMetricsTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load(), proxy_mode=True)
        self.pid = self.svc.register_project("demo", str(self.home))
        self.did = self.svc.open_demand(self.pid, "Métricas", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    # ---- helpers ---------------------------------------------------------------------------
    def _new_demand(self, project_id=None, title="Demanda"):
        return self.svc.open_demand(project_id or self.pid, title, "operator")

    def _set_demand_times(self, did, created, closed=None, status=None):
        if closed is not None:
            self.store.conn.execute("UPDATE demands SET status='ready_for_merge', closed_at=? WHERE id=?",
                                    (closed, did))
        if status is not None:
            self.store.conn.execute("UPDATE demands SET status=? WHERE id=?", (status, did))
        self.store.conn.execute("UPDATE demands SET created_at=? WHERE id=?", (created, did))

    def _phase_tr(self, did, from_state, to_state, ts, actor="product-agent"):
        self.store.conn.execute(
            "INSERT INTO transitions(demand_id, card_id, from_state, to_state, actor, created_at) "
            "VALUES(?,NULL,?,?,?,?)", (did, from_state, to_state, actor, ts))

    def _card_tr(self, did, card_id, from_state, to_state, ts, actor="developer-agent"):
        self.store.conn.execute(
            "INSERT INTO transitions(demand_id, card_id, from_state, to_state, actor, created_at) "
            "VALUES(?,?,?,?,?,?)", (did, card_id, from_state, to_state, actor, ts))

    def _task_card(self, did, title="task", complexity="low", assignee="developer-agent", created=None):
        cid = self.svc.create_card(did, "task", title, assignee=assignee, complexity=complexity,
                                   impact="low", risk="low", justification="test files")
        if created is not None:
            self.store.conn.execute("UPDATE cards SET created_at=? WHERE id=?", (created, cid))
        return cid

    def _done_card(self, did, cid, done_at):
        self.store.conn.execute("UPDATE cards SET column_name='done' WHERE id=?", (cid,))
        self._card_tr(did, cid, "validation", "done", done_at, actor="product-agent")

    # ---- #91/#88 missing instrumentation ------------------------------------------------
    def test_missing_data_names_missing_instrumentation(self):
        data = report.compute(self.store, self.did)
        m = data["metrics"]
        self.assertFalse(m["excluded"])
        self.assertEqual(len(m["dora"]), 5)
        dora = {e["id"]: e for e in m["dora"]}
        self.assertIsNone(dora["lead_time_p50_s"]["value"])
        self.assertEqual(dora["lead_time_p50_s"]["status"], "missing")
        self.assertIn("closed_at", dora["lead_time_p50_s"]["missing"])
        self.assertEqual(dora["production_deploys_incidents"]["status"], "out_of_reach")
        self.assertIsNone(dora["production_deploys_incidents"]["value"])
        self.assertIn("deploy", dora["production_deploys_incidents"]["missing"])
        space = {e["id"]: e for e in m["space"]}
        self.assertEqual(space["satisfaction"]["status"], "missing")
        self.assertIn("satisfação", space["satisfaction"]["missing"])
        self.assertIsNotNone(m["estimate_vs_actual"]["missing"])
        self.assertIn("estimativa", m["estimate_vs_actual"]["missing"])
        self.assertFalse(m["scout_vs_diff"]["available"])
        self.assertIn("scout_forecast", m["scout_vs_diff"]["missing"])
        self.assertIn("diff_stat", m["scout_vs_diff"]["missing"])
        self.assertIsNone(m["lead_tail"]["p95_s"])
        self.assertIn("closed_at", m["lead_tail"]["missing"])
        html = report.render_html(data)
        for label in ("DORA adaptado (5 métricas)", "SPACE adaptado", "Percentis de tempo de ciclo",
                      "Tendência diária e 7 dias", "Autonomia do operador", "Estimativa x realizado",
                      "Previsto pelo scout x diff real", "Diagnóstico de cauda de lead time",
                      "Glossário com fórmula"):
            self.assertIn(label, html)
        self.assertIn("—", html)
        self.assertNotIn("0.00", html)
        self.assertNotIn("<script", html.lower())
        self.assertNotIn("<link", html.lower())
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        # glossary has formula and tooltip
        self.assertIn("title=", html)
        self.assertIn("percentil linear", html)

    # ---- #91 DORA adapted ----------------------------------------------------------------
    def test_dora_adapted_five_metrics_and_configurable_bands(self):
        t0 = 1_700_000_000.0
        self._set_demand_times(self.did, t0, t0 + 3600)
        c1 = self._task_card(self.did, "c1", created=t0)
        c2 = self._task_card(self.did, "c2", created=t0)
        # c1: QA bounce at t0+1000, recovers in 600s, reaches validation
        self._card_tr(self.did, c1, "qa", "dev", t0 + 1000, actor="qa-agent")
        self._card_tr(self.did, c1, "dev", "security", t0 + 1600)
        self._card_tr(self.did, c1, "security", "validation", t0 + 1800, actor="security-agent")
        self._card_tr(self.did, c2, "security", "validation", t0 + 600, actor="security-agent")
        bands = report.set_expectation_bands(self.store, {
            "lead_time_p50_s": {"warn": 1000, "bad": 2000, "direction": "lower_is_better"},
            "change_failure_rate": {"warn": 0.2, "bad": 0.4, "direction": "lower_is_better"},
        })
        self.assertEqual(bands["lead_time_p50_s"]["bad"], 2000)
        m = report.compute_metrics(self.store, self.did)
        dora = {e["id"]: e for e in m["dora"]}
        self.assertEqual(len(m["dora"]), 5)
        self.assertEqual(dora["lead_time_p50_s"]["value"], 3600.0)
        self.assertEqual(dora["lead_time_p50_s"]["band_status"], "bad")
        self.assertEqual(dora["delivery_frequency_per_week"]["value"], 1.0)
        self.assertEqual(dora["change_failure_rate"]["value"], 0.5)
        self.assertEqual(dora["change_failure_rate"]["band_status"], "bad")
        self.assertEqual(dora["failed_recovery_time_p50_s"]["value"], 600.0)
        self.assertEqual(dora["production_deploys_incidents"]["status"], "out_of_reach")
        html = report.render_html(report.compute(self.store, self.did))
        self.assertIn("badge-bad", html)
        self.assertIn("ruim", html)

    # ---- #94 percentiles p50/p80/p90/p95 ------------------------------------------------
    def test_percentiles_phase_and_agent(self):
        pid = self.svc.register_project("pct", str(self.home / "pct"))
        # values 10, 20, 30, 40
        t0 = 1_700_000_000.0
        demand_ids = []
        for idx, dur in enumerate((10.0, 20.0, 30.0, 40.0)):
            did = self._new_demand(pid, f"pct-{idx}")
            demand_ids.append(did)
            self.store.conn.execute("DELETE FROM transitions WHERE demand_id=?", (did,))
            self._phase_tr(did, None, "interview", t0)
            self._phase_tr(did, "interview", "prd_review", t0 + dur)
            cid = self._task_card(did, f"card-{idx}", created=t0)
            self._done_card(did, cid, t0 + dur)
        m = report.compute_metrics(self.store, demand_ids[0])
        phase = m["percentiles"]["phase"]["interview"]
        self.assertEqual(phase["n"], 4)
        self.assertAlmostEqual(phase["p50"], 25.0)
        self.assertAlmostEqual(phase["p80"], 34.0)
        self.assertAlmostEqual(phase["p90"], 37.0)
        self.assertAlmostEqual(phase["p95"], 38.5)
        agent = m["percentiles"]["agent"]["developer-agent"]
        self.assertEqual(agent["n"], 4)
        self.assertAlmostEqual(agent["p50"], 25.0)
        self.assertAlmostEqual(agent["p95"], 38.5)
        html = report.render_html(report.compute(self.store, demand_ids[0]))
        self.assertIn("Entrevista", html)
        self.assertIn("38.50", html)

    # ---- #99 trend daily/7d + #107 exclusion ---------------------------------------------
    def test_trend_daily_7d_excludes_kit_cycle_and_denylist(self):
        now = time.time()
        pid = self.svc.register_project("trend", str(self.home / "trend"))
        d_ok = self._new_demand(pid, "ok")
        d_deny = self._new_demand(pid, "deny")
        d_kit = self._new_demand(pid, "kit")
        for did in (d_ok, d_deny, d_kit):
            self._set_demand_times(did, now - 7200, now - 600)
        self.store.conn.execute("UPDATE demands SET is_kit_cycle=1 WHERE id=?", (d_kit,))
        report.set_metrics_denylist(self.store, [d_deny])
        # rework transition in allowed and denied demands
        card_ok = self._task_card(d_ok, "c-ok")
        card_deny = self._task_card(d_deny, "c-deny")
        self._card_tr(d_ok, card_ok, "qa", "dev", now - 300, actor="qa-agent")
        self._card_tr(d_deny, card_deny, "qa", "dev", now - 300, actor="qa-agent")
        m = report.compute_metrics(self.store, d_ok)
        trend = m["trend"]
        self.assertEqual(len(trend["daily"]), 7)
        self.assertEqual(trend["last_7d"]["deliveries"], 1)
        self.assertEqual(trend["last_7d"]["rework"], 1)
        self.assertEqual(sum(d["deliveries"] for d in trend["daily"]), 1)
        self.assertEqual(sum(d["rework"] for d in trend["daily"]), 1)
        self.assertTrue(m["excluded"] is False)
        m_deny = report.compute_metrics(self.store, d_deny)
        self.assertTrue(m_deny["excluded"])
        self.assertIn(f"denylist:demand:{d_deny}", m_deny["excluded_reasons"])
        m_kit = report.compute_metrics(self.store, d_kit)
        self.assertTrue(m_kit["excluded"])
        self.assertIn("is_kit_cycle", m_kit["excluded_reasons"])
        # denylist can target project root/name/id too
        report.set_metrics_denylist(self.store, [str(self.home / "trend")])
        m_root = report.compute_metrics(self.store, d_ok)
        self.assertTrue(m_root["excluded"])
        self.assertTrue(any(r.startswith("denylist:project_root:") for r in m_root["excluded_reasons"]))

    # ---- #101 autonomy --------------------------------------------------------------------
    def test_autonomy_counts_operator_touches_and_response_time(self):
        t0 = 1_700_000_000.0
        self.svc.record_operator_message("oi", "s1", self.did)
        self.svc.record_operator_message("de novo", "s1", self.did)
        self.svc.post(self.did, "manager-agent", "intervenção pedida", kind="intervention")
        # decision by operator with a versioned document -> human wait 120s
        self.store.conn.execute(
            "INSERT INTO documents(demand_id, kind, version, content, sha256, author, created_at) "
            "VALUES(?,'summary',1,'s','h','product-agent',?)", (self.did, t0))
        self.store.conn.execute(
            "INSERT INTO decisions(id, demand_id, gate, verdict, actor, by_proxy, doc_version, created_at) "
            "VALUES('dec1',?,'summary','approved','operator',0,1,?)", (self.did, t0 + 120))
        self._phase_tr(self.did, "interview", "prd_review", t0 + 130, actor="operator")
        cid = self._task_card(self.did, "c1", created=t0)
        self.store.conn.execute(
            "INSERT INTO card_audits(id, demand_id, card_id, action, actor, reason, created_at) "
            "VALUES('aud1',?,?,'unlock','operator','stuck',?)", (self.did, cid, t0 + 140))
        aut = report.compute_metrics(self.store, self.did)["autonomy"]
        self.assertEqual(aut["operator_messages"], 2)
        self.assertEqual(aut["operator_interventions"], 3)  # 2 operator + 1 intervention message
        self.assertEqual(aut["operator_decisions"], 1)
        self.assertGreaterEqual(aut["operator_transitions"], 2)  # open_demand + operator transition
        self.assertEqual(aut["operator_card_actions"], 1)
        self.assertEqual(aut["total_touches"], 2 + 1 + aut["operator_transitions"] + 1)
        self.assertAlmostEqual(aut["avg_response_s"], 120.0)
        self.assertIsNone(aut["touches_per_done_card"])
        self.assertIn("sem cards concluídos", aut["touches_per_done_missing"])
        self._done_card(self.did, cid, t0 + 200)
        aut = report.compute_metrics(self.store, self.did)["autonomy"]
        self.assertAlmostEqual(aut["touches_per_done_card"], aut["total_touches"] / 1.0)
        html = report.render_html(report.compute(self.store, self.did))
        self.assertIn("Autonomia do operador", html)
        self.assertIn("Toques do operador (total)", html)

    # ---- #97 estimate vs actual -----------------------------------------------------------
    def test_estimate_vs_actual_with_configurable_targets(self):
        t0 = 1_700_000_000.0
        cards = {}
        for cls, dur in (("low", 1800.0), ("medium", 7200.0), ("high", 48000.0)):
            cid = self._task_card(self.did, f"t-{cls}", complexity=cls, created=t0)
            self._done_card(self.did, cid, t0 + dur)
            cards[cls] = cid
        targets = report.set_estimate_targets(self.store, {"low": 3600, "medium": 3600, "high": 86400})
        self.assertEqual(targets["low"], 3600)
        m = report.compute_metrics(self.store, self.did)["estimate_vs_actual"]
        self.assertIsNone(m["missing"])
        cls_low = m["classes"]["low"]
        self.assertEqual(cls_low["n"], 1)
        self.assertAlmostEqual(cls_low["median_actual_s"], 1800.0)
        self.assertAlmostEqual(cls_low["ratio"], 0.5)
        self.assertEqual(cls_low["verdict"], "good")
        self.assertEqual(m["classes"]["medium"]["verdict"], "warn")
        self.assertEqual(m["classes"]["medium"]["ratio"], 2.0)
        self.assertEqual(m["classes"]["high"]["verdict"], "good")
        with self.assertRaises(ValueError):
            report.set_estimate_targets(self.store, {"low": 0})
        html = report.render_html(report.compute(self.store, self.did))
        self.assertIn("Estimativa x realizado", html)
        self.assertIn("P (baixo)", html)

    # ---- #98 scout forecast vs real diff --------------------------------------------------
    def test_scout_forecast_vs_real_diff(self):
        self.svc.add_evidence(self.did, "scout_forecast", json.dumps({"files": ["a.py", "b.py"]}),
                              author="scout-agent")
        self.svc.add_evidence(self.did, "diff_stat", json.dumps({"files": ["b.py", "c.py"]}),
                              author="developer-agent")
        sc = report.compute_metrics(self.store, self.did)["scout_vs_diff"]
        self.assertTrue(sc["available"])
        self.assertEqual(sc["predicted"], ["a.py", "b.py"])
        self.assertEqual(sc["actual"], ["b.py", "c.py"])
        self.assertEqual(sc["matched"], ["b.py"])
        self.assertEqual(sc["missing_in_actual"], ["a.py"])
        self.assertEqual(sc["unexpected"], ["c.py"])
        self.assertAlmostEqual(sc["precision"], 0.5)
        self.assertAlmostEqual(sc["recall"], 0.5)
        html = report.render_html(report.compute(self.store, self.did))
        self.assertIn("Previsto pelo scout x diff real", html)
        self.assertIn("Casados: b.py", html)

    # ---- #112 lead tail diagnosis ---------------------------------------------------------
    def test_lead_tail_diagnosis_out_of_band(self):
        pid = self.svc.register_project("tail", str(self.home / "tail"))
        t0 = 1_700_000_000.0
        last = None
        for cycle in (100.0, 200.0, 300.0, 400.0, 1000.0):
            did = self._new_demand(pid, f"tail-{int(cycle)}")
            self._set_demand_times(did, t0, t0 + cycle)
            self._phase_tr(did, None, "interview", t0)
            self._phase_tr(did, "interview", "execution", t0 + cycle)
            last = did
        report.set_expectation_bands(self.store, {
            "lead_time_p95_s": {"warn": 10, "bad": 20, "direction": "lower_is_better"}})
        lt = report.compute_metrics(self.store, last)["lead_tail"]
        self.assertAlmostEqual(lt["p95_s"], 880.0)
        self.assertTrue(lt["out_of_band"])
        self.assertEqual(lt["band_status"], "bad")
        self.assertTrue(lt["drivers"])
        self.assertEqual(lt["drivers"][0]["demand_id"], last)
        self.assertAlmostEqual(lt["drivers"][0]["cycle_s"], 1000.0)
        narrative = " ".join(lt["narrative"])
        self.assertIn("p95 de lead time", narrative)
        self.assertIn("anexo forense", narrative)
        html = report.render_html(report.compute(self.store, last))
        self.assertIn("Diagnóstico de cauda de lead time", html)
        self.assertIn("anexo forense", html)
        # inside band -> no forensic annex flag
        report.set_expectation_bands(self.store, {
            "lead_time_p95_s": {"warn": 100000, "bad": 200000, "direction": "lower_is_better"}})
        lt2 = report.compute_metrics(self.store, last)["lead_tail"]
        self.assertFalse(lt2["out_of_band"])
        self.assertEqual(lt2["band_status"], "good")

    # ---- #107/#102 excluded notice + glossary tooltips ------------------------------------
    def test_excluded_demand_metrics_dash_and_glossary_tooltips(self):
        self.store.conn.execute("UPDATE demands SET is_kit_cycle=1 WHERE id=?", (self.did,))
        data = report.compute(self.store, self.did)
        self.assertTrue(data["excluded_from_metrics"])
        m = data["metrics"]
        self.assertTrue(m["excluded"])
        self.assertIn("is_kit_cycle", m["excluded_reasons"])
        self.assertTrue(all(e["value"] is None for e in m["dora"]))
        self.assertEqual(m["percentiles"], {"phase": {}, "agent": {}})
        self.assertTrue(m["glossary"])
        keys = {g["key"] for g in m["glossary"]}
        for expected in ("lead_time", "delivery_frequency_per_week", "change_failure_rate",
                         "failed_recovery_time", "percentiles", "space", "trend", "autonomy",
                         "estimate_vs_actual", "scout_vs_diff", "lead_tail", "bands"):
            self.assertIn(expected, keys)
        self.assertTrue(all(g["formula"] and g["tooltip"] for g in m["glossary"]))
        html = report.render_html(data)
        self.assertIn("Demanda excluída das métricas: is_kit_cycle", html)
        self.assertIn("Glossário com fórmula", html)
        self.assertIn("Faixas de expectativa", html)  # band formula/tooltip text in glossary
        self.assertIn('title="', html)
        self.assertIn("—", html)

    def test_denylist_validation_and_targets_validation(self):
        with self.assertRaises(ValueError):
            report.set_metrics_denylist(self.store, [""])
        with self.assertRaises(ValueError):
            report.set_expectation_bands(self.store, {"x": {"warn": "bad"}})
        with self.assertRaises(ValueError):
            report.set_expectation_bands(self.store, {"x": {"direction": "sideways"}})

    # ---- QA FAIL M44: raw project root never leaves excluded_reasons/renders ----------------
    def test_project_root_denylist_reason_redacted_while_exclusion_works(self):
        root = str(self.home)
        report.set_metrics_denylist(self.store, [root])
        data = report.compute(self.store, self.did)
        m = data["metrics"]
        self.assertTrue(m["excluded"])
        self.assertTrue(any(r.startswith("denylist:project_root:#") for r in m["excluded_reasons"]))
        self.assertNotIn(root, json.dumps(m["excluded_reasons"], ensure_ascii=False))
        self.assertNotIn(root, json.dumps(data, ensure_ascii=False, default=str))
        html = report.render_html(data)
        md = report.render_markdown(data)
        self.assertNotIn(root, html)
        self.assertNotIn(root, md)
        # explicit root: prefix goes through the same redaction
        for token in (f"root:{root}", f"project_root:{root}"):
            report.set_metrics_denylist(self.store, [token])
            data2 = report.compute(self.store, self.did)
            self.assertTrue(any(r.startswith("denylist:project_root:#")
                                for r in data2["excluded_reasons"]))
            self.assertNotIn(root, json.dumps(data2["excluded_reasons"], ensure_ascii=False))
            self.assertNotIn(root, report.render_html(data2))
            self.assertNotIn(root, report.render_markdown(data2))

    # ---- QA FAIL L44: reject bool and non-finite values in bands and targets ----------------
    def test_bands_and_estimate_targets_reject_bool_and_non_finite(self):
        for bad in (True, False, float("nan"), float("inf"), float("-inf")):
            for field in ("warn", "bad"):
                with self.assertRaises(ValueError):
                    report.set_expectation_bands(self.store, {"lead_time_p50_s": {field: bad}})
            for cls in ("low", "medium", "high"):
                with self.assertRaises(ValueError):
                    report.set_estimate_targets(self.store, {cls: bad})
        for bad in (0, 0.0, -1, -0.5):
            with self.assertRaises(ValueError):
                report.set_estimate_targets(self.store, {"low": bad})
        bands = report.set_expectation_bands(self.store, {"lead_time_p50_s": {"warn": 1, "bad": 2}})
        self.assertEqual(bands["lead_time_p50_s"]["warn"], 1.0)
        self.assertEqual(bands["lead_time_p50_s"]["bad"], 2.0)
        targets = report.set_estimate_targets(self.store, {"high": 1.5, "low": 120})
        self.assertEqual(targets["high"], 1.5)
        self.assertEqual(targets["low"], 120.0)
        # Corrupt meta written directly is ignored and falls back to the defaults.
        report._meta_set(self.store, report.BANDS_META_KEY,
                         {"lead_time_p50_s": {"warn": float("nan"), "bad": float("inf")}})
        effective = report.get_expectation_bands(self.store)
        self.assertEqual(effective["lead_time_p50_s"]["warn"],
                         report.DEFAULT_EXPECTATION_BANDS["lead_time_p50_s"]["warn"])
        self.assertEqual(effective["lead_time_p50_s"]["bad"],
                         report.DEFAULT_EXPECTATION_BANDS["lead_time_p50_s"]["bad"])
        report._meta_set(self.store, report.ESTIMATE_TARGETS_META_KEY,
                         {"low": True, "medium": float("nan"), "high": float("inf")})
        eff_targets = report.get_estimate_targets(self.store)
        for k in ("low", "medium", "high"):
            self.assertEqual(eff_targets[k], report.DEFAULT_ESTIMATE_TARGETS_S[k])
        # Non-finite thresholds never grade a value as good.
        self.assertEqual(report._band_status(999999, {"warn": float("nan"), "bad": float("nan")}),
                         "neutral")

    # ---- QA FAIL L46: explicit prefixes; bare project name never matches --------------------
    def test_denylist_prefixes_and_bare_project_name_rejected(self):
        # bare project name must NOT exclude anymore
        report.set_metrics_denylist(self.store, ["demo"])
        m = report.compute_metrics(self.store, self.did)
        self.assertFalse(m["excluded"])
        self.assertEqual(m["excluded_reasons"], [])
        # explicit name prefix excludes
        report.set_metrics_denylist(self.store, ["name:demo"])
        m = report.compute_metrics(self.store, self.did)
        self.assertTrue(m["excluded"])
        self.assertIn("denylist:project_name:demo", m["excluded_reasons"])
        # explicit demand/project prefixes
        for token, expected in ((f"demand:{self.did}", f"denylist:demand:{self.did}"),
                                (f"project:{self.pid}", f"denylist:project_id:{self.pid}"),
                                (f"project_id:{self.pid}", f"denylist:project_id:{self.pid}")):
            report.set_metrics_denylist(self.store, [token])
            m = report.compute_metrics(self.store, self.did)
            self.assertTrue(m["excluded"])
            self.assertIn(expected, m["excluded_reasons"])
        # bare ids and bare root still exclude (backward compatible)
        for token in (self.did, self.pid, str(self.home)):
            report.set_metrics_denylist(self.store, [token])
            m = report.compute_metrics(self.store, self.did)
            self.assertTrue(m["excluded"])

    # ---- optional L45: size caps ------------------------------------------------------------
    def test_denylist_and_bands_size_caps(self):
        with self.assertRaises(ValueError):
            report.set_metrics_denylist(self.store, [f"t{i}" for i in range(report.MAX_DENYLIST_ENTRIES + 1)])
        with self.assertRaises(ValueError):
            report.set_metrics_denylist(self.store, ["x" * (report.MAX_DENYLIST_TOKEN_LEN + 1)])
        with self.assertRaises(ValueError):
            report.set_expectation_bands(
                self.store, {f"k{i}": {"warn": 1} for i in range(report.MAX_BAND_ENTRIES + 1)})


if __name__ == "__main__":
    unittest.main()
