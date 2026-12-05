"""Synthetic historical e-commerce dataset generator with Indian retail drivers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from src.config import PRODUCT_CATALOG, RAW_DATA_DIR
from src.db import CompetitorPrice, GovernanceState, Inventory, Product, Sale, init_db


def _indian_festival_tag(day_idx: int, total_days: int) -> tuple[int, str | None, float]:
    """Label simulated Indian retail calendar events (Diwali, BBD, End-of-Season)."""
    if day_idx in {total_days // 3, total_days // 3 + 1}:
        return 1, "Big Billion Days", 1.52
    if day_idx in {(2 * total_days) // 3, (2 * total_days) // 3 + 1}:
        return 1, "Diwali Mega Sale", 1.62
    if day_idx == (4 * total_days) // 5:
        return 1, "End-of-Season Sale", 1.38
    return 0, None, 1.0


def generate_historical_dataset(
    days: int = 30,
    interval_minutes: int = 30,
    seed: int = 42,
    save_csv: bool = True,
) -> pd.DataFrame:
    """Generate multi-SKU Indian e-commerce time-series data with planted true elasticities.

    Includes MRP ceilings, GST-inclusive prices, Indian festival spikes, payday windows,
    COD vs prepaid mix, cross-product category substitution, and stockout tracking.
    """
    rng = np.random.default_rng(seed)
    end_dt = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    periods = int((days * 24 * 60) / interval_minutes)
    timestamps = [end_dt - timedelta(minutes=interval_minutes * i) for i in range(periods, 0, -1)]
    intervals_per_day = int((24 * 60) / interval_minutes)

    # Pre-generate competitor and price series per timestamp so cross-category price effects align
    prod_states = {
        p["product_id"]: {
            "comp_price": p["competitor_price"],
            "inventory": p["initial_inventory"],
        }
        for p in PRODUCT_CATALOG
    }
    catalog_by_cat: dict[str, list[dict]] = {}
    for p in PRODUCT_CATALOG:
        catalog_by_cat.setdefault(p["category"], []).append(p)

    rows: list[dict] = []
    for idx, ts in enumerate(timestamps):
        day_idx = idx // intervals_per_day
        hour = ts.hour + ts.minute / 60.0
        dow = ts.weekday()
        is_weekend = 1 if dow >= 5 else 0
        is_payday = 1 if (ts.day <= 5 or ts.day >= 28) else 0
        is_holiday, festival_name, fest_mult = _indian_festival_tag(day_idx, days)

        # First determine prices for all SKUs in this interval (allows cross-category relative price)
        tick_prices: dict[str, float] = {}
        tick_discounts: dict[str, float] = {}
        tick_comp: dict[str, float] = {}

        for prod in PRODUCT_CATALOG:
            pid = prod["product_id"]
            promo_cycle = (idx // 24) % 7 == 0 or (is_holiday and rng.random() < 0.65)
            discount_pct = float(rng.choice([5.0, 10.0, 15.0])) if promo_cycle else float(
                rng.choice([0.0, 0.0, 0.0, 3.0, 5.0])
            )
            noise_mult = rng.uniform(0.92, 1.08)
            raw_price = prod["current_price"] * noise_mult * (1.0 - discount_pct / 100.0)
            # Hard legal cap: never exceed MRP
            price = round(float(np.clip(raw_price, prod["min_price"], min(prod["max_price"], prod["mrp"]))), 2)
            tick_prices[pid] = price
            tick_discounts[pid] = discount_pct

            prev_comp = prod_states[pid]["comp_price"]
            comp_shock = rng.normal(0.0, 0.015)
            comp_price = round(
                float(
                    np.clip(
                        0.92 * prev_comp + 0.08 * prod["competitor_price"] * (1.0 + comp_shock),
                        prod["min_price"] * 0.9,
                        prod["mrp"],
                    )
                ),
                2,
            )
            prod_states[pid]["comp_price"] = comp_price
            tick_comp[pid] = comp_price

        temperature = round(25.5 + 4.5 * np.sin((hour - 9.0) * np.pi / 12.0) + rng.normal(0, 0.8), 1)
        diurnal = 0.65 + 0.55 * np.exp(-((hour - 19.5) ** 2) / 22.0) + 0.25 * np.exp(-((hour - 12.5) ** 2) / 14.0)

        for prod in PRODUCT_CATALOG:
            pid = prod["product_id"]
            price = tick_prices[pid]
            comp_price = tick_comp[pid]
            discount_pct = tick_discounts[pid]

            # Category sibling price index (cross-elasticity / substitution)
            siblings = [tick_prices[s["product_id"]] for s in catalog_by_cat[prod["category"]] if s["product_id"] != pid]
            cat_avg = float(np.mean(siblings)) if siblings else price
            cross_sub_effect = (cat_avg / max(price, 1.0)) ** 0.22

            weekend_mult = 1.18 if is_weekend else 1.0
            payday_mult = 1.12 if is_payday else 1.0
            weather_mult = 1.0 + 0.012 * (temperature - 25.0)
            price_effect = (price / prod["current_price"]) ** prod["true_elasticity"]
            comp_ratio_effect = (comp_price / price) ** 0.85

            expected_demand = (
                prod["base_demand"]
                * diurnal
                * weekend_mult
                * payday_mult
                * fest_mult
                * weather_mult
                * price_effect
                * comp_ratio_effect
                * cross_sub_effect
            )
            units_uncapped = int(rng.poisson(max(expected_demand, 0.5)))

            inv = prod_states[pid]["inventory"]
            if inv < 35:
                inv += int(prod["initial_inventory"] * 0.85)

            units_sold = min(units_uncapped, inv)
            stockout_units = max(units_uncapped - inv, 0)
            inv = max(inv - units_sold, 0)
            prod_states[pid]["inventory"] = inv

            conversion = np.clip(0.045 * (comp_price / price) * (1.0 + discount_pct / 100.0), 0.015, 0.14)
            views = max(int(units_uncapped / conversion + rng.integers(15, 60)), units_sold + 10)
            cart_additions = max(int(units_sold * rng.uniform(1.6, 2.8)), units_sold)

            # COD share tends to rise slightly during festivals / Tier-2 mix
            cod_share = round(float(np.clip(0.38 + (0.08 if is_holiday else 0.0) + rng.normal(0, 0.03), 0.2, 0.65)), 3)
            region_tier = "Metro-Tier1" if cod_share < 0.43 else "Tier-2"

            rows.append(
                {
                    "timestamp": ts,
                    "product_id": pid,
                    "category": prod["category"],
                    "price": price,
                    "cost_price": prod["cost_price"],
                    "competitor_price": comp_price,
                    "units_sold": units_sold,
                    "stockout_units": stockout_units,
                    "inventory": inv,
                    "views": views,
                    "cart_additions": cart_additions,
                    "temperature": temperature,
                    "discount": discount_pct,
                    "holiday": is_holiday,
                    "festival_name": festival_name,
                    "payday_window": is_payday,
                    "cod_share": cod_share,
                    "region_tier": region_tier,
                    "data_source": "synthetic",
                }
            )

    df = pd.DataFrame(rows).sort_values(["product_id", "timestamp"]).reset_index(drop=True)
    if save_csv:
        csv_path: Path = RAW_DATA_DIR / "historical_sales.csv"
        df.to_csv(csv_path, index=False)
    return df


def seed_database_if_empty(db: Session, days: int = 30) -> bool:
    """Populate products, inventory, competitor prices, governance, and sales if empty."""
    init_db()
    existing = db.query(Product).count()
    if existing > 0:
        return False

    df = generate_historical_dataset(days=days, interval_minutes=30, seed=42, save_csv=True)

    for prod in PRODUCT_CATALOG:
        prod_df = df[df["product_id"] == prod["product_id"]]
        last_row = prod_df.iloc[-1]
        db.add(
            Product(
                product_id=prod["product_id"],
                name=prod["name"],
                category=prod["category"],
                current_price=prod["current_price"],
                cost_price=prod["cost_price"],
                min_price=prod["min_price"],
                max_price=prod["max_price"],
                mrp=prod["mrp"],
                gst_rate=prod["gst_rate"],
                max_change_pct=prod["max_change_pct"],
                max_daily_changes=prod["max_daily_changes"],
                base_demand=prod["base_demand"],
                true_elasticity=prod["true_elasticity"],
                is_essential=prod["is_essential"],
            )
        )
        db.add(
            Inventory(
                product_id=prod["product_id"],
                available_units=int(prod["initial_inventory"]),
                reorder_point=40,
                restock_eta_hours=18.0,
            )
        )
        db.add(
            CompetitorPrice(
                timestamp=last_row["timestamp"].to_pydatetime(),
                product_id=prod["product_id"],
                competitor_name="MarketLeader",
                competitor_price=float(prod["competitor_price"]),
                in_stock=True,
                source="synthetic_feed",
            )
        )

    db.add(GovernanceState(key="kill_switch_active", value="false"))
    db.flush()

    sales_objects = [
        Sale(
            timestamp=row.timestamp.to_pydatetime(),
            product_id=row.product_id,
            price=float(row.price),
            cost_price=float(row.cost_price),
            competitor_price=float(row.competitor_price),
            units_sold=int(row.units_sold),
            stockout_units=int(row.stockout_units),
            revenue=round(float(row.price) * int(row.units_sold), 2),
            profit=round((float(row.price) - float(row.cost_price)) * int(row.units_sold), 2),
            inventory=int(row.inventory),
            views=int(row.views),
            cart_additions=int(row.cart_additions),
            temperature=float(row.temperature),
            discount=float(row.discount),
            holiday=int(row.holiday),
            festival_name=row.festival_name if isinstance(row.festival_name, str) else None,
            payday_window=int(row.payday_window),
            cod_share=float(row.cod_share),
            region_tier=str(row.region_tier),
            data_source=str(row.data_source),
        )
        for row in df.itertuples(index=False)
    ]
    db.bulk_save_objects(sales_objects)
    db.commit()
    return True
