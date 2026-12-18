"""Compile a closed set of report dimensions and measures into parameterised T-SQL."""
from dataclasses import dataclass
import math
import re


@dataclass(frozen=True)
class Report:
    table: str
    dimension: str
    metrics: dict
    fields: dict
    group: str = ""


PERFORMANCE = {"orders": "total_orders", "reorders": "total_reorders", "reorder_pct": "reorder_ratio"}
PRODUCT_FIELDS = {**PERFORMANCE, "department": "department", "aisle": "aisle", "product": "product_name"}
DEPT_METRICS = {**PERFORMANCE, "products": "distinct_products", "order_lines": "total_order_lines"}
CUSTOMER_FIELDS = {"orders": "total_orders", "reorder_pct": "reorder_ratio",
                   "avg_basket_size": "avg_basket_size", "segment": "cluster"}
BASKET_FIELDS = {"basket_size": "basket_size", "orders": "total_orders"}
CUSTOMER_METRICS = {"customers": "COUNT_BIG(*)", "avg_orders": "AVG(CAST(total_orders AS float))",
                    "avg_basket_size": "AVG(avg_basket_size)", "reorder_pct": "AVG(reorder_ratio)"}
PRODUCT_TABLE = "analytics.gold_product_performance"
BASKET_TABLE = "analytics.gold_basket_summary"
CUSTOMER_TABLE = "analytics.customer_summary"

GROUPS = {
    "product": Report(PRODUCT_TABLE, "product_name", PERFORMANCE, PRODUCT_FIELDS),
    "department": Report("analytics.gold_department_performance", "department", DEPT_METRICS,
                         {**DEPT_METRICS, "department": "department"}),
    "aisle": Report(PRODUCT_TABLE, "aisle", {
        "products": "COUNT_BIG(*)", "order_lines": "SUM(total_orders)",
        "reorders": "SUM(total_reorders)",
        "reorder_pct": "SUM(CAST(total_reorders AS float)) / SUM(total_orders)",
    }, PRODUCT_FIELDS, "aisle"),
    "segment": Report(CUSTOMER_TABLE, "segment", CUSTOMER_METRICS, CUSTOMER_FIELDS, "segment"),
    "basket_size": Report(BASKET_TABLE, "basket_size",
                          {"orders": "total_orders", "order_pct": "share_pct / 100.0"}, BASKET_FIELDS),
}

# The order histogram needs frequency weights for both means and medians.
OVERALL = (
    Report(PRODUCT_TABLE, "", {"products": "COUNT_BIG(*)"}, PRODUCT_FIELDS),
    Report(CUSTOMER_TABLE, "", {**CUSTOMER_METRICS,
        "customer_pct": f"COUNT_BIG(*) * 1.0 / (SELECT COUNT_BIG(*) FROM {CUSTOMER_TABLE})"
    }, CUSTOMER_FIELDS),
    Report(BASKET_TABLE, "", {
        "orders": "COALESCE(SUM(total_orders), 0)",
        "order_pct": "COALESCE(SUM(share_pct), 0) / 100.0",
        "mean_size": "SUM(CAST(basket_size AS float) * total_orders) / NULLIF(SUM(total_orders), 0)",
        "median_size": "AVG(CAST(basket_size AS float))",
    }, {"basket_size": "basket_size"}),
)

LABELS = {"orders": "Orders", "reorders": "Reordered lines", "reorder_pct": "Reorder rate",
          "products": "Products", "order_lines": "Order lines", "customers": "Customers",
          "avg_orders": "Mean orders per customer", "avg_basket_size": "Mean customer basket size",
          "customer_pct": "Share of all customers", "order_pct": "Share of all orders",
          "mean_size": "Mean basket size", "median_size": "Median basket size"}
UNSUPPORTED = ("This report cannot combine those measures or filters. Try ranking products within "
               "a department, comparing departments or counting customers or orders.")


@dataclass(frozen=True)
class Query:
    sql: str
    params: tuple
    heading: str
    metric: str
    group_by: str

    def render(self, rows):
        def number(value):
            if value is None:
                return "No matching data"
            if self.metric.endswith("_pct"):
                return f"{value:.2%}"
            return f"{value:,}" if isinstance(value, int) else f"{value:,.2f}"

        if self.group_by == "overall":
            return f"{self.heading} — {number(rows[0][0])}"
        lines = [self.heading]
        for name, value in rows:
            lines.append(f"{name} — {number(value)}")
        if not rows:
            lines.append("No matching rows.")
        return "\n".join(lines)


def filter_value(field, op, value):
    if not isinstance(value, str) or not value.strip() or len(value) > 160 or not value.isprintable():
        raise ValueError("Invalid filter value.")
    if field in ("department", "product", "aisle"):
        if op != "=":
            raise ValueError("Use an exact name for this filter.")
        return value.strip()
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError("Expected a nonnegative number.")
    if field in ("reorder_pct", "avg_basket_size"):
        n = float(value)
        if not math.isfinite(n) or n > (100 if field == "reorder_pct" else 2147483647):
            raise ValueError("Filter value out of range.")
        return n / 100 if field == "reorder_pct" else n
    if "." in value or int(value) > 2147483647:
        raise ValueError("Expected a whole number in range.")
    return int(value)


def compile_plan(plan):
    if not isinstance(plan, dict) or set(plan) != {"group_by", "metric", "filters", "direction", "limit"}:
        raise ValueError("Invalid report plan.")
    group, metric, direction = plan["group_by"], plan["metric"], plan["direction"]
    limit, filters = plan["limit"], plan["filters"]
    if not all(type(x) is str for x in (group, metric, direction)) or direction not in ("asc", "desc"):
        raise ValueError("Invalid dimension, measure or direction.")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Request between 1 and 100 rows.")
    if not isinstance(filters, list) or len(filters) > 6:
        raise ValueError("Use at most six filters.")
    report = GROUPS.get(group)
    if group == "overall":
        report = next((r for r in OVERALL if metric in r.metrics), None)
    if report is None or metric not in report.metrics:
        raise ValueError(UNSUPPORTED)
    conditions, params, descriptions = [], [], []
    for item in filters:
        if not isinstance(item, dict) or set(item) != {"field", "op", "value"}:
            raise ValueError("Invalid filter.")
        field, op, raw = item["field"], item["op"], item["value"]
        if type(field) is not str or field not in report.fields or op not in ("=", ">", "<", ">=", "<="):
            raise ValueError(UNSUPPORTED)
        params.append(filter_value(field, op, raw))
        conditions.append(f"{report.fields[field]} {op} ?")
        descriptions.append(f"{field.replace('_', ' ')} {op} {raw}" + ("%" if field == "reorder_pct" else ""))
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    expr = report.metrics[metric]
    heading = LABELS[metric]
    if group != "overall":
        # Only identifiers from the report catalogue and a bounded integer reach the SQL text.
        sql = f"SELECT TOP ({limit}) {report.dimension}, {expr} AS measure FROM {report.table}{where}"
        if report.group:
            sql += f" GROUP BY {report.group}"
        sql += f" ORDER BY measure {direction.upper()}, {report.dimension}"
        if group == "product":
            sql += ", product_id"
        heading += f" by {group.replace('_', ' ')} ({direction}, up to {limit})"
    elif metric == "median_size":
        sql = f"""WITH sizes AS (
    SELECT basket_size, total_orders,
           SUM(total_orders) OVER (ORDER BY basket_size) AS running,
           SUM(total_orders) OVER () AS n
    FROM {report.table}{where}
)
SELECT {expr} FROM sizes
WHERE running >= (n + 1) / 2 AND running - total_orders < (n + 2) / 2"""
    else:
        sql = f"SELECT {expr} FROM {report.table}{where}"
    if descriptions:
        heading += " | " + ", ".join(descriptions)
    return Query(sql, tuple(params), heading, metric, group)
