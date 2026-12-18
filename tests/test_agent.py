import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from retail_sql import agent


class ToolTests(unittest.TestCase):
    @patch.object(agent, "plan")
    def test_product_ranking(self, plan):
        import pyarrow as pa
        from deltalake import write_deltalake

        with TemporaryDirectory() as directory, patch.object(agent, "ROOT", Path(directory)):
            lake = agent.ROOT / "lakehouse_data"
            write_deltalake(lake / "silver_products", pa.table({
                "product_id": [3, 1, 2], "product_name": ["Pear", "Apple", "Banana"],
            }))
            write_deltalake(lake / "silver_order_lines_prior", pa.table({
                "order_id": [1, 1, 2, 3, 3], "product_id": [1, 2, 2, 2, 3],
            }))
            answer = agent.ask("What is the most ordered product by number of units sold?")
            self.assertIn("Banana — 3 prior orders", answer)
            self.assertIn("actual units sold are unknown", answer)
            self.assertNotIn("Apple", answer)
            self.assertEqual(answer, agent.ask("Which product sold the most units?"))
            # Include both products tied at the cutoff in stable ID order.
            result = agent.ask("Show me the top 2 most ordered products")
            self.assertEqual(result.splitlines()[:3], [
                "1. Banana — 3 prior orders", "2. Apple — 1 prior order", "2. Pear — 1 prior order",
            ])
        plan.assert_not_called()

    @patch.object(agent, "plan")
    @patch.object(agent, "prior_query")
    def test_unsupported_product_questions(self, prior_query, plan):
        for question in ("Top 0 products", "Top 101 products", "Top 5 products by revenue",
                         "Which product sold the most units in segment 2?", "Top products last month"):
            with self.subTest(question=question), self.assertRaises(ValueError):
                agent.ask(question)
        plan.assert_not_called()
        prior_query.assert_not_called()

    @patch.object(agent, "plan")
    def test_basket_mode(self, plan):
        import pyarrow as pa
        from deltalake import write_deltalake

        with TemporaryDirectory() as directory, patch.object(agent, "ROOT", Path(directory)):
            path = agent.ROOT / "lakehouse_data" / "silver_order_lines_prior"
            with self.assertRaisesRegex(ValueError, "notebook 03"):
                agent.ask("What is the most common basket size?")
            # One customer has three baskets of sizes 2, 1, 2.
            write_deltalake(path, pa.table({"user_id": [1] * 5, "order_id": [1, 1, 2, 3, 3],
                                           "product_id": [1, 2, 1, 3, 4]}))
            answer = agent.ask("What is the most common besket size?\\")
            self.assertIn("2 products", answer)
            self.assertIn("2 of 3 prior orders (66.67%)", answer)
            write_deltalake(path, pa.table({"user_id": [2], "order_id": [4], "product_id": [5]}),
                            mode="append")
            self.assertIn("1, 2 products", agent.ask("Which basket size is most common?"))
            with self.assertRaisesRegex(ValueError, "all prior orders"):
                agent.ask("What is the most common basket size in segment 1?")
        plan.assert_not_called()

    @patch.object(agent, "connect")
    def test_bad_calls_cannot_reach_database(self, connect):
        for name, args in [
            ("execute_sql", {"sql": "DELETE FROM analytics.gold_customer_features"}),
            ("unsupported", {}),
            ("count_customers", {"min_orders": True}),
            ("count_customers", {"min_orders": -3}),
            ("count_customers", {"min_reorder_pct": "60; SELECT 1"}),
            ("count_customers", {"min_reorder_pct": float("nan")}),
            ("count_customers", {"min_reorder_pct": 101}),
            ("compare_segments", {"sql": "SELECT 1"}),
            ("compare_segments", {"min_orders": 10}),
        ]:
            with self.subTest(name=name, args=args), self.assertRaises(ValueError):
                agent.query(name, args)
        connect.assert_not_called()

    def test_neutral_comparison_defaults(self):
        agent.validate("compare_segments", {"min_orders": 0, "min_reorder_pct": 0})

    @patch.object(agent, "connect")
    @patch.object(agent, "plan", return_value=("count_customers", {"min_orders": 30, "min_reorder_pct": 60}))
    def test_count_parameters(self, plan, connect):
        execute = connect.return_value.__enter__.return_value.execute
        execute.return_value.fetchval.return_value = 22932
        self.assertIn("22,932", agent.ask("How many customers meet both thresholds?"))
        statement, orders, ratio = execute.call_args.args
        self.assertEqual(statement.count("?"), 2)
        self.assertEqual((orders, ratio), (30, 0.6))


@unittest.skipUnless(os.environ.get("RETAIL_LIVE") == "1", "requires local Ollama and SQL Server")
class LocalAgentTests(unittest.TestCase):
    def test_customer_count(self):
        self.assertIn("206,209", agent.ask("How many customers are there?"))

    def test_filtered_count(self):
        result = agent.ask("How many customers have at least 30 orders and a reorder ratio of at least 60%?")
        self.assertIn("22,932", result)

    def test_ranking(self):
        result = agent.ask("Which segment has the highest mean reorder ratio?")
        self.assertIn("Highest mean reorder ratio — Many orders, high repeat share", result)
        self.assertIn("66.42%", result)
