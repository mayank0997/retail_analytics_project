"""Ask a single question or start an interactive Qwen retail analytics session."""
import argparse
import math
import re

import pyodbc

from .data import ROOT
from .db import connect

from .planner import check_scope, grounded_plan, normalize
from .reports import compile_plan

HELP = ("Try a customer count, a segment comparison, 'What is the most common basket size?' "
        "or 'Which product was ordered the most?'")
PRODUCT_RANKING = re.compile(
    r"(?:(?:what is|what's|what are|which is|which are|show me|show|list|give me) )?(?:the )?"
    r"(?:top )?(?:(?P<limit>\d+) )?"
    r"(?:(?:most (?:frequently )?(?:ordered|purchased|bought|sold|popular)|"
    r"(?:best|top|highest)[ -]selling) )?"
    r"(?P<noun>products?|items?)"
    r"(?: by (?:the )?(?:number of |total )?(?:units(?: sold)?|orders|order count|quantity sold))?"
)
PRODUCT_QUESTION = re.compile(
    r"(?:what|which) (?:product|item) (?:"
    r"(?:was |is |has been )?(?:ordered|purchased|bought|sold|sells) (?:the )?most(?: units| often| frequently)?|"
    r"(?:is|was) (?:the )?most (?:frequently )?(?:ordered|purchased|bought)|"
    r"(?:has|had) the (?:most|highest number of) (?:orders|units sold)|"
    r"(?:appears|appeared) in (?:the )?most orders)"
)
BASKET_MODE = re.compile(
    r"(?:(?:what is|what's|show me|give me) )?(?:the )?"
    r"(?:(?:most common|most frequent|modal) basket size|mode of (?:the )?basket size|"
    r"basket size mode|(?:what|which) basket size is (?:the )?most (?:common|frequent))"
    r"(?: overall| across all (?:prior )?orders)?"
)


def plan(question):
    # Keep the full profile comparison for the original unfiltered question.
    if re.fullmatch(r"(?:compare (?:all )?(?:customer )?segments|which segment has the "
                    r"(?:highest|largest) (?:mean |average )?(?:reorder ratio|basket size))", question):
        return "compare_segments", {}
    if question == "how many customers are there":
        return "count_customers", {}
    if re.fullmatch(r"(?:what is |what's |show me )?(?:the )?(median|average|mean) basket size", question):
        metric = "median_size" if "median" in question else "mean_size"
        return "report", dict(group_by="overall", metric=metric, direction="desc", limit=1, filters=[])
    report = grounded_plan(question)
    if report["metric"] == "compare_segments":
        if report["group_by"] != "segment" or report["filters"]:
            raise ValueError("Full profiles cover all segments. Ask for one measure to filter customers.")
        return "compare_segments", {}
    return "report", report


def trace(sql, params, show_sql):
    if show_sql:
        print(sql.strip())
        if params:
            print("Parameters", params)


def validate(name, args):
    if not isinstance(args, dict):
        raise ValueError("Invalid tool parameters")
    if name not in {"compare_segments", "count_customers"} or args.keys() - {"min_orders", "min_reorder_pct"}:
        raise ValueError(HELP)
    orders = args.get("min_orders", 0)
    pct = args.get("min_reorder_pct", 0)
    if type(orders) is not int or not 0 <= orders <= 2147483647:
        raise ValueError("Expected a nonnegative integer order count")
    if type(pct) not in (float, int) or not 0 <= pct <= 100 or not math.isfinite(pct):
        raise ValueError("Expected a reorder percentage from 0 to 100")
    # Qwen sometimes includes the count tool's neutral defaults on comparisons.
    # Segment profiles are precomputed, so a real filter must never be dropped.
    if name == "compare_segments" and (orders or pct):
        raise ValueError("Segment comparisons cover the full population only.")


def query(name, args, *, show_sql=False):
    if name == "report":
        report = compile_plan(args)
        trace(report.sql, report.params, show_sql)
        with connect() as db:
            rows = db.execute(report.sql, *report.params).fetchall()
        return report.render(rows)
    validate(name, args)
    with connect() as db:
        if name == "count_customers":
            orders, pct = args.get("min_orders", 0), args.get("min_reorder_pct", 0)
            sql = """SELECT COUNT(*) FROM analytics.customer_summary
                WHERE total_orders >= ? AND reorder_ratio >= ?"""
            trace(sql, (orders, pct / 100), show_sql)
            count = db.execute(sql, orders, pct / 100).fetchval()
            return f"{count:,} customers (orders >= {orders}, reorder ratio >= {pct}%)."
        sql = """SELECT segment, customers, share_pct, total_orders, avg_basket_size,
                         reorder_ratio FROM analytics.gold_customer_segment_profiles
                         ORDER BY cluster"""
        trace(sql, (), show_sql)
        rows = db.execute(sql).fetchall()
    lines = [f"{'Segment':<34} {'Customers':>10} {'Share':>8} {'Orders':>8} {'Basket':>8} {'Reorder':>9}"]
    for segment, customers, share, orders, basket, ratio in rows:
        lines.append(f"{segment:<34} {customers:>10,} {share:>7.2f}% {orders:>8.2f} "
                     f"{basket:>8.2f} {ratio:>9.2%}")
    lines.append("Orders, basket size and reorder ratio are customer-level means.")
    for field, index in (("Most customers", 1), ("Most orders per customer", 3),
                         ("Largest average basket", 4), ("Highest mean reorder ratio", 5)):
        lines.append(f"{field} — {max(rows, key=lambda row: row[index])[0]}")
    return "\n".join(lines)


def prior_query(sql, *, products=False, show_sql=False):
    """Run an internal reporting query against the current local Delta snapshot."""
    from deltalake import DeltaTable, QueryBuilder
    from deltalake.exceptions import DeltaError

    trace(sql, (), show_sql)
    lake = ROOT / "lakehouse_data"
    try:
        query = QueryBuilder().register("lines", DeltaTable(str(lake / "silver_order_lines_prior")))
        if products:
            query.register("products", DeltaTable(str(lake / "silver_products")))
        return query.execute(sql).read_all().to_struct_array().to_pylist()
    except DeltaError as exc:
        raise ValueError("Check silver_order_lines_prior from notebook 03 and silver_products "
                         "from notebook 02.") from exc


def top_products(limit, *, show_sql=False):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Request between 1 and 100 products.")
    # Notebook 02 validates one row per (order_id, product_id). Aggregate IDs
    # before looking up names to avoid scanning millions of repeated strings.
    rows = prior_query(f"""
        WITH counts AS (
            SELECT product_id, COUNT(*) AS orders
            FROM lines WHERE product_id IS NOT NULL GROUP BY product_id
        ), ranked AS (
            SELECT *, RANK() OVER (ORDER BY orders DESC) AS position FROM counts
        )
        SELECT r.*, p.product_name FROM ranked r
        LEFT JOIN products p ON r.product_id = p.product_id
        WHERE position <= {limit} ORDER BY position, r.product_id
    """, products=True, show_sql=show_sql)
    if not rows:
        raise ValueError("No products found in prior orders.")
    result = []
    for row in rows:
        name = row["product_name"] or f"Product ID {row['product_id']}"
        unit = "order" if row["orders"] == 1 else "orders"
        result.append(f"{row['position']}. {name} — {row['orders']:,} prior {unit}")
    result.append("Each order counts once per product. The dataset has no quantities, "
                  "so actual units sold are unknown.")
    return "\n".join(result)


def basket_mode(*, show_sql=False):
    """Compute the mode from individual prior orders, which Gold averages cannot recover."""
    histogram = prior_query("""
        WITH baskets AS (
            SELECT user_id, order_id, COUNT(product_id) AS basket_size
            FROM lines GROUP BY user_id, order_id
        )
        SELECT basket_size, COUNT(*) AS orders FROM baskets
        GROUP BY basket_size ORDER BY orders DESC, basket_size
    """, show_sql=show_sql)
    if not histogram:
        raise ValueError("No prior orders found.")
    count = histogram[0]["orders"]
    total = sum(row["orders"] for row in histogram)
    sizes = [str(row["basket_size"]) for row in histogram if row["orders"] == count]
    label = "Most common basket size" if len(sizes) == 1 else "Most common basket sizes (tie)"
    unit = "product" if sizes == ["1"] else "products"
    each = " each" if len(sizes) > 1 else ""
    return (f"{label} — {', '.join(sizes)} {unit}. "
            f"{count:,} of {total:,} prior orders ({count / total:.2%}){each}.")


def ask(question, *, show_sql=False):
    if not question.strip() or len(question) > 500:
        raise ValueError("Ask a question between 1 and 500 characters.")
    text = normalize(question)
    if BASKET_MODE.fullmatch(text):
        return basket_mode(show_sql=show_sql)
    if "basket" in text and "segment" in text and re.search(r"\b(most common|most frequent|modal|mode)\b", text):
        raise ValueError("I can only report the most common basket size across all prior orders.")
    if PRODUCT_QUESTION.fullmatch(text):
        return top_products(1, show_sql=show_sql)
    ranking = PRODUCT_RANKING.fullmatch(text)
    if ranking and re.search(r"\b(top|most|selling|by)\b", text):
        default = 5 if ranking["noun"].endswith("s") else 1
        return top_products(int(ranking["limit"] or default), show_sql=show_sql)
    check_scope(text)
    return query(*plan(text), show_sql=show_sql)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show-sql", action="store_true", help="Print SQL and bound values before execution")
    parser.add_argument("question", nargs="?")
    args = parser.parse_args()
    while True:
        try:
            question = args.question if args.question is not None else input("Retail > ")
            if question.strip().lower() in {"exit", "quit"}:
                return
            print(ask(question, show_sql=args.show_sql))
        except (KeyboardInterrupt, EOFError):
            return
        except (ValueError, KeyError, OSError, pyodbc.Error) as exc:
            print(f"Could not answer: {exc}")
            if args.question is not None:
                raise SystemExit(1)
        if args.question is not None:
            return


if __name__ == "__main__":
    main()
