"""Central configuration, Indian e-commerce catalog (MRP/GST), and feature schema."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
PROCESSED_DATA_DIR = DATA_DIR / "processed"
LIVE_EVENTS_DIR = DATA_DIR / "live_events"
MODELS_DIR = BASE_DIR / "models"

for _dir in (RAW_DATA_DIR, PROCESSED_DATA_DIR, LIVE_EVENTS_DIR, MODELS_DIR):
    _dir.mkdir(parents=True, exist_ok=True)

DEFAULT_SQLITE_URL = f"sqlite:///{(DATA_DIR / 'pricepulse.db').as_posix()}"
DATABASE_URL = os.getenv("DATABASE_URL", DEFAULT_SQLITE_URL)

# Open-Meteo default coordinates (Bengaluru e-commerce hub, configurable via env)
WEATHER_LAT = float(os.getenv("PRICEPULSE_LAT", "12.9716"))
WEATHER_LON = float(os.getenv("PRICEPULSE_LON", "77.5946"))
WEATHER_CITY = os.getenv("PRICEPULSE_CITY", "Bengaluru")

# Initial Indian E-Commerce product catalog (INR ₹, GST-inclusive selling prices)
# NOTE: true_elasticity & base_demand parameterize the synthetic market simulator
# so we can validate planted-truth recovery; ML/DML models estimate strictly from data.
PRODUCT_CATALOG = [
    {
        "product_id": "P101",
        "name": "Wireless ANC Headphones",
        "category": "Audio",
        "current_price": 2000.0,
        "cost_price": 1200.0,
        "min_price": 1440.0,
        "max_price": 2599.0,
        "mrp": 2999.0,
        "gst_rate": 0.18,
        "max_change_pct": 0.15,
        "max_daily_changes": 2,
        "base_demand": 22.0,
        "true_elasticity": -1.75,
        "initial_inventory": 180,
        "competitor_price": 1850.0,
        "is_essential": False,
    },
    {
        "product_id": "P102",
        "name": "AMOLED Fitness Smartwatch",
        "category": "Wearables",
        "current_price": 3500.0,
        "cost_price": 2150.0,
        "min_price": 2580.0,
        "max_price": 4499.0,
        "mrp": 4999.0,
        "gst_rate": 0.18,
        "max_change_pct": 0.15,
        "max_daily_changes": 2,
        "base_demand": 15.0,
        "true_elasticity": -1.45,
        "initial_inventory": 135,
        "competitor_price": 3320.0,
        "is_essential": False,
    },
    {
        "product_id": "P103",
        "name": "Mechanical RGB Keyboard",
        "category": "Peripherals",
        "current_price": 1200.0,
        "cost_price": 680.0,
        "min_price": 820.0,
        "max_price": 1649.0,
        "mrp": 1999.0,
        "gst_rate": 0.18,
        "max_change_pct": 0.15,
        "max_daily_changes": 2,
        "base_demand": 28.0,
        "true_elasticity": -1.25,
        "initial_inventory": 210,
        "competitor_price": 1290.0,
        "is_essential": False,
    },
    {
        "product_id": "P104",
        "name": "Pro Wireless Gaming Mouse",
        "category": "Peripherals",
        "current_price": 1499.0,
        "cost_price": 820.0,
        "min_price": 990.0,
        "max_price": 1999.0,
        "mrp": 2299.0,
        "gst_rate": 0.18,
        "max_change_pct": 0.15,
        "max_daily_changes": 2,
        "base_demand": 24.0,
        "true_elasticity": -1.55,
        "initial_inventory": 165,
        "competitor_price": 1450.0,
        "is_essential": False,
    },
    {
        "product_id": "P105",
        "name": "7-in-1 USB-C Workstation Hub",
        "category": "Accessories",
        "current_price": 999.0,
        "cost_price": 510.0,
        "min_price": 620.0,
        "max_price": 1399.0,
        "mrp": 1599.0,
        "gst_rate": 0.18,
        "max_change_pct": 0.15,
        "max_daily_changes": 2,
        "base_demand": 31.0,
        "true_elasticity": -1.10,
        "initial_inventory": 240,
        "competitor_price": 960.0,
        "is_essential": False,
    },
    {
        "product_id": "P106",
        "name": "Studio Condenser USB Mic",
        "category": "Audio",
        "current_price": 2799.0,
        "cost_price": 1650.0,
        "min_price": 1980.0,
        "max_price": 3599.0,
        "mrp": 3999.0,
        "gst_rate": 0.18,
        "max_change_pct": 0.15,
        "max_daily_changes": 2,
        "base_demand": 12.0,
        "true_elasticity": -1.85,
        "initial_inventory": 95,
        "competitor_price": 2690.0,
        "is_essential": False,
    },
]

FEATURE_COLUMNS = [
    "current_price",
    "competitor_price",
    "price_difference",
    "price_ratio",
    "category_avg_price",
    "category_price_rel",
    "mrp_headroom",
    "lag_1",
    "lag_7",
    "rolling_mean_7",
    "rolling_std_7",
    "inventory_level",
    "inventory_ratio",
    "views",
    "cart_additions",
    "conversion_rate",
    "hour",
    "day_of_week",
    "is_weekend",
    "is_payday",
    "cod_share",
    "temperature",
    "discount_percentage",
    "holiday",
]

# Monotone constraints aligned strictly to ["product_id", *FEATURE_COLUMNS]:
# current_price (-1), price_difference (-1), price_ratio (-1), discount_percentage (+1)
MONOTONE_CONSTRAINTS_MAP = {
    "current_price": -1,
    "price_difference": -1,
    "price_ratio": -1,
    "category_price_rel": -1,
    "mrp_headroom": 1,
    "discount_percentage": 1,
}
