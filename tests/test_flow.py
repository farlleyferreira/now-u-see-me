import unittest

from nowuseeme import flow


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.f = flow.load()

    def test_agents(self):
        self.assertEqual(self.f.agents, ["product-agent", "scout-agent", "architect-agent", "planner-agent",
                                         "developer-agent", "security-agent", "qa-agent", "manager-agent", "data-agent"])

    def test_tracks(self):
        std = ["interview", "prd_review", "assessment", "trd_draft", "trd_review", "planning", "plan_review",
               "execution", "validation", "ready_for_merge"]
        self.assertEqual(self.f.phases("standard"), std)
        self.assertEqual(self.f.phases("reinforced"), std)
        self.assertEqual(self.f.flags("reinforced"), ["requires_threat_model", "requires_rollback_rehearsal"])
        self.assertEqual(self.f.phases("lean"), ["interview", "summary_review", "execution", "ready_for_merge"])

    def test_gates(self):
        self.assertEqual(self.f.gate_for("prd_review"), "prd")
        self.assertEqual(self.f.gate_for("trd_review"), "trd")
        self.assertEqual(self.f.gate_for("summary_review"), "summary")
        self.assertIsNone(self.f.gate_for("planning"))

    def test_card_columns(self):
        self.assertEqual(self.f.card_columns, ["planned", "dev", "security", "qa", "validation", "done"])

    def test_next_phase(self):
        self.assertEqual(self.f.next_phase("lean", "execution"), "ready_for_merge")
        self.assertIsNone(self.f.next_phase("lean", "ready_for_merge"))

    def test_unknown_track_raises(self):
        with self.assertRaises(KeyError):
            self.f.phases("turbo")


if __name__ == "__main__":
    unittest.main()
