"""Adapter for ingesting real M5 Forecasting / UCI Online Retail datasets when provided."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from src.config import PRODUCT_CATALOG, RAW_DATA_DIR


def load_real_retail_backbone() -> tuple[pd.DataFrame | None, dict[str, Any]]:
    """Load real M5 or UCI Online Retail CSVs from data/raw/ if available.

    When real public datasets are placed in `data/raw/m5_sales.csv` or
    `data/raw/online_retail.csv`, this loader normalizes timestamps, prices, and
    quantities and marks `data_source='real_historical'` while keeping competitor
    signals explicitly separated (`synthetic_enriched`).
    """
    m5_path: Path = RAW_DATA_DIR / "m5_sales.csv"
    uci_path: Path = RAW_DATA_DIR / "online_retail.csv"

    if m5_path.exists():
        df = pd.read_csv(m5_path)
        if {"date", "item_id", "sell_price", "sales"}.issubset(df.columns):
            norm = df.rename(
                columns={
                    "date": "timestamp",
                    "item_id": "product_id",
                    "sell_price": "price",
                    "sales": "units_sold",
                }
            )
            norm["data_source"] = "real_m5"
            return norm, {"backbone": "M5 Forecasting (Walmart)", "path": str(m5_path), "rows": len(norm)}

    if uci_path.exists():
        df = pd.read_csv(uci_path)
        if {"InvoiceDate", "StockCode", "UnitPrice", "Quantity"}.issubset(df.columns):
            valid = df[(df["Quantity"] > 0) & (df["UnitPrice"] > 0)].copy()
            valid["timestamp"] = pd.to_datetime(valid["InvoiceDate"], errors="coerce")
            valid = valid.dropna(subset=["timestamp"])
            top_codes = valid["StockCode"].value_counts().head(len(PRODUCT_CATALOG)).index.tolist()
            code_map = {code: PRODUCT_CATALOG[i]["product_id"] for i, code in enumerate(top_codes)}
            valid = valid[valid["StockCode"].isin(top_codes)].copy()
            valid["product_id"] = valid["StockCode"].map(code_map)
            valid["price"] = valid["UnitPrice"].astype(float) * 85.0  # GBP->INR scale
            valid["units_sold"] = valid["Quantity"].astype(int)
            valid["data_source"] = "real_uci_retail"
            return valid[["timestamp", "product_id", "price", "units_sold", "data_source"]], {
                "backbone": "UCI Online Retail",
                "path": str(uci_path),
                "rows": len(valid),
            }

    return None, {
        "backbone": "Planted-Truth Market Simulator (No local M5/UCI CSV found in data/raw/)",
        "path": None,
        "rows": 0,
    }
