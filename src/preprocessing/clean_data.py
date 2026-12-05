"""Data cleaning, validation, and anomaly filtering for PricePulse AI."""

from __future__ import annotations

import pandas as pd

from src.config import PROCESSED_DATA_DIR


def clean_sales_dataframe(df: pd.DataFrame, save_processed: bool = False) -> pd.DataFrame:
    """Validate, deduplicate, align timestamps, and filter invalid pricing records."""
    if df.empty:
        return df.copy()

    cleaned = df.copy()
    cleaned["timestamp"] = pd.to_datetime(cleaned["timestamp"], errors="coerce", utc=False)
    cleaned = cleaned.dropna(subset=["product_id", "timestamp"])

    numeric_cols = [
        "price",
        "cost_price",
        "competitor_price",
        "units_sold",
        "stockout_units",
        "inventory",
        "views",
        "cart_additions",
        "temperature",
        "discount",
        "holiday",
        "payday_window",
        "cod_share",
    ]
    for col in numeric_cols:
        if col in cleaned.columns:
            cleaned[col] = pd.to_numeric(cleaned[col], errors="coerce")

    cleaned = cleaned.dropna(subset=["price", "competitor_price", "units_sold"])
    cleaned = cleaned[(cleaned["price"] > 0) & (cleaned["competitor_price"] > 0)]
    cleaned = cleaned[cleaned["units_sold"] >= 0]

    # Remove extreme price sensor anomalies (> 5x or < 0.1x median per product)
    medians = cleaned.groupby("product_id")["price"].transform("median")
    cleaned = cleaned[(cleaned["price"] <= medians * 5.0) & (cleaned["price"] >= medians * 0.1)]

    cleaned = (
        cleaned.drop_duplicates(subset=["product_id", "timestamp"], keep="last")
        .sort_values(["product_id", "timestamp"])
        .reset_index(drop=True)
    )

    default_ints = {"inventory": 0, "views": 0, "cart_additions": 0, "holiday": 0, "stockout_units": 0, "payday_window": 0}
    for col, default_val in default_ints.items():
        series = cleaned[col] if col in cleaned.columns else pd.Series(default_val, index=cleaned.index)
        cleaned[col] = series.fillna(default_val).clip(lower=0).astype(int)

    temp_series = cleaned["temperature"] if "temperature" in cleaned.columns else pd.Series(25.0, index=cleaned.index)
    cleaned["temperature"] = temp_series.fillna(25.0).astype(float)

    disc_series = cleaned["discount"] if "discount" in cleaned.columns else pd.Series(0.0, index=cleaned.index)
    cleaned["discount"] = disc_series.fillna(0.0).clip(lower=0.0, upper=90.0).astype(float)

    cod_series = cleaned["cod_share"] if "cod_share" in cleaned.columns else pd.Series(0.42, index=cleaned.index)
    cleaned["cod_share"] = cod_series.fillna(0.42).clip(lower=0.0, upper=1.0).astype(float)

    if save_processed:
        cleaned.to_csv(PROCESSED_DATA_DIR / "cleaned_sales.csv", index=False)

    return cleaned
