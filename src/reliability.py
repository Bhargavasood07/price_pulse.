"""Data Reliability Engine, Idempotent Event Validator, and 5-Metric System Evaluator."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
from fastapi import HTTPException
from sqlalchemy.orm import Session

from src.data_ingestion.weather_api import get_live_weather
from src.db import (
    CompetitorPrice,
    CustomerActivityMetric,
    IngestedEvent,
    Inventory,
    ModelPerformance,
    PriceRecommendation,
    PricingHistory,
    Product,
    Sale,
    utc_now,
)

# Freshness windows in seconds (matching real-time stream engineering targets)
STREAM_FRESHNESS_RULES: dict[str, tuple[int, int]] = {
    "sales": (3600, 21600),             # Fresh <= 60m, Aging <= 6h, else STALE
    "competitor": (900, 1800),          # Fresh <= 15m, Aging <= 30m, else STALE
    "inventory": (3600, 21600),         # Fresh <= 60m, Aging <= 6h, else STALE
    "customer_activity": (1800, 10800), # Fresh <= 30m, Aging <= 3h, else STALE
    "weather": (3600, 10800),           # Fresh <= 60m, Aging <= 3h, else STALE
}


def parse_event_timestamp(raw_ts: str | None, allow_future_minutes: int = 5) -> tuple[datetime, bool]:
    """Parse ISO-8601 timestamp into UTC naive datetime and detect future-dated payloads."""
    now = utc_now()
    if not raw_ts:
        return now, False
    try:
        cleaned = raw_ts.strip()
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid event_timestamp ISO format: {raw_ts}") from exc

    is_future = dt > (now + timedelta(minutes=allow_future_minutes))
    return dt, is_future


def classify_freshness(
    last_ts: datetime | None,
    stream_name: str,
    now: datetime | None = None,
) -> tuple[str, float | None]:
    """Classify freshness into FRESH, AGING, STALE, or UNAVAILABLE with age in seconds."""
    if last_ts is None:
        return "UNAVAILABLE", None
    fresh_sec, stale_sec = STREAM_FRESHNESS_RULES.get(stream_name, (1800, 3600))
    ref_now = now or utc_now()
    age_seconds = max((ref_now - last_ts).total_seconds(), 0.0)
    if age_seconds <= fresh_sec:
        return "FRESH", round(age_seconds, 1)
    if age_seconds <= stale_sec:
        return "AGING", round(age_seconds, 1)
    return "STALE", round(age_seconds, 1)


def _record_event_audit(
    db: Session,
    *,
    event_id: str,
    event_type: str,
    product_id: str,
    source: str,
    event_timestamp: datetime,
    validation_status: str,
    data_status: str,
    rejection_reason: str | None,
    processing_ms: float,
    payload: dict[str, Any],
) -> IngestedEvent:
    row = IngestedEvent(
        event_id=event_id,
        event_type=event_type,
        product_id=product_id,
        source=source,
        event_timestamp=event_timestamp,
        received_timestamp=utc_now(),
        validation_status=validation_status,
        data_status=data_status,
        rejection_reason=rejection_reason,
        processing_ms=round(float(processing_ms), 2),
        payload_json=json.dumps(payload, default=str),
    )
    db.add(row)
    db.commit()
    return row


def check_and_validate_event(
    db: Session,
    *,
    event_id: str | None,
    event_type: str,
    product_id: str,
    source: str,
    event_timestamp_raw: str | None,
    payload: dict[str, Any],
    price_to_check: float | None = None,
    quantity_to_check: int | None = None,
    start_perf: float,
    freshness_stream: str,
) -> dict[str, Any]:
    """Enforce idempotency, schema/bound validation, timestamp sanity, and freshness tagging."""
    import time

    eid = (event_id or f"EVT-{uuid.uuid4().hex[:10].upper()}").strip()

    existing = db.query(IngestedEvent).filter(IngestedEvent.event_id == eid).first()
    if existing:
        return {
            "duplicate": True,
            "event_id": eid,
            "validation_status": "DUPLICATE_IGNORED",
            "existing_received_at": existing.received_timestamp.isoformat(),
        }

    prod = db.query(Product).filter(Product.product_id == product_id).first()
    if not prod:
        elapsed = (time.perf_counter() - start_perf) * 1000.0
        _record_event_audit(
            db,
            event_id=eid,
            event_type=event_type,
            product_id=product_id,
            source=source,
            event_timestamp=utc_now(),
            validation_status="REJECTED",
            data_status="REJECTED",
            rejection_reason="unknown_product_id",
            processing_ms=elapsed,
            payload=payload,
        )
        raise HTTPException(status_code=404, detail=f"Product '{product_id}' not found.")

    event_ts, is_future = parse_event_timestamp(event_timestamp_raw)
    if is_future:
        elapsed = (time.perf_counter() - start_perf) * 1000.0
        _record_event_audit(
            db,
            event_id=eid,
            event_type=event_type,
            product_id=product_id,
            source=source,
            event_timestamp=event_ts,
            validation_status="REJECTED",
            data_status="REJECTED",
            rejection_reason="future_dated_timestamp",
            processing_ms=elapsed,
            payload=payload,
        )
        raise HTTPException(status_code=422, detail="Rejected: event_timestamp is future-dated (> 5 min ahead).")

    if price_to_check is not None:
        max_plausible = max(prod.mrp * 5.0, prod.max_price * 5.0, 25000.0)
        if price_to_check <= 0 or price_to_check > max_plausible:
            elapsed = (time.perf_counter() - start_perf) * 1000.0
            _record_event_audit(
                db,
                event_id=eid,
                event_type=event_type,
                product_id=product_id,
                source=source,
                event_timestamp=event_ts,
                validation_status="REJECTED",
                data_status="REJECTED",
                rejection_reason=f"impossible_price:{price_to_check}",
                processing_ms=elapsed,
                payload=payload,
            )
            raise HTTPException(
                status_code=422,
                detail=f"Rejected impossible price ₹{price_to_check:,.2f} (must be > 0 and <= ₹{max_plausible:,.0f}).",
            )

    if quantity_to_check is not None and quantity_to_check < 0:
        elapsed = (time.perf_counter() - start_perf) * 1000.0
        _record_event_audit(
            db,
            event_id=eid,
            event_type=event_type,
            product_id=product_id,
            source=source,
            event_timestamp=event_ts,
            validation_status="REJECTED",
            data_status="REJECTED",
            rejection_reason=f"negative_quantity:{quantity_to_check}",
            processing_ms=elapsed,
            payload=payload,
        )
        raise HTTPException(status_code=422, detail="Rejected: negative quantity.")

    data_status, age_seconds = classify_freshness(event_ts, freshness_stream)
    return {
        "duplicate": False,
        "event_id": eid,
        "product": prod,
        "event_ts": event_ts,
        "data_status": data_status,
        "age_seconds": age_seconds,
    }


def resolve_trusted_competitor(db: Session, product: Product) -> dict[str, Any]:
    """Determine whether latest competitor feed is fresh/in-stock or stale/unavailable."""
    comp = (
        db.query(CompetitorPrice)
        .filter(CompetitorPrice.product_id == product.product_id)
        .order_by(CompetitorPrice.id.desc())
        .first()
    )
    if not comp:
        return {
            "trusted": False,
            "data_status": "UNAVAILABLE",
            "age_seconds": None,
            "source": "none",
            "competitor_name": "Unavailable",
            "raw_price": None,
            "trusted_price": product.current_price,
            "in_stock": False,
            "last_updated": None,
            "reason": "No competitor observation recorded",
        }

    if not comp.in_stock:
        return {
            "trusted": False,
            "data_status": "UNAVAILABLE",
            "age_seconds": round(max((utc_now() - comp.timestamp).total_seconds(), 0.0), 1),
            "source": comp.source,
            "competitor_name": comp.competitor_name,
            "raw_price": round(float(comp.competitor_price), 2),
            "trusted_price": product.current_price,
            "in_stock": False,
            "last_updated": comp.timestamp.isoformat(),
            "reason": "Competitor out of stock — price excluded",
        }

    status, age_sec = classify_freshness(comp.timestamp, "competitor")
    is_trusted = status in {"FRESH", "AGING"}
    return {
        "trusted": is_trusted,
        "data_status": status,
        "age_seconds": age_sec,
        "source": comp.source,
        "competitor_name": comp.competitor_name,
        "raw_price": round(float(comp.competitor_price), 2),
        "trusted_price": round(float(comp.competitor_price), 2) if is_trusted else product.current_price,
        "in_stock": True,
        "last_updated": comp.timestamp.isoformat(),
        "reason": "Verified fresh feed" if is_trusted else f"Stale ({int((age_sec or 0) // 60)}m old) — excluded until refreshed",
    }


def apply_customer_event(
    db: Session,
    *,
    product_id: str,
    event_action: str,
    count: int = 1,
    source: str = "demo_storefront",
) -> CustomerActivityMetric:
    """Update aggregate product-level funnel signals (without treating views as sales)."""
    row = db.query(CustomerActivityMetric).filter(CustomerActivityMetric.product_id == product_id).first()
    if not row:
        row = CustomerActivityMetric(product_id=product_id)
        db.add(row)
        db.flush()

    if event_action == "product_viewed":
        row.views_5m += count
    elif event_action == "add_to_cart":
        row.cart_adds_5m += count
    elif event_action == "checkout_started":
        row.checkout_starts_5m += count
    elif event_action == "purchase_completed":
        row.purchases_5m += count
    elif event_action == "product_removed":
        row.removals_5m += count

    denom = max(row.views_5m, 1)
    row.conversion_rate_pct = round(min((row.purchases_5m / denom) * 100.0, 100.0), 2)
    row.last_event_type = event_action
    row.source = source
    row.updated_at = utc_now()
    db.commit()
    db.refresh(row)
    return row


def build_reliability_report(db: Session) -> dict[str, Any]:
    """Return 5-stream reliability summary, per-SKU competitor trust table, and audit ledger."""
    now = utc_now()
    products = db.query(Product).order_by(Product.product_id).all()
    latest_sale = db.query(Sale).order_by(Sale.timestamp.desc(), Sale.id.desc()).first()
    latest_inv = db.query(Inventory).order_by(Inventory.updated_at.desc()).first()
    latest_comp = db.query(CompetitorPrice).order_by(CompetitorPrice.id.desc()).first()
    latest_cust = db.query(CustomerActivityMetric).order_by(CustomerActivityMetric.updated_at.desc()).first()
    weather = get_live_weather()

    sales_status, sales_age = classify_freshness(latest_sale.timestamp if latest_sale else None, "sales", now)
    comp_status, comp_age = classify_freshness(latest_comp.timestamp if latest_comp else None, "competitor", now)
    inv_status, inv_age = classify_freshness(latest_inv.updated_at if latest_inv else None, "inventory", now)

    cust_ts = latest_cust.updated_at if latest_cust else (latest_sale.timestamp if latest_sale else None)
    cust_status, cust_age = classify_freshness(cust_ts, "customer_activity", now)

    weather_raw = weather.get("fetched_at")
    try:
        w_ts = datetime.fromisoformat(str(weather_raw).replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None) if weather_raw else now
    except Exception:
        w_ts = now
    w_status, w_age = classify_freshness(w_ts, "weather", now)

    streams = [
        {
            "stream": "Sales",
            "signals": "Orders, units sold, revenue",
            "target_frequency": "Event-driven",
            "source": latest_sale.data_source if latest_sale else "none",
            "last_updated": latest_sale.timestamp.isoformat() if latest_sale else None,
            "age_seconds": sales_age,
            "validation_status": "PASSED" if latest_sale else "MISSING",
            "data_status": sales_status,
        },
        {
            "stream": "Competitor",
            "signals": "Competitor price, stock availability",
            "target_frequency": "Every 5–15 min",
            "source": latest_comp.source if latest_comp else "none",
            "last_updated": latest_comp.timestamp.isoformat() if latest_comp else None,
            "age_seconds": comp_age,
            "validation_status": "PASSED" if latest_comp else "MISSING",
            "data_status": comp_status,
        },
        {
            "stream": "Inventory",
            "signals": "Stock on hand, restock ETA",
            "target_frequency": "Event-driven",
            "source": "inventory_db",
            "last_updated": latest_inv.updated_at.isoformat() if latest_inv else None,
            "age_seconds": inv_age,
            "validation_status": "PASSED" if latest_inv else "MISSING",
            "data_status": inv_status,
        },
        {
            "stream": "Customer Activity",
            "signals": "Views, cart adds, checkouts, purchases",
            "target_frequency": "Event-driven",
            "source": latest_cust.source if latest_cust else "sales_stream_aggregate",
            "last_updated": cust_ts.isoformat() if cust_ts else None,
            "age_seconds": cust_age,
            "validation_status": "PASSED" if cust_ts else "MISSING",
            "data_status": cust_status,
        },
        {
            "stream": "External Weather",
            "signals": f"{weather.get('city', 'Bengaluru')} {weather.get('temperature_c', 26)}°C",
            "target_frequency": "15–60 min",
            "source": weather.get("source", "open_meteo_live"),
            "last_updated": w_ts.isoformat(),
            "age_seconds": w_age,
            "validation_status": "PASSED" if weather.get("source") == "open_meteo_live" else "FALLBACK",
            "data_status": w_status,
        },
    ]

    competitor_trust = []
    for p in products:
        trust = resolve_trusted_competitor(db, p)
        cust = db.query(CustomerActivityMetric).filter(CustomerActivityMetric.product_id == p.product_id).first()
        competitor_trust.append(
            {
                "product_id": p.product_id,
                "product_name": p.name,
                **trust,
                "customer_funnel": {
                    "views_5m": cust.views_5m if cust else 0,
                    "cart_adds_5m": cust.cart_adds_5m if cust else 0,
                    "purchases_5m": cust.purchases_5m if cust else 0,
                    "conversion_rate_pct": cust.conversion_rate_pct if cust else 0.0,
                },
            }
        )

    recent_events = (
        db.query(IngestedEvent)
        .order_by(IngestedEvent.received_timestamp.desc())
        .limit(25)
        .all()
    )
    total_events = db.query(IngestedEvent).count()
    passed_events = db.query(IngestedEvent).filter(IngestedEvent.validation_status == "PASSED").count()
    rejected_events = db.query(IngestedEvent).filter(IngestedEvent.validation_status == "REJECTED").count()

    return {
        "streams": streams,
        "competitor_trust": competitor_trust,
        "summary": {
            "total_ingested_events": total_events,
            "passed_events": passed_events,
            "rejected_events": rejected_events,
            "stale_competitor_skus": sum(1 for c in competitor_trust if not c["trusted"]),
            "fresh_streams": sum(1 for s in streams if s["data_status"] in {"FRESH", "AGING"}),
            "total_streams": len(streams),
        },
        "recent_events": [
            {
                "event_id": ev.event_id,
                "event_type": ev.event_type,
                "product_id": ev.product_id,
                "source": ev.source,
                "event_timestamp": ev.event_timestamp.isoformat(),
                "received_timestamp": ev.received_timestamp.isoformat(),
                "validation_status": ev.validation_status,
                "data_status": ev.data_status,
                "rejection_reason": ev.rejection_reason,
                "processing_ms": ev.processing_ms,
            }
            for ev in recent_events
        ],
    }


def compute_realtime_system_performance(db: Session, duplicate_blocked_count: int = 0) -> dict[str, Any]:
    """Compute the 5 verifiable Real-Time System Performance metrics."""
    rel = build_reliability_report(db)
    streams = rel["streams"]
    fresh_pct = round(100.0 * sum(1 for s in streams if s["data_status"] in {"FRESH", "AGING"}) / max(len(streams), 1), 1)
    comp_trust = rel["competitor_trust"]
    trusted_comp_pct = round(100.0 * sum(1 for c in comp_trust if c["trusted"]) / max(len(comp_trust), 1), 1)

    events = db.query(IngestedEvent).order_by(IngestedEvent.received_timestamp.desc()).limit(200).all()
    latencies = [float(e.processing_ms) for e in events if e.processing_ms is not None]
    if not latencies:
        rec_lats = [
            float(r.latency_ms)
            for r in db.query(PriceRecommendation).order_by(PriceRecommendation.id.desc()).limit(20).all()
            if r.latency_ms is not None
        ]
        latencies = rec_lats or [12.0]

    avg_lat = round(float(np.mean(latencies)), 2)
    p95_lat = round(float(np.percentile(latencies, 95)), 2)

    last_perf = db.query(ModelPerformance).order_by(ModelPerformance.id.desc()).first()

    # Recommendation stability & guardrail compliance across active non-superseded recommendations
    active_recs = (
        db.query(PriceRecommendation)
        .filter(PriceRecommendation.status != "superseded")
        .order_by(PriceRecommendation.id.desc())
        .limit(50)
        .all()
    )
    products_map = {p.product_id: p for p in db.query(Product).all()}
    step_pcts: list[float] = []
    violations = 0
    for rec in active_recs:
        step = abs(rec.recommended_price - rec.current_price) / max(rec.current_price, 1.0) * 100.0
        step_pcts.append(step)
        prod = products_map.get(rec.product_id)
        if prod:
            floor = prod.cost_price * (1.0 + getattr(prod, "margin_floor_pct", 0.08))
            if rec.recommended_price > prod.mrp + 0.01 or rec.recommended_price < min(prod.min_price, floor) - 0.01:
                violations += 1

    mean_step_pct = round(float(np.mean(step_pcts)) if step_pcts else 0.0, 2)
    violation_rate = round((violations / max(len(active_recs), 1)) * 100.0, 2)

    history_24h = (
        db.query(PricingHistory)
        .filter(PricingHistory.changed_at >= (utc_now() - timedelta(hours=24)))
        .count()
    )

    return {
        "data_freshness": {
            "fresh_streams_pct": fresh_pct,
            "trusted_competitor_skus_pct": trusted_comp_pct,
            "stale_competitor_skus": rel["summary"]["stale_competitor_skus"],
        },
        "event_processing_latency": {
            "avg_ms": avg_lat,
            "p95_ms": p95_lat,
            "events_audited": rel["summary"]["total_ingested_events"],
            "duplicates_prevented": duplicate_blocked_count,
            "rejected_events": rel["summary"]["rejected_events"],
        },
        "prediction_error": {
            "model_name": last_perf.model_name if last_perf else "Monotonic LightGBM",
            "mae": round(float(last_perf.mae), 3) if last_perf else None,
            "rmse": round(float(last_perf.rmse), 3) if last_perf else None,
            "mape": round(float(last_perf.mape), 2) if last_perf else None,
            "r2": round(float(last_perf.r2), 3) if last_perf else None,
        },
        "recommendation_stability": {
            "mean_price_step_pct": mean_step_pct,
            "approved_changes_24h": history_24h,
            "status": "STABLE" if mean_step_pct <= 8.0 else "MODERATE_CHURN",
        },
        "constraint_violation_rate": {
            "violation_rate_pct": violation_rate,
            "violations_detected": violations,
            "checked_recommendations": len(active_recs),
        },
    }
