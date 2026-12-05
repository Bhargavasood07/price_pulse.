"""Leakage-free feature engineering pipeline with cross-SKU & Indian market signals."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.config import FEATURE_COLUMNS, PROCESSED_DATA_DIR, PRODUCT_CATALOG

_CATALOG_MAP = {p["product_id"]: p for p in PRODUCT_CATALOG}


def engineer_features(df: pd.DataFrame, drop_na: bool = True, save_csv: bool = False) -> pd.DataFrame:
    """Create strict causal lag, rolling, cross-product, MRP, and Indian calendar features.

    All lag and rolling demand statistics use `.shift(1)` so no target information
    from the prediction timestamp leaks into the feature matrix.
    """
    if df.empty:
        return df.copy()

    feat = df.sort_values(["product_id", "timestamp"]).copy()
    feat["timestamp"] = pd.to_datetime(feat["timestamp"])

    if "category" not in feat.columns:
        feat["category"] = feat["product_id"].map(lambda pid: _CATALOG_MAP.get(pid, {}).get("category", "General"))

    mrp_series = feat["product_id"].map(lambda pid: _CATALOG_MAP.get(pid, {}).get("mrp", 5000.0))

    grp = feat.groupby("product_id")["units_sold"]
    feat["lag_1"] = grp.shift(1)
    feat["lag_7"] = grp.shift(7)
    feat["rolling_mean_7"] = grp.transform(lambda s: s.shift(1).rolling(7, min_periods=1).mean())
    feat["rolling_std_7"] = grp.transform(lambda s: s.shift(1).rolling(7, min_periods=1).std()).fillna(0.0)

    feat["current_price"] = feat["price"].astype(float)
    feat["price_difference"] = feat["current_price"] - feat["competitor_price"]
    feat["price_ratio"] = feat["current_price"] / np.maximum(feat["competitor_price"], 1.0)
    feat["mrp_headroom"] = np.maximum(mrp_series - feat["current_price"], 0.0)

    # Cross-product category price context for substitution / cannibalization modeling
    cat_avg = feat.groupby(["timestamp", "category"])["current_price"].transform("mean")
    feat["category_avg_price"] = cat_avg.fillna(feat["current_price"])
    feat["category_price_rel"] = feat["current_price"] / np.maximum(feat["category_avg_price"], 1.0)

    feat["inventory_level"] = feat["inventory"].astype(float)
    rolling_inv_base = feat.groupby("product_id")["inventory_level"].transform(
        lambda s: s.shift(1).rolling(14, min_periods=1).mean()
    )
    feat["inventory_ratio"] = feat["inventory_level"] / np.maximum(rolling_inv_base.fillna(100.0), 1.0)

    feat["conversion_rate"] = feat["cart_additions"] / np.maximum(feat["views"], 1.0)
    feat["hour"] = feat["timestamp"].dt.hour
    feat["day_of_week"] = feat["timestamp"].dt.dayofweek
    feat["is_weekend"] = (feat["day_of_week"] >= 5).astype(int)

    if "payday_window" in feat.columns:
        feat["is_payday"] = feat["payday_window"].fillna(0).astype(int)
    else:
        feat["is_payday"] = ((feat["timestamp"].dt.day <= 5) | (feat["timestamp"].dt.day >= 28)).astype(int)

    feat["cod_share"] = feat["cod_share"].fillna(0.42).astype(float) if "cod_share" in feat.columns else 0.42
    feat["discount_percentage"] = feat["discount"].astype(float)

    if drop_na:
        feat = feat.dropna(subset=FEATURE_COLUMNS + ["units_sold"]).reset_index(drop=True)

    if save_csv:
        feat.to_csv(PROCESSED_DATA_DIR / "features.csv", index=False)

    return feat


def build_single_feature_vector(
    recent_units: list[float],
    recent_inventories: list[float],
    candidate_price: float,
    competitor_price: float,
    inventory_level: float,
    views: int,
    cart_additions: int,
    temperature: float,
    discount_percentage: float,
    holiday: int,
    category_avg_price: float | None = None,
    mrp: float = 5000.0,
    cod_share: float = 0.42,
    timestamp: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Construct a single-row feature DataFrame for real-time price-sweep or What-If inference."""
    ts = timestamp or pd.Timestamp.now("UTC").tz_localize(None)
    units_arr = [float(x) for x in recent_units if x is not None] or [15.0]
    inv_arr = [float(x) for x in recent_inventories if x is not None] or [max(inventory_level, 100.0)]

    lag_1 = units_arr[-1]
    lag_7 = units_arr[-7] if len(units_arr) >= 7 else float(np.mean(units_arr))
    window_7 = units_arr[-7:]
    rolling_mean_7 = float(np.mean(window_7))
    rolling_std_7 = float(np.std(window_7, ddof=1)) if len(window_7) > 1 else 0.0

    inv_base = float(np.mean(inv_arr[-14:])) if inv_arr else max(inventory_level, 1.0)
    cat_avg = float(category_avg_price) if category_avg_price is not None else float(candidate_price)

    row = {
        "current_price": float(candidate_price),
        "competitor_price": float(competitor_price),
        "price_difference": float(candidate_price - competitor_price),
        "price_ratio": float(candidate_price / max(competitor_price, 1.0)),
        "category_avg_price": cat_avg,
        "category_price_rel": float(candidate_price / max(cat_avg, 1.0)),
        "mrp_headroom": float(max(mrp - candidate_price, 0.0)),
        "lag_1": lag_1,
        "lag_7": lag_7,
        "rolling_mean_7": rolling_mean_7,
        "rolling_std_7": rolling_std_7,
        "inventory_level": float(inventory_level),
        "inventory_ratio": float(inventory_level / max(inv_base, 1.0)),
        "views": float(views),
        "cart_additions": float(cart_additions),
        "conversion_rate": float(cart_additions / max(views, 1)),
        "hour": int(ts.hour),
        "day_of_week": int(ts.dayofweek),
        "is_weekend": int(ts.dayofweek >= 5),
        "is_payday": int(ts.day <= 5 or ts.day >= 28),
        "cod_share": float(cod_share),
        "temperature": float(temperature),
        "discount_percentage": float(discount_percentage),
        "holiday": int(holiday),
    }
    return pd.DataFrame([row], columns=FEATURE_COLUMNS)
