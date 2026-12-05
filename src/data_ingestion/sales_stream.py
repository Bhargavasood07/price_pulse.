"""Event-driven market stream simulator with 4 scenario triggers (spike, drop, stockout, delay)."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import numpy as np
from sqlalchemy.orm import Session

from src.config import LIVE_EVENTS_DIR
from src.data_ingestion.competitor_feed import generate_competitor_tick
from src.data_ingestion.weather_api import get_live_weather
from src.db import Inventory, Product, Sale, utc_now


def emit_live_market_tick(
    db: Session,
    demand_multiplier: float = 1.0,
    competitor_shock_pid: str | None = None,
    competitor_shock_mult: float | None = None,
    demand_spike_pid: str | None = None,
    stockout_pid: str | None = None,
    supply_delay_pid: str | None = None,
    festival_name: str | None = None,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Simulate one event-driven 30-minute market interval across active products."""
    rng = np.random.default_rng(seed)
    weather = get_live_weather()
    temperature = float(weather["temperature_c"])

    products = db.query(Product).order_by(Product.product_id).all()
    if not products:
        return []

    latest_sale = db.query(Sale).order_by(Sale.timestamp.desc()).first()
    now_ts = utc_now()
    if latest_sale and latest_sale.timestamp >= now_ts:
        tick_ts = latest_sale.timestamp + timedelta(minutes=30)
    else:
        tick_ts = now_ts

    hour = tick_ts.hour + tick_ts.minute / 60.0
    is_weekend = 1 if tick_ts.weekday() >= 5 else 0
    is_payday = 1 if (tick_ts.day <= 5 or tick_ts.day >= 28) else 0
    is_holiday = 1 if festival_name else 0

    emitted_events: list[dict[str, Any]] = []
    for prod in products:
        comp_mult = competitor_shock_mult if (competitor_shock_pid == prod.product_id) else None
        comp_rec = generate_competitor_tick(db, prod, rng, shock_multiplier=comp_mult, ts=tick_ts)

        inv_rec = db.query(Inventory).filter(Inventory.product_id == prod.product_id).first()
        current_inv = inv_rec.available_units if inv_rec else 120

        # Scenario: Sudden Stockout or Supply Delay
        if stockout_pid == prod.product_id:
            current_inv = min(current_inv, 8)
            if inv_rec:
                inv_rec.restock_eta_hours = 48.0
        elif supply_delay_pid == prod.product_id:
            current_inv = min(current_inv, 26)
            if inv_rec:
                inv_rec.restock_eta_hours = 72.0
        elif current_inv < 35:
            current_inv += 110
            if inv_rec:
                inv_rec.restock_eta_hours = 18.0

        diurnal = 0.72 + 0.50 * np.exp(-((hour - 19.5) ** 2) / 22.0) + 0.20 * np.exp(-((hour - 12.5) ** 2) / 14.0)
        elasticity = prod.true_elasticity or -1.45
        ref_price = max(prod.min_price * 1.25, prod.cost_price * 1.55)
        price_effect = (prod.current_price / ref_price) ** elasticity
        comp_effect = (comp_rec.competitor_price / prod.current_price) ** 0.85
        weather_effect = 1.0 + 0.01 * (temperature - 25.0)
        spike_mult = demand_multiplier if (demand_spike_pid is None or demand_spike_pid == prod.product_id) else 1.0

        lam = (
            prod.base_demand
            * diurnal
            * (1.15 if is_weekend else 1.0)
            * (1.12 if is_payday else 1.0)
            * weather_effect
            * price_effect
            * comp_effect
            * spike_mult
        )
        uncapped = int(rng.poisson(max(lam, 0.8)))
        units_sold = min(uncapped, current_inv)
        stockout_units = max(uncapped - current_inv, 0)
        new_inv = max(current_inv - units_sold, 0)

        if inv_rec:
            inv_rec.available_units = new_inv
            inv_rec.updated_at = tick_ts

        views = max(int(uncapped * rng.uniform(16.0, 26.0)), units_sold + 15)
        carts = max(int(units_sold * rng.uniform(1.5, 2.7)), units_sold)
        revenue = round(prod.current_price * units_sold, 2)
        profit = round((prod.current_price - prod.cost_price) * units_sold, 2)
        cod_share = round(float(np.clip(0.40 + (0.07 if is_holiday else 0.0) + rng.normal(0, 0.025), 0.2, 0.65)), 3)

        triggers: list[str] = []
        if comp_rec.competitor_price < prod.current_price * 0.92:
            triggers.append("competitor_undercut")
        if new_inv <= (inv_rec.reorder_point if inv_rec else 40):
            triggers.append("low_inventory_threshold")
        if spike_mult > 1.5 and (demand_spike_pid is None or demand_spike_pid == prod.product_id):
            triggers.append("demand_surge")

        sale = Sale(
            timestamp=tick_ts,
            product_id=prod.product_id,
            price=prod.current_price,
            cost_price=prod.cost_price,
            competitor_price=comp_rec.competitor_price,
            units_sold=units_sold,
            stockout_units=stockout_units,
            revenue=revenue,
            profit=profit,
            inventory=new_inv,
            views=views,
            cart_additions=carts,
            temperature=temperature,
            discount=0.0,
            holiday=is_holiday,
            festival_name=festival_name,
            payday_window=is_payday,
            cod_share=cod_share,
            region_tier="Metro-Tier1" if cod_share < 0.43 else "Tier-2",
            data_source="live_sim",
        )
        db.add(sale)

        emitted_events.append(
            {
                "timestamp": tick_ts.isoformat(),
                "product_id": prod.product_id,
                "product_name": prod.name,
                "price": prod.current_price,
                "competitor_price": comp_rec.competitor_price,
                "units_sold": units_sold,
                "stockout_units": stockout_units,
                "revenue": revenue,
                "profit": profit,
                "inventory": new_inv,
                "views": views,
                "cart_additions": carts,
                "temperature": temperature,
                "weather_source": weather["source"],
                "triggers": triggers or ["scheduled_interval"],
            }
        )

    db.commit()

    log_file = LIVE_EVENTS_DIR / "events.jsonl"
    with open(log_file, "a", encoding="utf-8") as fp:
        for ev in emitted_events:
            fp.write(json.dumps(ev) + "\n")

    return emitted_events
