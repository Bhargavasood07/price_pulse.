"""Simulated authorized competitor price feed with shock injection support."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import numpy as np
from sqlalchemy.orm import Session

from src.db import CompetitorPrice, Product, utc_now


def generate_competitor_tick(
    db: Session,
    product: Product,
    rng: np.random.Generator,
    shock_multiplier: float | None = None,
    ts: datetime | None = None,
) -> CompetitorPrice:
    """Emit a new competitor price observation for a product."""
    latest = (
        db.query(CompetitorPrice)
        .filter(CompetitorPrice.product_id == product.product_id)
        .order_by(CompetitorPrice.id.desc())
        .first()
    )
    if latest and latest.source == "stale_feed_sim" and shock_multiplier is None:
        return latest

    prev_comp = latest.competitor_price if latest else product.current_price * 0.96

    if shock_multiplier is not None:
        next_price = round(float(np.clip(prev_comp * shock_multiplier, product.min_price * 0.85, product.max_price * 1.15)), 2)
    else:
        drift = rng.normal(0.0, 0.012)
        mean_rev = 0.08 * (product.current_price * 0.97 - prev_comp)
        next_price = round(
            float(np.clip(prev_comp * (1.0 + drift) + mean_rev, product.min_price * 0.85, product.max_price * 1.15)),
            2,
        )

    rec = CompetitorPrice(
        timestamp=ts or utc_now(),
        product_id=product.product_id,
        competitor_name="MarketLeader",
        competitor_price=next_price,
        in_stock=bool(rng.random() > 0.04),
        source="simulated_authorized_feed",
    )
    db.add(rec)
    return rec
