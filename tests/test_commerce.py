import unittest
from unittest.mock import MagicMock

import pandas as pd
import pyarrow as pa

from retail_sql import commerce, migrate


def lines(*rows):
    return pa.record_batch(dict(zip(["order_id", "product_id", "reordered"], zip(*rows))))


class CommerceTests(unittest.TestCase):
    def setUp(self):
        self.catalog = pd.DataFrame({
            "product_id": [55, 14, 20, 99],
            "product_name": ["Apple", "Pear", "Milk", "Juice"],
            "department_id": [4, 4, 16, 7],
            "department": ["produce", "produce", "dairy", "beverages"],
            "aisle": ["fruit", "fruit", "milk", "drinks"],
        })
        self.batches = [lines((100, 55, 0), (300, 14, 1)),
                        lines((100, 20, 1), (300, 55, 1), (100, 14, 0))]

    def test_counts_across_batches_and_departments(self):
        frames = commerce.aggregate(self.catalog, self.batches, 5)
        products = frames[commerce.PRODUCTS].set_index("product_id")
        self.assertEqual(products.total_orders.to_dict(), {55: 2, 14: 2, 20: 1})
        self.assertEqual(products.loc[55, "reorder_ratio"], 0.5)
        departments = frames[commerce.DEPARTMENTS].set_index("department")
        self.assertEqual(departments.total_orders.to_dict(), {"produce": 2, "dairy": 1})
        self.assertEqual(departments.loc["produce", "total_order_lines"], 4)
        self.assertEqual(departments.loc["produce", "distinct_products"], 2)
        self.assertEqual(departments.loc["produce", "total_reorders"], 2)
        self.assertEqual(departments.loc["produce", "reorder_ratio"], 0.5)
        baskets = frames[commerce.BASKETS].set_index("basket_size")
        self.assertEqual(baskets.total_orders.to_dict(), {2: 1, 3: 1})
        self.assertEqual(baskets.share_pct.sum(), 100)

    def test_chunk_boundary_does_not_split_a_basket(self):
        import numpy as np

        histogram, departments = commerce.count_baskets(
            np.array([6, 4, 5, 3]), np.array([0, 0, 1]), 2, chunk_size=1)
        self.assertEqual(histogram.tolist(), [0, 1, 0, 1])
        self.assertEqual(departments.tolist(), [2, 1])

    def test_invalid_lines_fail_before_loading(self):
        for row in [(100, 55, 1), (200, 77, 1), (100, 20, 2), (None, 55, 0)]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                commerce.aggregate(self.catalog, [self.batches[0], lines(row)], 3)

    def test_upgrade_refuses_mismatched_customer_totals(self):
        db = MagicMock()
        db.cursor.return_value.execute.return_value.fetchone.return_value = (2, 6)
        frames = commerce.aggregate(self.catalog, self.batches, 5)
        with self.assertRaisesRegex(RuntimeError, "differ from customer Gold"):
            migrate.load(db, frames, commerce_only=True)
        db.cursor.return_value.executemany.assert_not_called()
        db.commit.assert_not_called()

    def test_existing_reports_need_explicit_refresh(self):
        cursor = MagicMock()
        cursor.execute.return_value.fetchone.return_value = (1,)
        with self.assertRaisesRegex(RuntimeError, "already populated"):
            migrate.upload(cursor, {}, commerce.COLUMNS, replace=False)
        cursor.executemany.assert_not_called()
