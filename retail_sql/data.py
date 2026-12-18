"""Read the current Delta snapshot and validate notebook 06 exports before uploading."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEATURES = "gold_customer_features"
SEGMENTS = "gold_customer_segments"
PROFILES = "gold_customer_segment_profiles"
COLUMNS = {
    FEATURES: "user_id total_orders total_products distinct_products avg_basket_size "
              "max_basket_size reorder_ratio distinct_aisles distinct_departments "
              "avg_days_between_orders max_days_between_orders".split(),
    PROFILES: "cluster segment customers share_pct total_orders avg_basket_size "
              "reorder_ratio mean_silhouette_sq negative_pct".split(),
    SEGMENTS: "user_id cluster segment silhouette_sq".split(),
}


def read_gold():
    import pandas as pd
    from deltalake import DeltaTable

    lake = ROOT / "lakehouse_data"
    frames = {FEATURES: DeltaTable(str(lake / FEATURES)).to_pandas(engine="datafusion")}
    for name in (PROFILES, SEGMENTS):
        frames[name] = pd.read_csv(lake / "segmentation" / f"{name}.csv")
    for name, columns in COLUMNS.items():
        df = frames[name] = frames[name][columns]
        if df.empty or df.isna().any().any() or not df[columns[0]].is_unique:
            raise ValueError(f"Empty, incomplete or duplicate records in {name}")
    customers = frames[FEATURES].merge(frames[SEGMENTS], on="user_id", validate="1:1")
    if len(customers) != len(frames[FEATURES]) or len(customers) != len(frames[SEGMENTS]):
        raise ValueError("Gold and segmentation customer IDs differ")
    groups = customers.groupby(["cluster", "segment"])
    profiles = frames[PROFILES].set_index(["cluster", "segment"]).sort_index()
    expected = groups[["total_orders", "avg_basket_size", "reorder_ratio"]].mean()
    expected["customers"] = groups.size()
    expected["share_pct"] = groups.size() * 100 / len(customers)
    expected["mean_silhouette_sq"] = groups.silhouette_sq.mean()
    expected["negative_pct"] = customers.silhouette_sq.lt(0).groupby(
        [customers.cluster, customers.segment]).mean() * 100
    pd.testing.assert_frame_equal(profiles[expected.columns], expected, check_dtype=False,
                                  rtol=1e-7, atol=1e-8)
    return frames
