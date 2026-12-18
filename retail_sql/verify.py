"""Check reporting permissions and the known Instacart snapshot through the agent login."""
from .commerce import COLUMNS as COMMERCE
from .db import READER, connect


def verify_commerce(db):
    products = tuple(db.execute("""
        SELECT COUNT(*), SUM(total_orders), SUM(total_reorders),
               MAX(CASE WHEN product_id=24852 AND product_name=N'Banana' THEN total_orders END)
        FROM analytics.gold_product_performance""").fetchone())
    departments = tuple(db.execute("""
        SELECT COUNT(*), SUM(distinct_products), SUM(total_order_lines), SUM(total_reorders),
               MAX(CASE WHEN department=N'produce' THEN total_orders END)
        FROM analytics.gold_department_performance""").fetchone())
    baskets = tuple(db.execute("""
        SELECT COUNT(*), SUM(total_orders), SUM(basket_size * total_orders),
               MAX(CASE WHEN basket_size=5 THEN total_orders END), SUM(share_pct)
        FROM analytics.gold_basket_summary""").fetchone())
    if (products != (49677, 32434489, 19126536, 472565)
            or departments != (21, *products[:3], 2409320)
            or baskets[:4] != (113, 3214874, products[1], 228330)
            or abs(baskets[4] - 100) > 1e-8):
        raise RuntimeError(f"Unexpected prior-order snapshot: {products}, {departments}, {baskets}")
    print(f"Verified {products[0]:,} products, {departments[0]} departments, "
          f"{baskets[0]} basket sizes, {baskets[1]:,} orders and {products[1]:,} order lines.")


def verify():
    with connect() as db:
        login, sysadmin, owner = db.execute(
            "SELECT SUSER_SNAME(), IS_SRVROLEMEMBER('sysadmin'), IS_MEMBER('db_owner')"
        ).fetchone()
        if (login, sysadmin, owner) != (READER, 0, 0):
            raise RuntimeError("Expected an unprivileged retail_agent connection")
        readable = ("customer_summary", "gold_customer_segment_profiles", *COMMERCE)
        for obj in (*readable, "gold_customer_features", "gold_customer_segments"):
            allowed = {r[0] for r in db.execute(
                "SELECT permission_name FROM sys.fn_my_permissions(?, 'OBJECT')",
                "analytics." + obj)}
            expected = {"SELECT"} if obj in readable else set()
            if allowed != expected:
                raise RuntimeError(f"Unexpected {obj} permissions: {allowed}")
        counts = tuple(db.execute("""
            SELECT COUNT(*), SUM(CASE WHEN total_orders >= 30 AND reorder_ratio >= 0.6
                                 THEN 1 ELSE 0 END)
            FROM analytics.customer_summary""").fetchone())
        profiles = db.execute("""
            SELECT cluster, customers FROM analytics.gold_customer_segment_profiles
            ORDER BY cluster""").fetchall()
        if counts != (206209, 22932) or [tuple(row) for row in profiles] != [
            (1, 52720), (2, 62816), (3, 38646), (4, 52027)
        ]:
            raise RuntimeError(f"Unexpected snapshot: {counts}, {profiles}")
        print(f"Verified {login} permissions, {counts[0]:,} customers, "
              f"{len(profiles)} segments and {counts[1]:,} qualifying customers.")
        verify_commerce(db)


if __name__ == "__main__":
    verify()
