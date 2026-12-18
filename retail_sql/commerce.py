"""Build product, department and basket aggregates from prior orders only."""
from .data import ROOT

PRODUCTS = "gold_product_performance"
DEPARTMENTS = "gold_department_performance"
BASKETS = "gold_basket_summary"
COLUMNS = {
    DEPARTMENTS: "department_id department distinct_products total_orders total_order_lines "
                 "total_reorders reorder_ratio".split(),
    PRODUCTS: "product_id product_name department_id department aisle total_orders "
              "total_reorders reorder_ratio".split(),
    BASKETS: "basket_size total_orders share_pct".split(),
}


def read_commerce(lake=ROOT / "lakehouse_data"):
    from deltalake import DeltaTable

    catalog = DeltaTable(str(lake / "silver_products")).to_pandas(engine="datafusion")
    lines = DeltaTable(str(lake / "silver_order_lines_prior"))
    batches = lines.to_pyarrow_dataset().to_batches(
        columns=["order_id", "product_id", "reordered"], batch_size=262_144,
        batch_readahead=2, fragment_readahead=1)
    return aggregate(catalog, batches, lines.count())


def aggregate(catalog, batches, line_count):
    """Keep one sortable integer per line instead of loading the wide Silver table."""
    import numpy as np
    import pandas as pd

    catalog = catalog[["product_id", "product_name", "department_id", "department", "aisle"]]
    if not line_count or catalog.empty or catalog.isna().any().any() or not catalog.product_id.is_unique:
        raise ValueError("Missing order lines or invalid product catalog")
    departments = catalog[["department_id", "department"]].drop_duplicates()
    if not departments.department_id.is_unique or not departments.department.is_unique:
        raise ValueError("Conflicting department names or IDs")
    ids = pd.Index(catalog.product_id)
    width = len(ids)
    pairs = np.empty(line_count, dtype=np.int64)
    orders = np.zeros(width, dtype=np.int64)
    reorders = np.zeros_like(orders)
    offset = 0
    for batch in batches:
        if any(col.null_count for col in batch.columns):
            raise ValueError("Null order ID, product ID or reorder flag")
        order = batch.column("order_id").to_numpy()
        product = ids.get_indexer(batch.column("product_id").to_numpy())
        flag = batch.column("reordered").to_numpy()
        if (order <= 0).any() or (product < 0).any() or not ((flag == 0) | (flag == 1)).all():
            raise ValueError("Invalid order ID, unknown product or invalid reorder flag")
        # Silver order IDs are int32. Map products to dense column positions so
        # divmod recovers both IDs even when the catalog has gaps.
        pairs[offset:offset + len(batch)] = order.astype(np.int64) * width + product
        offset += len(batch)
        orders += np.bincount(product, minlength=width)
        reorders += np.bincount(product[flag == 1], minlength=width)
    if offset != line_count:
        raise ValueError("Incomplete Silver scan")

    dept_codes = pd.Index(departments.department_id).get_indexer(catalog.department_id)
    histogram, dept_orders = count_baskets(pairs, dept_codes, len(departments))
    products = catalog.assign(total_orders=orders, total_reorders=reorders)
    products = products.loc[products.total_orders > 0].copy()
    products["reorder_ratio"] = products.total_reorders / products.total_orders
    totals = products.groupby("department_id").agg(
        distinct_products=("product_id", "size"), total_order_lines=("total_orders", "sum"),
        total_reorders=("total_reorders", "sum"))
    departments = departments.assign(total_orders=dept_orders).join(totals, on="department_id", how="inner")
    departments["reorder_ratio"] = departments.total_reorders / departments.total_order_lines
    sizes = np.flatnonzero(histogram)
    baskets = pd.DataFrame({"basket_size": sizes, "total_orders": histogram[sizes]})
    baskets["share_pct"] = baskets.total_orders * 100 / histogram.sum()
    if sizes @ histogram[sizes] != line_count or departments.total_order_lines.sum() != line_count:
        raise ValueError("Inconsistent order line totals")
    return {PRODUCTS: products, DEPARTMENTS: departments, BASKETS: baskets}


def count_baskets(pairs, dept_codes, department_count, chunk_size=1_000_000):
    """Sort encoded pairs in place and count each department once per basket."""
    import numpy as np

    width = len(dept_codes)
    pairs.sort()
    if (pairs[1:] == pairs[:-1]).any():
        raise ValueError("Duplicate order and product pair")
    dept_orders = np.zeros(department_count, dtype=np.int64)
    histogram = np.zeros(width + 1, dtype=np.int64)
    start = 0
    while start < len(pairs):
        # End at an order boundary, even when a basket spans files or batches.
        last_order = pairs[min(start + chunk_size, len(pairs)) - 1] // width
        end = pairs.searchsorted((last_order + 1) * width)
        order, product = np.divmod(pairs[start:end], width)
        _, sizes = np.unique(order, return_counts=True)
        histogram += np.bincount(sizes, minlength=len(histogram))
        unique_departments = np.unique(order * department_count + dept_codes[product])
        dept_orders += np.bincount(unique_departments % department_count, minlength=department_count)
        start = end
    return histogram, dept_orders
