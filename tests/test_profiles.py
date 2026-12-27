"""Tests for src/nowuseeme/profiles/__init__.py"""
import unittest
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from nowuseeme.profiles import render, caveman_block, lean_budget_block, LEAN_CALLS, AGENTS, protocol


class TestCavemanBlock(unittest.TestCase):
    """caveman_block() must exist and return meaningful content."""

    def test_caveman_block_returns_string(self):
        block = caveman_block()
        self.assertIsInstance(block, str)

    def test_caveman_block_not_empty(self):
        block = caveman_block()
        self.assertTrue(len(block) > 50)

    def test_caveman_block_contains_in_scope(self):
        block = caveman_block()
        # Must mention when to use: reasoning/handoffs/inter-agent/agent docs
        lower = block.lower()
        self.assertTrue(
            any(kw in lower for kw in ["reasoning", "raciocínio", "handoff", "inter-agent", "_agent"]),
            "caveman_block must specify when to use caveman (reasoning, handoffs, inter-agent, *_agent docs)"
        )

    def test_caveman_block_contains_out_of_scope(self):
        block = caveman_block()
        # Must mention when NOT to use: operator messages or security/irreversible
        lower = block.lower()
        self.assertTrue(
            any(kw in lower for kw in ["operator", "security", "irreversível", "irreversible", "operador"]),
            "caveman_block must specify when NOT to use caveman"
        )

    def test_caveman_block_contains_language_rule(self):
        block = caveman_block()
        lower = block.lower()
        self.assertTrue(
            "pt-br" in lower or "português" in lower or "english" in lower or "inglês" in lower,
            "caveman_block must specify language rules"
        )


class TestRenderContainsCaveman(unittest.TestCase):
    """render(agent) must include the caveman block for every agent."""

    def test_all_agents_have_caveman_block(self):
        block = caveman_block()
        # Use a stable substring from the block to check presence
        # We check that the rendered output contains a key phrase from caveman_block
        for agent in AGENTS:
            with self.subTest(agent=agent):
                soul = render(agent)
                self.assertIn(
                    block[:80],
                    soul,
                    f"render('{agent}') must contain the caveman block"
                )

    def test_lean_budget_block_precedes_caveman(self):
        soul = render("developer-agent")
        self.assertLess(soul.find("Limite de chamadas de ferramenta"), soul.find(caveman_block()[:80]))

    def test_caveman_block_at_end(self):
        """The caveman block should appear after the protocol section."""
        soul = render("product-agent")
        block = caveman_block()
        # Find positions
        idx_block = soul.find(block[:80])
        self.assertGreater(idx_block, 100, "caveman block must not be at the very start")


class TestLifecycleInstructions(unittest.TestCase):
    def test_scout_scoring_evidence_before_and_after_implementation(self):
        soul = render("scout-agent")
        self.assertIn("git ls-files", soul)
        self.assertIn("git diff --name-only <base>...HEAD", soul)
        self.assertNotIn("Run `git diff --name-only`", soul)

    def test_manager_and_planner_souls_match_lifecycle(self):
        manager = render("manager-agent")
        self.assertIn("project.cards", manager)
        self.assertIn("is_evaluation", manager)
        planner = render("planner-agent")
        self.assertIn("is_evaluation=true", planner)
        self.assertIn("planned → done", planner)

    def test_protocol_documents_task_and_evaluation_lifecycle(self):
        text = protocol()
        self.assertIn("is_evaluation=true", text)
        self.assertIn("planned → done", text)
        self.assertIn("evaluation_required", text)
        self.assertIn("project.cards", text)

    def test_product_and_architect_souls_always_save_human_pt_br_version_plus_mirror(self):
        product = render("product-agent")
        self.assertIn("pt-BR", product)
        self.assertIn('`kind="prd"`', product)
        self.assertIn("prd_agent", product)
        self.assertIn("in addition", product)
        self.assertIn("never replace", product)
        self.assertIn("approval gate shows only the human document", product)
        self.assertIn("summary", product)
        self.assertIn("pt-BR for the operator", product)

        architect = render("architect-agent")
        self.assertIn("pt-BR", architect)
        self.assertIn('`kind="trd"`', architect)
        self.assertIn("trd_agent", architect)
        self.assertIn("in addition", architect)
        self.assertIn("never replace", architect)
        self.assertIn("approval gate shows only the human document", architect)

    def test_protocol_says_gates_read_human_kinds_and_mirrors_are_not_for_approval(self):
        text = protocol()
        self.assertIn("Human-facing documents (`prd`, `trd`, `summary`) are always in pt-BR", text)
        self.assertIn("Approval gates read only the human kinds (`prd`, `trd`, `summary`)", text)
        self.assertIn("Agent mirrors are for agents", text)
        self.assertIn("not shown for approval", text)
        self.assertIn("in addition to the agent mirror", text)
        self.assertIn("never replacing it", text)


class TestLeanCallBudget(unittest.TestCase):
    """Explicit per-role tool-call budget in every SOUL (Task 10)."""

    def test_table_complete_for_all_nine_agents_and_ordered(self):
        self.assertEqual(set(LEAN_CALLS), set(AGENTS))
        self.assertEqual(len(LEAN_CALLS), 9)
        for agent, budget in LEAN_CALLS.items():
            with self.subTest(agent=agent):
                self.assertIsInstance(budget, tuple)
                self.assertEqual(len(budget), 3)
                low, medium, high = budget
                self.assertTrue(all(isinstance(n, int) and n > 0 for n in budget))
                self.assertLess(low, medium)
                self.assertLess(medium, high)

    def test_every_agent_render_contains_budget_with_its_numbers(self):
        for agent, (low, medium, high) in LEAN_CALLS.items():
            with self.subTest(agent=agent):
                soul = render(agent)
                for text in (str(low), str(medium), str(high)):
                    self.assertIn(text, soul)
                self.assertIn("trilha lean", soul)
                self.assertIn("máximo", soul)
                self.assertIn("teto absoluto", soul)
                self.assertIn("pare e entregue o resultado com evidência", soul)

    def test_budget_block_matches_table(self):
        for agent, (low, medium, high) in LEAN_CALLS.items():
            with self.subTest(agent=agent):
                block = lean_budget_block(agent)
                self.assertIn(f"máximo {low} chamadas", block)
                self.assertIn(f"{medium} para média", block)
                self.assertIn(f"{high} para alta", block)
                self.assertIn(f"Seu teto absoluto é {high}", block)


if __name__ == "__main__":
    unittest.main()
