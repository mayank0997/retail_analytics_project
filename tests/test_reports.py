import os
import sqlite3
import unittest
from unittest.mock import patch

from retail_sql import agent, planner
from retail_sql.reports import compile_plan


def report(group="product", metric="orders", *filters, limit=5, direction="desc"):
    return dict(group_by=group, metric=metric, filters=list(filters), limit=limit, direction=direction)


def condition(field, op, value):
    return dict(field=field, op=op, value=value)


class ReportTests(unittest.TestCase):
    def test_filter_binding_and_ordering(self):
        name = "Kid's cereal"
        query = compile_plan(report("product", "reorder_pct", condition("aisle", "=", name),
                                    condition("orders", ">=", "1500"), direction="asc"))
        self.assertIn("SELECT TOP (5) product_name, reorder_ratio", query.sql)
        self.assertIn("WHERE aisle = ? AND total_orders >= ?", query.sql)
        self.assertIn("ORDER BY measure ASC, product_name, product_id", query.sql)
        self.assertEqual(query.params, (name, 1500))
        self.assertNotIn(name, query.sql)
        self.assertIn("18.25%", query.render([("Muesli", 0.1825)]))

    @patch.object(agent, "connect")
    def test_invalid_plans_never_connect(self, connect):
        for plan in [
            None, [], {}, dict(report(), sql="SELECT 1"), report("customer_summary"),
            report("product", "AVG(total_orders)"), report(direction="desc; SELECT 1"),
            report(limit=101), report(limit=0), report(limit=True), report(limit=2.5),
            report("product", "orders", condition("segment", "=", "2")),
            report("department", "orders", condition("product", "=", "Banana")),
            report("overall", "customers", condition("reorder_pct", ">", "101")),
            report("overall", "orders", condition("basket_size", ">", "2.1")),
            report("product", "orders", condition("orders", ">", "NaN")),
            report("product", "orders", condition("orders", "OR", "1")),
            report("product", "orders", condition("orders", "=", True)),
            report("product", "orders", dict(condition("orders", "=", "2"), sql="SELECT 1")),
            report("unsupported", "unsupported"),
        ]:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                agent.query("report", plan)
        connect.assert_not_called()

    def test_grouped_aggregations(self):
        query = compile_plan(report("segment", "customers", condition("reorder_pct", ">", "60")))
        self.assertEqual(query.params, (0.6,))
        self.assertIn("GROUP BY segment", query.sql)
        self.assertIn("COUNT_BIG(*)", query.sql)
        self.assertIn("No matching rows", query.render([]))
        query = compile_plan(report("aisle", "reorder_pct"))
        self.assertIn("SUM(total_orders)", query.sql)
        self.assertIn("GROUP BY aisle", query.sql)

    def test_weighted_baskets(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("ATTACH DATABASE ':memory:' AS analytics")
        db.execute("CREATE TABLE analytics.gold_basket_summary(basket_size int, total_orders int)")
        db.execute("INSERT INTO analytics.gold_basket_summary VALUES (1, 1), (3, 2), (9, 3)")

        def value(metric, *filters):
            q = compile_plan(report("overall", metric, *filters))
            return db.execute(q.sql, q.params).fetchone()[0]

        self.assertEqual(value("median_size"), 6)
        self.assertAlmostEqual(value("mean_size"), 34 / 6)
        self.assertEqual(value("median_size", condition("basket_size", ">", "1")), 9)
        self.assertEqual(value("orders", condition("basket_size", ">", "3")), 3)
        self.assertEqual(value("orders", condition("basket_size", ">", "9")), 0)

    @patch.object(agent, "connect")
    @patch.object(planner, "propose")
    def test_question_through_sql(self, propose, connect):
        propose.return_value = report("product", "reorder_pct", condition("department", "=", "snacks"),
                                      condition("orders", "=", "10000"), direction="asc")
        execute = connect.return_value.__enter__.return_value.execute
        execute.return_value.fetchall.return_value = [("Almonds", 0.54)]
        result = agent.ask("Top three products in snacks by reorder rate with at least 10,000 orders?")
        sql, dept, minimum = execute.call_args.args
        self.assertIn("TOP (3)", sql)
        self.assertIn("total_orders >= ?", sql)
        self.assertIn("ORDER BY measure DESC", sql)
        self.assertEqual((dept, minimum), ("snacks", 10000))
        self.assertIn("Almonds — 54.00%", result)
        self.assertIn("orders >= 10000", result)
        connect.assert_called_once_with()

    @patch.object(agent, "connect")
    @patch.object(planner, "propose")
    def test_dropped_and_invented_filters(self, propose, connect):
        for text, plan in [
            ("Top 5 products in snacks", report()),
            ("Top 3 products with at least 50 orders", report()),
            ("Which departments have the most orders?", report("department", "orders",
                                                               condition("orders", ">", "3000"))),
            ("Rank products by reorder rate", dict(report(), table="analytics.gold_customer_features")),
            ("Rank departments", dict(report(), filters=[None])),
            ("Which customer segment buys the most products?", report()),
            ("Product pairs bought together", report()),
            ("Delete the customer tables", report()),
        ]:
            propose.return_value = plan
            with self.subTest(text=text), self.assertRaises(ValueError):
                agent.ask(text)
        connect.assert_not_called()


@unittest.skipUnless(os.environ.get("RETAIL_LIVE") == "1", "requires local Ollama and SQL Server")
class LiveReportTests(unittest.TestCase):
    def test_product_count(self):
        self.assertIn("492", agent.ask("How many products have more than 10,000 orders?"))

    def test_each_segment(self):
        result = agent.ask("How many customers in each segment have more than 20 orders?")
        self.assertEqual(len(result.splitlines()), 5)
        self.assertIn("Few orders, low repeat share — 38", result)

    def test_snacks(self):
        result = agent.ask("What are the top 5 most ordered products in the snacks department?")
        self.assertIn("Lightly Salted Baked Snap Pea Crisps — 24,950", result)
        self.assertEqual(len(result.splitlines()), 6)

    def test_median(self):
        self.assertIn("8.00", agent.ask("What is the median basket size?"))
