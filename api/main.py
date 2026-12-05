"""FastAPI real-time backend, event-driven repricing API, and WebSocket server."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import os
import time
from datetime import timedelta
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from src.auth import (
    extract_bearer_token,
    issue_admin_token,
    require_admin,
    revoke_admin_token,
    verify_admin_credentials,
    verify_admin_token,
)
from src.config import BASE_DIR, LIVE_EVENTS_DIR, MODELS_DIR
from src.data_ingestion.real_data_loader import load_real_retail_backbone
from src.data_ingestion.sales_stream import emit_live_market_tick
from src.data_ingestion.weather_api import get_live_weather
from src.db import (
    CompetitorPrice,
    CustomerActivityMetric,
    DemandPrediction,
    GovernanceState,
    IngestedEvent,
    Inventory,
    PriceRecommendation,
    PricingHistory,
    Product,
    Sale,
    SessionLocal,
    SimulatorRun,
    get_db,
    utc_now,
)
from src.reliability import (
    _record_event_audit,
    apply_customer_event,
    build_reliability_report,
    check_and_validate_event,
    compute_realtime_system_performance,
    resolve_trusted_competitor,
)
from src.elasticity.causal_dml import load_causal_dml_artifact
from src.elasticity.elasticity_model import load_elasticity_artifact
from src.features.feature_engineering import build_single_feature_vector
from src.forecasting.demand_model import load_demand_artifact, predict_horizons
from src.inventory.inventory_engine import (
    build_alerts_inbox,
    build_cohorts_and_categories,
    build_stock_forecast_curve,
    compute_inventory_summary,
    generate_markdown_plan,
)
from src.optimization.price_optimizer import optimize_price
from src.pipeline import (
    answer_pricing_question,
    bootstrap_pipeline,
    build_monitoring_snapshot,
    is_kill_switch_active,
    load_sales_dataframe,
    refresh_predictions_and_recommendations,
)
from src.preprocessing.clean_data import clean_sales_dataframe


class StreamState:
    def __init__(self) -> None:
        self.running: bool = True
        self.interval_seconds: float = 10.0
        self.tick_count: int = 0
        self.last_tick_at: str | None = None
        self.last_events: list[dict[str, Any]] = []
        self.event_feed: list[dict[str, Any]] = []
        self.clients: set[WebSocket] = set()
        self.lock = asyncio.Lock()
        self.duplicates_blocked: int = 0


stream_state = StreamState()


def _require_role(x_role: str | None, allowed: set[str]) -> str:
    role = (x_role or "admin").strip().lower()
    if role not in allowed:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{role}' is not permitted for this action. Required role: {', '.join(sorted(allowed))}.",
        )
    return role


def _append_event_feed(items: list[dict[str, Any]]) -> None:
    for item in items:
        stream_state.event_feed.insert(0, item)
    del stream_state.event_feed[40:]


class ApprovalRequest(BaseModel):
    applied_price: float | None = Field(default=None, gt=0)
    reviewer: str = "Pricing Manager"
    notes: str | None = None


class RejectRequest(BaseModel):
    reviewer: str = "Pricing Manager"
    reason: str = "Rejected by human reviewer"


class WhatIfRequest(BaseModel):
    product_id: str
    candidate_price: float = Field(..., gt=0)
    competitor_price: float = Field(..., gt=0)
    inventory: int = Field(..., ge=0)
    temperature: float = 26.0
    holiday: int = Field(default=0, ge=0, le=1)
    discount: float = Field(default=0.0, ge=0, le=80)


class OptimizeRequest(BaseModel):
    product_id: str
    price: float | None = Field(default=None, gt=0)
    competitor_price: float | None = Field(default=None, gt=0)
    inventory: int | None = Field(default=None, ge=0)
    temperature: float = 26.0
    holiday: int = Field(default=0, ge=0, le=1)


class SaleEventRequest(BaseModel):
    event_id: str | None = None
    product_id: str
    units_sold: int | None = Field(default=None, ge=0)
    quantity: int | None = Field(default=None, ge=0)
    price: float | None = None
    selling_price: float | None = None
    views: int = Field(default=300, ge=0)
    cart_additions: int = Field(default=40, ge=0)
    event_timestamp: str | None = None
    source: str = "store_webhook"


class CompetitorEventRequest(BaseModel):
    event_id: str | None = None
    product_id: str
    competitor_price: float
    competitor_name: str = "MarketLeader"
    competitor_id: str = "C001"
    discount_pct: float = Field(default=0.0, ge=0.0, le=90.0)
    in_stock: bool = True
    event_timestamp: str | None = None
    source: str = "authorized_api"


class InventoryEventRequest(BaseModel):
    event_id: str | None = None
    product_id: str
    available_units: int = Field(..., ge=0)
    restock_eta_hours: float = Field(default=24.0, ge=0)
    event_timestamp: str | None = None
    source: str = "store_webhook"


class CustomerEventRequest(BaseModel):
    event_id: str | None = None
    product_id: str
    event_type: str = Field(
        ...,
        pattern="^(product_viewed|add_to_cart|checkout_started|purchase_completed|product_removed)$",
    )
    count: int = Field(default=1, ge=1, le=5000)
    event_timestamp: str | None = None
    source: str = "demo_storefront"


class ReliabilityTestRequest(BaseModel):
    action: str = Field(
        ...,
        pattern="^(stale_competitor|refresh_competitor|duplicate_event|invalid_price|customer_burst)$",
    )
    product_id: str = "P101"


class ShockRequest(BaseModel):
    shock_type: str = Field(
        ...,
        pattern="^(demand_spike|competitor_drop|sudden_stockout|supply_delay|normal_tick)$",
    )
    product_id: str = "P101"


class GuardrailUpdateRequest(BaseModel):
    mrp: float = Field(..., gt=0)
    min_price: float = Field(..., gt=0)
    max_price: float = Field(..., gt=0)
    margin_floor_pct: float = Field(..., ge=0.01, le=0.60)
    max_change_pct: float = Field(..., ge=0.02, le=0.50)
    max_daily_changes: int = Field(..., ge=1, le=10)


class AnalystQuestionRequest(BaseModel):
    product_id: str = "P101"
    question: str = Field(..., min_length=3, max_length=500)


class MarkdownPlanRequest(BaseModel):
    product_id: str = "P101"
    target_clear_units: int | None = Field(default=None, ge=1)
    deadline_days: int = Field(default=7, ge=1, le=30)


class ScenarioCompareRequest(BaseModel):
    product_id: str = "P101"
    scenario_name: str = "Diwali +40% Demand & 5d Delay"
    demand_multiplier: float = Field(default=1.4, ge=0.4, le=3.5)
    lead_time_days: float = Field(default=5.0, ge=0.5, le=30.0)
    competitor_drop_pct: float = Field(default=10.0, ge=0.0, le=40.0)


class CreateProductRequest(BaseModel):
    product_id: str | None = None
    name: str = Field(..., min_length=2, max_length=120)
    category: str = Field(default="Electronics", min_length=2, max_length=60)
    current_price: float = Field(..., gt=0)
    cost_price: float = Field(..., ge=0)
    mrp: float = Field(..., gt=0)
    competitor_price: float | None = Field(default=None, gt=0)
    initial_inventory: int = Field(default=120, ge=0)
    base_demand: float = Field(default=18.0, gt=0)


class AdminLoginRequest(BaseModel):
    username: str = "admin"
    pin: str = Field(..., min_length=4, max_length=128)


async def broadcast_live_payload(payload: dict[str, Any]) -> None:
    if not stream_state.clients:
        return
    dead: list[WebSocket] = []
    text = json.dumps(payload, default=str)
    for ws in list(stream_state.clients):
        try:
            await ws.send_text(text)
        except Exception:
            dead.append(ws)
    for ws in dead:
        stream_state.clients.discard(ws)


def _get_latest_recommendations_map(db: Session) -> dict[str, PriceRecommendation]:
    rows = db.query(PriceRecommendation).order_by(PriceRecommendation.id.desc()).all()
    latest: dict[str, PriceRecommendation] = {}
    for row in rows:
        if row.product_id not in latest and row.status != "superseded":
            latest[row.product_id] = row
    if len(latest) < db.query(Product).count():
        for row in rows:
            if row.product_id not in latest:
                latest[row.product_id] = row
    return latest


def _format_event_feed_from_tick(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    feed = []
    for ev in events:
        triggers = ev.get("triggers") or ["scheduled_interval"]
        if "competitor_undercut" in triggers:
            msg = f"Competitor dropped to ₹{ev['competitor_price']:,.0f} on {ev['product_name']}"
            severity = "warning"
        elif "low_inventory_threshold" in triggers:
            msg = f"Stock below threshold ({ev['inventory']} u left) on {ev['product_name']}"
            severity = "critical"
        elif "demand_surge" in triggers:
            msg = f"Demand surge ({ev['units_sold']} u sold) on {ev['product_name']}"
            severity = "info"
        else:
            msg = f"{ev['units_sold']} u sold @ ₹{ev['price']:,.0f} on {ev['product_id']}"
            severity = "normal"
        feed.append(
            {
                "timestamp": ev["timestamp"],
                "product_id": ev["product_id"],
                "product_name": ev["product_name"],
                "message": msg,
                "severity": severity,
                "trigger": triggers[0],
            }
        )
    return feed


def _assemble_overview(db: Session) -> dict[str, Any]:
    totals = db.query(
        func.coalesce(func.sum(Sale.revenue), 0.0),
        func.coalesce(func.sum(Sale.profit), 0.0),
        func.coalesce(func.sum(Sale.units_sold), 0),
        func.coalesce(func.sum(Sale.stockout_units), 0),
        func.coalesce(func.sum(Sale.views), 0),
        func.coalesce(func.avg(Sale.price), 0.0),
    ).one()

    total_rev = float(totals[0])
    total_profit = float(totals[1])
    total_units = int(totals[2])
    total_stockouts = int(totals[3])
    total_views = max(int(totals[4]), 1)
    avg_price = float(totals[5])

    total_inventory = int(db.query(func.coalesce(func.sum(Inventory.available_units), 0)).scalar() or 0)
    gross_margin_pct = round((total_profit / max(total_rev, 1.0)) * 100.0, 2)
    sell_through_pct = round((total_units / max(total_units + total_inventory, 1)) * 100.0, 2)
    stockout_rate_pct = round((total_stockouts / max(total_units + total_stockouts, 1)) * 100.0, 2)
    revenue_per_visitor = round(total_rev / total_views, 2)

    products = db.query(Product).order_by(Product.product_id).all()
    latest_recs = _get_latest_recommendations_map(db)
    predicted_total_demand = round(sum(r.predicted_demand for r in latest_recs.values()), 1)
    latencies = [r.latency_ms for r in latest_recs.values() if r.latency_ms is not None]
    avg_latency_ms = round(sum(latencies) / len(latencies), 2) if latencies else 0.0

    weather = get_live_weather()
    pending_reviews = db.query(PriceRecommendation).filter(PriceRecommendation.status == "pending_review").count()
    _, backbone_info = load_real_retail_backbone()

    return {
        "total_revenue": round(total_rev, 2),
        "total_profit": round(total_profit, 2),
        "total_units_sold": total_units,
        "avg_selling_price": round(avg_price, 2),
        "predicted_demand": predicted_total_demand,
        "active_products": len(products),
        "pending_reviews": pending_reviews,
        "business_kpis": {
            "gross_margin_pct": gross_margin_pct,
            "sell_through_rate_pct": sell_through_pct,
            "stockout_rate_pct": stockout_rate_pct,
            "revenue_per_visitor": revenue_per_visitor,
            "avg_latency_ms": avg_latency_ms,
        },
        "kill_switch_active": is_kill_switch_active(db),
        "data_backbone": backbone_info,
        "weather": weather,
        "stream": {
            "running": stream_state.running,
            "interval_seconds": stream_state.interval_seconds,
            "tick_count": stream_state.tick_count,
            "last_tick_at": stream_state.last_tick_at,
        },
    }


def _assemble_products_list(db: Session) -> list[dict[str, Any]]:
    products = db.query(Product).order_by(Product.product_id).all()
    latest_recs = _get_latest_recommendations_map(db)
    elast_art = load_elasticity_artifact() or {}
    dml_art = load_causal_dml_artifact() or {}
    demand_art = load_demand_artifact()

    items: list[dict[str, Any]] = []
    for p in products:
        inv = db.query(Inventory).filter(Inventory.product_id == p.product_id).first()
        comp = (
            db.query(CompetitorPrice)
            .filter(CompetitorPrice.product_id == p.product_id)
            .order_by(CompetitorPrice.id.desc())
            .first()
        )
        comp_trust = resolve_trusted_competitor(db, p)
        rec = latest_recs.get(p.product_id)
        latest_sale = (
            db.query(Sale)
            .filter(Sale.product_id == p.product_id)
            .order_by(Sale.timestamp.desc(), Sale.id.desc())
            .first()
        )
        elast_info = elast_art.get("products", {}).get(p.product_id, {})
        dml_info = dml_art.get("products", {}).get(p.product_id, {})

        preds = (
            db.query(DemandPrediction)
            .filter(DemandPrediction.product_id == p.product_id)
            .order_by(DemandPrediction.id.desc())
            .limit(3)
            .all()
        )
        horizons = {
            str(pr.horizon_minutes): {
                "predicted": pr.predicted_demand,
                "low": pr.pred_low,
                "high": pr.pred_high,
            }
            for pr in preds
        }

        rec_price = rec.recommended_price if rec else p.current_price
        comp_price = comp.competitor_price if comp else p.current_price * 0.96
        avail_inv = inv.available_units if inv else 100
        margin_pct = round(((p.current_price - p.cost_price) / max(p.current_price, 1.0)) * 100.0, 1)

        items.append(
            {
                "product_id": p.product_id,
                "name": p.name,
                "category": p.category,
                "current_price": round(p.current_price, 2),
                "cost_price": round(p.cost_price, 2),
                "margin_pct": margin_pct,
                "min_price": p.min_price,
                "max_price": p.max_price,
                "mrp": p.mrp,
                "gst_rate": p.gst_rate,
                "margin_floor_pct": getattr(p, "margin_floor_pct", 0.08),
                "max_change_pct": p.max_change_pct,
                "max_daily_changes": p.max_daily_changes,
                "recommended_price": round(rec_price, 2),
                "recommendation_id": rec.id if rec else None,
                "recommendation_status": rec.status if rec else "pending_review",
                "confidence_level": rec.confidence_level if rec else "Medium",
                "guardrail_status": rec.guardrail_status if rec else "Passed: MRP, ±15%, margin",
                "model_version": rec.model_version if rec else "XGBoost (Monotonic)",
                "requires_approval": rec.requires_approval if rec else True,
                "explanation": rec.explanation if rec else "",
                "constraint_notes": rec.constraint_notes if rec else "",
                "competitor_price": round(comp_price, 2),
                "competitor_in_stock": comp.in_stock if comp else True,
                "competitor_data_status": comp_trust["data_status"],
                "competitor_trusted": comp_trust["trusted"],
                "competitor_source": comp_trust["source"],
                "price_gap": round(p.current_price - comp_price, 2),
                "available_inventory": avail_inv,
                "reorder_point": inv.reorder_point if inv else 40,
                "restock_eta_hours": inv.restock_eta_hours if inv else 18.0,
                "latest_units_sold": latest_sale.units_sold if latest_sale else 0,
                "predicted_demand": rec.predicted_demand if rec else p.base_demand,
                "pred_low": rec.pred_low if rec else None,
                "pred_high": rec.pred_high if rec else None,
                "expected_revenue": rec.expected_revenue if rec else 0.0,
                "expected_profit": rec.expected_profit if rec else 0.0,
                "latency_ms": rec.latency_ms if rec else 0.0,
                "horizons": horizons,
                "elasticity": elast_info.get("elasticity", p.true_elasticity or -1.4),
                "causal_elasticity": dml_info.get("causal_elasticity", elast_info.get("elasticity", p.true_elasticity)),
                "elasticity_ci": [
                    dml_info.get("ci_low", elast_info.get("ci_low", -1.6)),
                    dml_info.get("ci_high", elast_info.get("ci_high", -1.2)),
                ],
                "sensitivity": elast_info.get("sensitivity", "Elastic"),
                "model_name": demand_art["model_name"] if demand_art else "XGBoost (Monotonic)",
            }
        )
    return items


def _build_product_detail_payload(product_id: str, db: Session) -> dict[str, Any]:
    prod = db.query(Product).filter(Product.product_id == product_id).first()
    if not prod:
        raise HTTPException(status_code=404, detail=f"Product {product_id} not found.")

    recent_sales = (
        db.query(Sale)
        .filter(Sale.product_id == product_id)
        .order_by(Sale.timestamp.desc(), Sale.id.desc())
        .limit(48)
        .all()
    )
    recent_sales = list(reversed(recent_sales))

    comp_history = (
        db.query(CompetitorPrice)
        .filter(CompetitorPrice.product_id == product_id)
        .order_by(CompetitorPrice.timestamp.desc(), CompetitorPrice.id.desc())
        .limit(48)
        .all()
    )
    comp_history = list(reversed(comp_history))

    inv = db.query(Inventory).filter(Inventory.product_id == product_id).first()
    elast_art = load_elasticity_artifact() or {}
    dml_art = load_causal_dml_artifact() or {}
    demand_art = load_demand_artifact()
    weather = get_live_weather()

    elast_info = elast_art.get("products", {}).get(product_id, {})
    dml_info = dml_art.get("products", {}).get(product_id, {})
    elast = float(dml_info.get("causal_elasticity", elast_info.get("elasticity", prod.true_elasticity or -1.45)))

    recent_units = [float(s.units_sold) for s in recent_sales] or [prod.base_demand]
    recent_invs = [float(s.inventory) for s in recent_sales] or [120.0]
    latest_sale = recent_sales[-1] if recent_sales else None
    comp_price = (
        comp_history[-1].competitor_price
        if comp_history
        else (latest_sale.competitor_price if latest_sale else prod.current_price * 0.95)
    )
    avail_inv = inv.available_units if inv else 120
    views = latest_sale.views if latest_sale else 320
    carts = latest_sale.cart_additions if latest_sale else 42

    cat_peers = db.query(Product).filter(Product.category == prod.category).all()
    cat_avg = sum(p.current_price for p in cat_peers) / max(len(cat_peers), 1)

    opt = optimize_price(
        product={
            "product_id": prod.product_id,
            "name": prod.name,
            "category": prod.category,
            "current_price": prod.current_price,
            "cost_price": prod.cost_price,
            "min_price": prod.min_price,
            "max_price": prod.max_price,
            "mrp": prod.mrp,
            "gst_rate": prod.gst_rate,
            "margin_floor_pct": getattr(prod, "margin_floor_pct", 0.08),
            "max_change_pct": prod.max_change_pct,
            "max_daily_changes": prod.max_daily_changes,
            "base_demand": prod.base_demand,
            "is_essential": prod.is_essential,
        },
        recent_units=recent_units,
        recent_inventories=recent_invs,
        competitor_price=comp_price,
        inventory=avail_inv,
        views=views,
        cart_additions=carts,
        temperature=float(weather["temperature_c"]),
        discount=0.0,
        holiday=latest_sale.holiday if latest_sale else 0,
        elasticity=elast,
        demand_artifact=demand_art,
        category_avg_price=cat_avg,
        kill_switch_active=is_kill_switch_active(db),
    )

    horizons = {}
    if demand_art is not None:
        vec = build_single_feature_vector(
            recent_units=recent_units,
            recent_inventories=recent_invs,
            candidate_price=prod.current_price,
            competitor_price=comp_price,
            inventory_level=avail_inv,
            views=views,
            cart_additions=carts,
            temperature=float(weather["temperature_c"]),
            discount_percentage=0.0,
            holiday=latest_sale.holiday if latest_sale else 0,
            category_avg_price=cat_avg,
            mrp=prod.mrp,
        )
        vec["product_id"] = product_id
        horizons = predict_horizons(demand_art, vec)

    time_series = [
        {
            "timestamp": s.timestamp.strftime("%m-%d %H:%M"),
            "price": s.price,
            "competitor_price": s.competitor_price,
            "units_sold": s.units_sold,
            "revenue": s.revenue,
            "profit": s.profit,
            "inventory": s.inventory,
            "views": s.views,
            "data_source": s.data_source,
        }
        for s in recent_sales
    ]

    return {
        "product": {
            "product_id": prod.product_id,
            "name": prod.name,
            "category": prod.category,
            "current_price": prod.current_price,
            "cost_price": prod.cost_price,
            "min_price": prod.min_price,
            "max_price": prod.max_price,
            "mrp": prod.mrp,
            "gst_rate": prod.gst_rate,
            "margin_floor_pct": getattr(prod, "margin_floor_pct", 0.08),
            "max_change_pct": prod.max_change_pct,
            "max_daily_changes": prod.max_daily_changes,
            "available_inventory": avail_inv,
            "competitor_price": comp_price,
        },
        "elasticity": elast_info
        or {
            "product_id": product_id,
            "elasticity": elast,
            "ci_low": round(elast - 0.2, 3),
            "ci_high": round(elast + 0.2, 3),
            "p_value": 0.001,
            "r_squared": 0.72,
            "sensitivity": "Elastic",
        },
        "causal_dml": dml_info,
        "horizons": horizons,
        "optimization": opt,
        "time_series": time_series,
    }


_ANALYTICS_CACHE: dict[str, Any] = {
    "version": 0,
    "sales_ver": -1,
    "sales_df": None,
    "feat_ver": -1,
    "feat_df": None,
    "inv": {},
    "alerts_ver": -1,
    "alerts": None,
    "cohorts_ver": -1,
    "cohorts": None,
}


def _bump_data_version() -> None:
    _ANALYTICS_CACHE["version"] += 1


def _get_cached_sales_df(db: Session):
    ver = _ANALYTICS_CACHE["version"]
    if _ANALYTICS_CACHE["sales_df"] is None or _ANALYTICS_CACHE["sales_ver"] != ver:
        _ANALYTICS_CACHE["sales_df"] = clean_sales_dataframe(load_sales_dataframe(db))
        _ANALYTICS_CACHE["sales_ver"] = ver
    return _ANALYTICS_CACHE["sales_df"]


def _get_cached_inv_summary(db: Session, lead_time_days: float = 2.0):
    ver = _ANALYTICS_CACHE["version"]
    key = (ver, round(float(lead_time_days), 2))
    if key not in _ANALYTICS_CACHE["inv"]:
        if len(_ANALYTICS_CACHE["inv"]) > 8:
            _ANALYTICS_CACHE["inv"].clear()
        sales_df = _get_cached_sales_df(db)
        _ANALYTICS_CACHE["inv"][key] = compute_inventory_summary(db, sales_df, lead_time_days=lead_time_days)
    return _ANALYTICS_CACHE["inv"][key]


def _execute_market_tick_sync(shock_type: str | None = None, product_id: str = "P101") -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]], int | None]:
    with SessionLocal() as db:
        if shock_type == "demand_spike":
            events = emit_live_market_tick(
                db,
                demand_multiplier=2.85,
                demand_spike_pid=product_id,
                festival_name="Diwali Flash Surge",
            )
        elif shock_type == "competitor_drop":
            events = emit_live_market_tick(
                db,
                competitor_shock_pid=product_id,
                competitor_shock_mult=0.84,
            )
        elif shock_type == "sudden_stockout":
            events = emit_live_market_tick(db, stockout_pid=product_id)
        elif shock_type == "supply_delay":
            events = emit_live_market_tick(db, supply_delay_pid=product_id)
        else:
            events = emit_live_market_tick(db)

        refresh_predictions_and_recommendations(db)
        stream_state.tick_count += 1
        stream_state.last_tick_at = utc_now().isoformat()
        stream_state.last_events = events
        _append_event_feed(_format_event_feed_from_tick(events))

        run_id = None
        if shock_type is not None:
            run_summary = {"shock_type": shock_type, "product_id": product_id, "events": events}
            sim_run = SimulatorRun(
                scenario_type=shock_type,
                product_id=product_id,
                summary_json=json.dumps(run_summary, default=str),
            )
            db.add(sim_run)
            db.commit()
            db.refresh(sim_run)
            run_id = sim_run.id

        overview = _assemble_overview(db)
        products = _assemble_products_list(db)
        _bump_data_version()
        return events, overview, products, run_id


async def _background_market_loop() -> None:
    while True:
        await asyncio.sleep(stream_state.interval_seconds)
        if not stream_state.running:
            continue
        try:
            async with stream_state.lock:
                events, overview, products, _ = await asyncio.to_thread(_execute_market_tick_sync)
            await broadcast_live_payload(
                {
                    "type": "market_tick",
                    "overview": overview,
                    "products": products,
                    "events": events,
                    "event_feed": stream_state.event_feed[:20],
                }
            )
        except Exception as exc:
            print(f"[PricePulse Stream] tick error: {exc}")


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    with SessionLocal() as db:
        bootstrap_pipeline(db)
    task = asyncio.create_task(_background_market_loop())
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    title="PricePulse AI – Real-Time Dynamic Pricing & Causal Demand Intelligence API",
    version="2.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Health, Overview & Products
# ---------------------------------------------------------------------------

@app.get("/api/health")
@app.get("/monitoring/health")
def health_check(db: Session = Depends(get_db)) -> dict[str, Any]:
    overview = _assemble_overview(db)
    return {
        "status": "ok",
        "service": "PricePulse AI",
        "tick_count": stream_state.tick_count,
        "avg_latency_ms": overview["business_kpis"]["avg_latency_ms"],
        "kill_switch_active": overview["kill_switch_active"],
    }


@app.get("/api/overview")
def get_overview(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _assemble_overview(db)


@app.get("/api/products")
@app.get("/products")
def get_products(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {
        "products": _assemble_products_list(db),
        "recent_events": stream_state.last_events,
        "event_feed": stream_state.event_feed[:20],
    }


@app.post("/api/products")
@app.post("/products")
def create_product(
    req: CreateProductRequest,
    x_role: str | None = Header(default="admin"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_role(x_role, {"admin", "manager"})
    if req.current_price <= req.cost_price:
        raise HTTPException(status_code=400, detail="Selling price must exceed unit cost price.")
    if req.current_price > req.mrp:
        raise HTTPException(status_code=400, detail="Selling price cannot exceed legal MRP ceiling.")

    if req.product_id:
        pid = req.product_id.strip().upper()
    else:
        existing_ids = {p.product_id for p in db.query(Product.product_id).all()}
        num = 107
        while f"P{num}" in existing_ids:
            num += 1
        pid = f"P{num}"

    if db.query(Product).filter(Product.product_id == pid).first():
        raise HTTPException(status_code=409, detail=f"Product ID {pid} already exists.")

    min_p = round(max(req.cost_price * 1.10, req.current_price * 0.72), 2)
    max_p = round(min(req.mrp, req.current_price * 1.30), 2)
    comp_p = round(float(req.competitor_price or req.current_price * 0.96), 2)

    prod = Product(
        product_id=pid,
        name=req.name.strip(),
        category=req.category.strip(),
        current_price=round(req.current_price, 2),
        cost_price=round(req.cost_price, 2),
        min_price=min(min_p, round(req.current_price, 2)),
        max_price=max(max_p, round(req.current_price, 2)),
        mrp=round(req.mrp, 2),
        gst_rate=0.18,
        margin_floor_pct=0.08,
        max_change_pct=0.15,
        max_daily_changes=2,
        base_demand=req.base_demand,
        true_elasticity=-1.45,
        is_essential=False,
    )
    db.add(prod)
    db.add(Inventory(product_id=pid, available_units=req.initial_inventory, reorder_point=40, restock_eta_hours=24.0))
    now_ts = utc_now()
    db.add(
        CompetitorPrice(
            timestamp=now_ts,
            product_id=pid,
            competitor_name="MarketLeader",
            competitor_price=comp_p,
            in_stock=True,
            source="user_onboarding",
        )
    )
    db.add(
        Sale(
            timestamp=now_ts,
            product_id=pid,
            price=round(req.current_price, 2),
            cost_price=round(req.cost_price, 2),
            competitor_price=comp_p,
            units_sold=max(1, int(req.base_demand)),
            revenue=round(req.current_price * max(1, int(req.base_demand)), 2),
            profit=round((req.current_price - req.cost_price) * max(1, int(req.base_demand)), 2),
            inventory=req.initial_inventory,
            views=320,
            cart_additions=42,
            data_source="user_onboarding",
        )
    )
    db.commit()
    refresh_predictions_and_recommendations(db, target_product_ids=[pid])
    _bump_data_version()
    return {
        "status": "created",
        "product_id": pid,
        "overview": _assemble_overview(db),
        "products": _assemble_products_list(db),
    }


@app.get("/api/products/{product_id}/detail")
@app.get("/products/{product_id}")
def get_product_detail(product_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    return _build_product_detail_payload(product_id, db)


# ---------------------------------------------------------------------------
# Forecast, Elasticity & Direct Optimize
# ---------------------------------------------------------------------------

@app.get("/products/{product_id}/forecast")
def get_product_forecast(
    product_id: str,
    horizon: int = Query(default=60, ge=15, le=120),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    detail = _build_product_detail_payload(product_id, db)
    horizons = detail["horizons"]
    key = str(horizon) if str(horizon) in horizons else (60 if 60 in horizons else "30")
    selected = horizons.get(key) or horizons.get(int(key) if isinstance(key, str) and key.isdigit() else key) or {}
    return {
        "product_id": product_id,
        "horizon_minutes": horizon,
        "p10": selected.get("low"),
        "p50": selected.get("predicted"),
        "p90": selected.get("high"),
        "all_horizons": horizons,
    }


@app.get("/products/{product_id}/elasticity")
def get_product_elasticity(product_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    detail = _build_product_detail_payload(product_id, db)
    return {
        "product_id": product_id,
        "ols": detail["elasticity"],
        "causal_dml": detail["causal_dml"],
    }


@app.post("/optimize")
@app.post("/api/simulate/what-if")
def optimize_or_simulate(req: WhatIfRequest | OptimizeRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    if isinstance(req, WhatIfRequest):
        product_id = req.product_id
        candidate_price = req.candidate_price
        comp_price = req.competitor_price
        inventory = req.inventory
        temperature = req.temperature
        holiday = req.holiday
        discount = req.discount
    else:
        product_id = req.product_id
        candidate_price = req.price
        comp_price = req.competitor_price
        inventory = req.inventory
        temperature = req.temperature
        holiday = req.holiday
        discount = 0.0

    prod = db.query(Product).filter(Product.product_id == product_id).first()
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")

    inv_row = db.query(Inventory).filter(Inventory.product_id == product_id).first()
    comp_row = (
        db.query(CompetitorPrice)
        .filter(CompetitorPrice.product_id == product_id)
        .order_by(CompetitorPrice.timestamp.desc(), CompetitorPrice.id.desc())
        .first()
    )

    eff_inv = inventory if inventory is not None else (inv_row.available_units if inv_row else 120)
    eff_comp = comp_price if comp_price is not None else (comp_row.competitor_price if comp_row else prod.current_price * 0.96)

    recent_sales = (
        db.query(Sale)
        .filter(Sale.product_id == prod.product_id)
        .order_by(Sale.timestamp.desc(), Sale.id.desc())
        .limit(20)
        .all()
    )
    recent_sales = list(reversed(recent_sales))
    recent_units = [float(s.units_sold) for s in recent_sales] or [prod.base_demand]
    recent_invs = [float(s.inventory) for s in recent_sales] or [float(eff_inv)]
    latest_sale = recent_sales[-1] if recent_sales else None

    dml_art = load_causal_dml_artifact() or {}
    elast_art = load_elasticity_artifact() or {}
    demand_art = load_demand_artifact()
    elast = float(
        dml_art.get("products", {}).get(prod.product_id, {}).get(
            "causal_elasticity",
            elast_art.get("products", {}).get(prod.product_id, {}).get("elasticity", prod.true_elasticity or -1.45),
        )
    )

    cat_peers = db.query(Product).filter(Product.category == prod.category).all()
    cat_avg = sum(p.current_price for p in cat_peers) / max(len(cat_peers), 1)

    base_prod_dict = {
        "product_id": prod.product_id,
        "name": prod.name,
        "category": prod.category,
        "current_price": prod.current_price,
        "cost_price": prod.cost_price,
        "min_price": prod.min_price,
        "max_price": prod.max_price,
        "mrp": prod.mrp,
        "gst_rate": prod.gst_rate,
        "margin_floor_pct": getattr(prod, "margin_floor_pct", 0.08),
        "max_change_pct": 0.35,
        "max_daily_changes": prod.max_daily_changes,
        "base_demand": prod.base_demand,
        "is_essential": prod.is_essential,
    }

    result = optimize_price(
        product=base_prod_dict,
        recent_units=recent_units,
        recent_inventories=recent_invs,
        competitor_price=eff_comp,
        inventory=eff_inv,
        views=latest_sale.views if latest_sale else 350,
        cart_additions=latest_sale.cart_additions if latest_sale else 45,
        temperature=temperature,
        discount=discount,
        holiday=holiday,
        elasticity=elast,
        demand_artifact=demand_art,
        price_override=candidate_price,
        category_avg_price=cat_avg,
        include_shap=False,
    )
    optimal_for_scenario = optimize_price(
        product={**base_prod_dict, "max_change_pct": prod.max_change_pct},
        recent_units=recent_units,
        recent_inventories=recent_invs,
        competitor_price=eff_comp,
        inventory=eff_inv,
        views=latest_sale.views if latest_sale else 350,
        cart_additions=latest_sale.cart_additions if latest_sale else 45,
        temperature=temperature,
        discount=discount,
        holiday=holiday,
        elasticity=elast,
        demand_artifact=demand_art,
        category_avg_price=cat_avg,
        include_shap=False,
    )
    result["optimal_recommended_price"] = optimal_for_scenario["recommended_price"]
    result["optimal_expected_profit"] = optimal_for_scenario["expected_profit"]
    return result


# ---------------------------------------------------------------------------
# Event-Driven Ingestion Endpoints
# ---------------------------------------------------------------------------

@app.post("/events/sale")
async def ingest_sale_event(req: SaleEventRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    t0 = time.perf_counter()
    qty = req.units_sold if req.units_sold is not None else (req.quantity if req.quantity is not None else 1)
    raw_price = req.price if req.price is not None else req.selling_price
    check = check_and_validate_event(
        db,
        event_id=req.event_id,
        event_type="sale",
        product_id=req.product_id,
        source=req.source,
        event_timestamp_raw=req.event_timestamp,
        payload=req.model_dump(),
        price_to_check=raw_price,
        quantity_to_check=qty,
        start_perf=t0,
        freshness_stream="sales",
    )
    if check["duplicate"]:
        stream_state.duplicates_blocked += 1
        return {"status": "duplicate_ignored", "idempotent": True, "event_id": check["event_id"]}

    prod = check["product"]
    event_ts = check["event_ts"]
    inv = db.query(Inventory).filter(Inventory.product_id == prod.product_id).first()
    comp_trust = resolve_trusted_competitor(db, prod)
    price = float(raw_price or prod.current_price)
    new_inv = max((inv.available_units if inv else 100) - qty, 0)
    if inv:
        inv.available_units = new_inv
        inv.updated_at = utc_now()

    db.add(
        Sale(
            timestamp=event_ts,
            product_id=prod.product_id,
            price=price,
            cost_price=prod.cost_price,
            competitor_price=float(comp_trust["trusted_price"]),
            units_sold=qty,
            revenue=round(price * qty, 2),
            profit=round((price - prod.cost_price) * qty, 2),
            inventory=new_inv,
            views=req.views,
            cart_additions=req.cart_additions,
            data_source=req.source,
        )
    )
    db.commit()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    _record_event_audit(
        db,
        event_id=check["event_id"],
        event_type="sale",
        product_id=prod.product_id,
        source=req.source,
        event_timestamp=event_ts,
        validation_status="PASSED",
        data_status=check["data_status"],
        rejection_reason=None,
        processing_ms=elapsed_ms,
        payload={"units_sold": qty, "price": price, "inventory_after": new_inv},
    )
    recs = refresh_predictions_and_recommendations(db, target_product_ids=[prod.product_id])
    _bump_data_version()
    _append_event_feed([
        {
            "timestamp": utc_now().isoformat(),
            "product_id": prod.product_id,
            "product_name": prod.name,
            "message": f"Sale [{check['event_id']}]: {qty} u sold @ ₹{price:,.0f} ({req.source}, {check['data_status']})",
            "severity": "warning" if new_inv <= (inv.reorder_point if inv else 40) else "info",
            "trigger": "sale_event",
        }
    ])
    await broadcast_live_payload({"type": "event_reopt", "overview": _assemble_overview(db), "products": _assemble_products_list(db), "event_feed": stream_state.event_feed[:20]})
    return {
        "status": "ingested",
        "event_id": check["event_id"],
        "validation_status": "PASSED",
        "data_status": check["data_status"],
        "processing_ms": round(elapsed_ms, 2),
        "recommendation": recs[0] if recs else None,
    }


@app.post("/events/competitor")
async def ingest_competitor_event(req: CompetitorEventRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    t0 = time.perf_counter()
    check = check_and_validate_event(
        db,
        event_id=req.event_id,
        event_type="competitor_price",
        product_id=req.product_id,
        source=req.source,
        event_timestamp_raw=req.event_timestamp,
        payload=req.model_dump(),
        price_to_check=req.competitor_price,
        start_perf=t0,
        freshness_stream="competitor",
    )
    if check["duplicate"]:
        stream_state.duplicates_blocked += 1
        return {"status": "duplicate_ignored", "idempotent": True, "event_id": check["event_id"]}

    prod = check["product"]
    event_ts = check["event_ts"]
    db.add(
        CompetitorPrice(
            timestamp=event_ts,
            product_id=prod.product_id,
            competitor_name=f"{req.competitor_name} ({req.competitor_id})",
            competitor_price=req.competitor_price,
            in_stock=req.in_stock,
            source=req.source,
        )
    )
    db.commit()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    comp_data_status = "UNAVAILABLE" if not req.in_stock else check["data_status"]
    _record_event_audit(
        db,
        event_id=check["event_id"],
        event_type="competitor_price",
        product_id=prod.product_id,
        source=req.source,
        event_timestamp=event_ts,
        validation_status="PASSED",
        data_status=comp_data_status,
        rejection_reason=None,
        processing_ms=elapsed_ms,
        payload=req.model_dump(),
    )
    recs = refresh_predictions_and_recommendations(db, target_product_ids=[prod.product_id])
    _bump_data_version()
    _append_event_feed([
        {
            "timestamp": utc_now().isoformat(),
            "product_id": prod.product_id,
            "product_name": prod.name,
            "message": f"{req.competitor_name} [{comp_data_status}]: ₹{req.competitor_price:,.0f} on {prod.name}",
            "severity": "warning" if comp_data_status != "FRESH" or req.competitor_price < prod.current_price else "info",
            "trigger": "competitor_event",
        }
    ])
    await broadcast_live_payload({"type": "event_reopt", "overview": _assemble_overview(db), "products": _assemble_products_list(db), "event_feed": stream_state.event_feed[:20]})
    return {
        "status": "ingested",
        "event_id": check["event_id"],
        "validation_status": "PASSED",
        "data_status": comp_data_status,
        "processing_ms": round(elapsed_ms, 2),
        "recommendation": recs[0] if recs else None,
    }


@app.post("/events/inventory")
async def ingest_inventory_event(req: InventoryEventRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    t0 = time.perf_counter()
    check = check_and_validate_event(
        db,
        event_id=req.event_id,
        event_type="inventory",
        product_id=req.product_id,
        source=req.source,
        event_timestamp_raw=req.event_timestamp,
        payload=req.model_dump(),
        quantity_to_check=req.available_units,
        start_perf=t0,
        freshness_stream="inventory",
    )
    if check["duplicate"]:
        stream_state.duplicates_blocked += 1
        return {"status": "duplicate_ignored", "idempotent": True, "event_id": check["event_id"]}

    prod = check["product"]
    event_ts = check["event_ts"]
    inv = db.query(Inventory).filter(Inventory.product_id == req.product_id).first()
    if inv:
        inv.available_units = req.available_units
        inv.restock_eta_hours = req.restock_eta_hours
        inv.updated_at = event_ts
    else:
        db.add(Inventory(product_id=req.product_id, available_units=req.available_units, restock_eta_hours=req.restock_eta_hours, updated_at=event_ts))
    db.commit()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    _record_event_audit(
        db,
        event_id=check["event_id"],
        event_type="inventory",
        product_id=prod.product_id,
        source=req.source,
        event_timestamp=event_ts,
        validation_status="PASSED",
        data_status=check["data_status"],
        rejection_reason=None,
        processing_ms=elapsed_ms,
        payload=req.model_dump(),
    )
    recs = refresh_predictions_and_recommendations(db, target_product_ids=[prod.product_id])
    _bump_data_version()
    _append_event_feed([
        {
            "timestamp": utc_now().isoformat(),
            "product_id": prod.product_id,
            "product_name": prod.name,
            "message": f"Inventory [{check['event_id']}]: {req.available_units} u (ETA {req.restock_eta_hours}h)",
            "severity": "critical" if req.available_units <= 40 else "info",
            "trigger": "inventory_event",
        }
    ])
    await broadcast_live_payload({"type": "event_reopt", "overview": _assemble_overview(db), "products": _assemble_products_list(db), "event_feed": stream_state.event_feed[:20]})
    return {
        "status": "ingested",
        "event_id": check["event_id"],
        "validation_status": "PASSED",
        "data_status": check["data_status"],
        "processing_ms": round(elapsed_ms, 2),
        "recommendation": recs[0] if recs else None,
    }


@app.post("/events/customer")
async def ingest_customer_event(req: CustomerEventRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Ingest storefront funnel signals (views/carts/checkouts/purchases) into aggregate SKU metrics."""
    t0 = time.perf_counter()
    check = check_and_validate_event(
        db,
        event_id=req.event_id,
        event_type=f"customer:{req.event_type}",
        product_id=req.product_id,
        source=req.source,
        event_timestamp_raw=req.event_timestamp,
        payload=req.model_dump(),
        quantity_to_check=req.count,
        start_perf=t0,
        freshness_stream="customer_activity",
    )
    if check["duplicate"]:
        stream_state.duplicates_blocked += 1
        return {"status": "duplicate_ignored", "idempotent": True, "event_id": check["event_id"]}

    metric = apply_customer_event(
        db,
        product_id=req.product_id,
        event_action=req.event_type,
        count=req.count,
        source=req.source,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    _record_event_audit(
        db,
        event_id=check["event_id"],
        event_type=req.event_type,
        product_id=req.product_id,
        source=req.source,
        event_timestamp=check["event_ts"],
        validation_status="PASSED",
        data_status=check["data_status"],
        rejection_reason=None,
        processing_ms=elapsed_ms,
        payload=req.model_dump(),
    )
    return {
        "status": "ingested",
        "event_id": check["event_id"],
        "product_id": req.product_id,
        "event_type": req.event_type,
        "processing_ms": round(elapsed_ms, 2),
        "funnel": {
            "views_5m": metric.views_5m,
            "cart_adds_5m": metric.cart_adds_5m,
            "checkout_starts_5m": metric.checkout_starts_5m,
            "purchases_5m": metric.purchases_5m,
            "removals_5m": metric.removals_5m,
            "conversion_rate_pct": metric.conversion_rate_pct,
        },
    }


@app.post("/webhooks/shopify")
async def receive_shopify_webhook(
    request: Request,
    db: Session = Depends(get_db),
    x_shopify_topic: str | None = Header(default="orders/create"),
    x_shopify_webhook_id: str | None = Header(default=None),
    x_shopify_hmac_sha256: str | None = Header(default=None),
) -> dict[str, Any]:
    """Receive near-real-time Shopify store webhooks (orders/create, inventory_levels/update, products/update)."""
    raw_body = await request.body()
    shopify_secret = os.getenv("SHOPIFY_WEBHOOK_SECRET", "")
    if shopify_secret:
        if not x_shopify_hmac_sha256:
            raise HTTPException(status_code=401, detail="Missing X-Shopify-Hmac-Sha256 header.")
        digest = base64.b64encode(hmac.new(shopify_secret.encode("utf-8"), raw_body, hashlib.sha256).digest()).decode("utf-8")
        if not hmac.compare_digest(digest, x_shopify_hmac_sha256.strip()):
            raise HTTPException(status_code=401, detail="Invalid Shopify HMAC signature.")

    try:
        body = json.loads(raw_body.decode("utf-8") or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Malformed JSON webhook payload.") from exc

    topic = (x_shopify_topic or "orders/create").strip().lower()
    webhook_id = x_shopify_webhook_id or body.get("event_id")

    if topic in {"orders/create", "orders/cancelled"}:
        line_items = body.get("line_items") or []
        first = line_items[0] if line_items else {}
        pid = body.get("product_id") or first.get("sku") or "P101"
        qty = int(first.get("quantity") or body.get("quantity") or 1)
        price = float(first.get("price") or body.get("price") or 0) or None
        if topic == "orders/cancelled":
            inv = db.query(Inventory).filter(Inventory.product_id == pid).first()
            restock_units = (inv.available_units if inv else 100) + qty
            return await ingest_inventory_event(
                InventoryEventRequest(event_id=webhook_id, product_id=pid, available_units=restock_units, source="shopify_webhook"),
                db,
            )
        return await ingest_sale_event(
            SaleEventRequest(event_id=webhook_id, product_id=pid, units_sold=qty, price=price, source="shopify_webhook"),
            db,
        )

    if topic == "inventory_levels/update":
        pid = body.get("product_id") or body.get("sku") or "P101"
        avail = int(body.get("available", body.get("available_units", 0)))
        return await ingest_inventory_event(
            InventoryEventRequest(event_id=webhook_id, product_id=pid, available_units=avail, source="shopify_webhook"),
            db,
        )

    return {"status": "ignored", "topic": topic, "webhook_id": webhook_id}


@app.get("/reliability/status")
@app.get("/api/reliability/status")
def get_reliability_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return 5-stream freshness status, competitor feed trust per SKU, and recent audit log."""
    return build_reliability_report(db)


@app.get("/analytics/system-performance")
@app.get("/api/analytics/system-performance")
def get_realtime_system_performance(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return the 5 Real-Time System Performance metrics proving end-to-end reliability."""
    return compute_realtime_system_performance(db, duplicate_blocked_count=stream_state.duplicates_blocked)


@app.post("/reliability/simulate-test")
@app.post("/api/reliability/simulate-test")
async def run_reliability_showcase_test(req: ReliabilityTestRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Run an interactive demonstration of Data Reliability Engine defenses."""
    prod = db.query(Product).filter(Product.product_id == req.product_id).first()
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")

    if req.action == "stale_competitor":
        stale_ts = utc_now() - timedelta(hours=3, minutes=15)
        stale_price = round(prod.current_price * 0.86, 2)
        db.add(
            CompetitorPrice(
                timestamp=stale_ts,
                product_id=prod.product_id,
                competitor_name="LegacyFeed (3h old)",
                competitor_price=stale_price,
                in_stock=True,
                source="stale_feed_sim",
            )
        )
        db.commit()
        refresh_predictions_and_recommendations(db, target_product_ids=[prod.product_id])
        _bump_data_version()
        _append_event_feed([{
            "timestamp": utc_now().isoformat(),
            "product_id": prod.product_id,
            "product_name": prod.name,
            "message": f"Stale Competitor Feed (3h 15m old, ₹{stale_price:,.0f}) EXCLUDED — Safety Hold engaged on {prod.name}",
            "severity": "warning",
            "trigger": "reliability_stale_hold",
        }])
        await broadcast_live_payload({"type": "event_reopt", "overview": _assemble_overview(db), "products": _assemble_products_list(db), "event_feed": stream_state.event_feed[:20]})
        return {"action": req.action, "product_id": prod.product_id, "message": f"Marked competitor feed 3h15m STALE for {prod.product_id}; excluded stale price & engaged Safety Hold."}

    if req.action == "refresh_competitor":
        fresh_price = round(prod.current_price * 0.94, 2)
        return await ingest_competitor_event(
            CompetitorEventRequest(
                product_id=prod.product_id,
                competitor_price=fresh_price,
                competitor_name="MarketLeader",
                source="authorized_api",
            ),
            db,
        )

    if req.action == "duplicate_event":
        dup_id = f"DUP-{prod.product_id}-{int(time.time())}"
        first = await ingest_sale_event(
            SaleEventRequest(event_id=dup_id, product_id=prod.product_id, units_sold=1, source="store_webhook"),
            db,
        )
        second = await ingest_sale_event(
            SaleEventRequest(event_id=dup_id, product_id=prod.product_id, units_sold=1, source="store_webhook"),
            db,
        )
        return {
            "action": req.action,
            "event_id": dup_id,
            "first_attempt": first.get("status"),
            "second_attempt": second.get("status"),
            "idempotent": second.get("idempotent", False),
            "message": f"Sent {dup_id} twice: 1st ingested, 2nd safely deduplicated without double-counting.",
        }

    if req.action == "invalid_price":
        try:
            await ingest_competitor_event(
                CompetitorEventRequest(
                    product_id=prod.product_id,
                    competitor_price=-50.0,
                    competitor_name="CorruptedFeed",
                    source="bad_scraper",
                ),
                db,
            )
        except HTTPException as exc:
            return {
                "action": req.action,
                "blocked_status_code": exc.status_code,
                "reason": exc.detail,
                "message": f"Reliability Engine caught & rejected invalid price (-₹50) with HTTP {exc.status_code}.",
            }
        return {"action": req.action, "message": "Validation check executed."}

    # customer_burst: realistic storefront funnel burst (40 views, 6 carts, 2 checkouts, 1 purchase)
    for ev_t, cnt in [("product_viewed", 40), ("add_to_cart", 6), ("checkout_started", 2), ("purchase_completed", 1)]:
        await ingest_customer_event(
            CustomerEventRequest(product_id=prod.product_id, event_type=ev_t, count=cnt, source="demo_storefront"),
            db,
        )
    return {"action": req.action, "product_id": prod.product_id, "message": f"Recorded storefront burst (40 views, 6 carts, 2 checkouts, 1 purchase) for {prod.product_id}."}


# ---------------------------------------------------------------------------
# Recommendations, Approvals, Explanations & Pricing History
# ---------------------------------------------------------------------------

def _serialize_recommendation(r: PriceRecommendation, prod_names: dict[str, str]) -> dict[str, Any]:
    return {
        "id": r.id,
        "created_at": r.created_at.isoformat(),
        "product_id": r.product_id,
        "product_name": prod_names.get(r.product_id, r.product_id),
        "current_price": r.current_price,
        "recommended_price": r.recommended_price,
        "applied_price": r.applied_price,
        "competitor_price": r.competitor_price,
        "predicted_demand": r.predicted_demand,
        "pred_low": r.pred_low,
        "pred_high": r.pred_high,
        "available_inventory": r.available_inventory,
        "expected_revenue": r.expected_revenue,
        "expected_profit": r.expected_profit,
        "elasticity": r.elasticity,
        "causal_elasticity": r.causal_elasticity,
        "confidence_low": r.confidence_low,
        "confidence_high": r.confidence_high,
        "confidence_level": r.confidence_level,
        "guardrail_status": r.guardrail_status,
        "model_version": r.model_version,
        "latency_ms": r.latency_ms,
        "status": r.status,
        "requires_approval": r.requires_approval,
        "explanation": r.explanation,
        "constraint_notes": r.constraint_notes,
        "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
        "reviewed_by": r.reviewed_by,
    }


@app.get("/api/recommendations")
@app.get("/recommendations")
def get_recommendations(
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    q = db.query(PriceRecommendation)
    if status == "pending":
        q = q.filter(PriceRecommendation.status == "pending_review")
    elif status:
        q = q.filter(PriceRecommendation.status == status)
    else:
        q = q.filter(PriceRecommendation.status != "superseded")

    rows = q.order_by(PriceRecommendation.id.desc()).limit(50).all()
    prod_names = {p.product_id: p.name for p in db.query(Product).all()}
    return {"recommendations": [_serialize_recommendation(r, prod_names) for r in rows]}


@app.get("/recommendations/{rec_id}/explain")
@app.get("/api/recommendations/{rec_id}/explain")
def explain_recommendation(rec_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    rec = db.query(PriceRecommendation).filter(PriceRecommendation.id == rec_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Recommendation not found.")
    prod = db.query(Product).filter(Product.product_id == rec.product_id).first()
    return {
        "recommendation_id": rec.id,
        "product_id": rec.product_id,
        "product_name": prod.name if prod else rec.product_id,
        "model_version": rec.model_version,
        "confidence_level": rec.confidence_level,
        "guardrail_status": rec.guardrail_status,
        "explanation": rec.explanation,
        "constraint_notes": rec.constraint_notes,
        "shap_drivers": json.loads(rec.shap_json) if rec.shap_json else [],
        "feature_snapshot": json.loads(rec.feature_snapshot_json) if rec.feature_snapshot_json else {},
        "guardrail_config": json.loads(rec.guardrail_config_json) if rec.guardrail_config_json else {},
    }


@app.post("/api/recommendations/{rec_id}/approve")
@app.post("/recommendations/{rec_id}/approve")
def approve_recommendation(
    rec_id: int,
    body: ApprovalRequest,
    x_role: str | None = Header(default="manager"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_role(x_role, {"manager", "admin"})

    if is_kill_switch_active(db):
        raise HTTPException(status_code=409, detail="Global pricing Kill Switch is active. Disable it before applying price updates.")

    rec = db.query(PriceRecommendation).filter(PriceRecommendation.id == rec_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Recommendation not found.")

    prod = db.query(Product).filter(Product.product_id == rec.product_id).first()
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")

    chosen_price = float(body.applied_price if body.applied_price is not None else rec.recommended_price)
    if chosen_price > prod.mrp:
        raise HTTPException(status_code=400, detail=f"Applied price ₹{chosen_price} exceeds legal MRP ceiling ₹{prod.mrp}.")
    margin_floor = prod.cost_price * (1.0 + getattr(prod, "margin_floor_pct", 0.08))
    if chosen_price < max(prod.min_price, margin_floor) or chosen_price > prod.max_price:
        raise HTTPException(
            status_code=400,
            detail=f"Applied price ₹{chosen_price} violates configured guardrails [₹{max(prod.min_price, margin_floor):.0f}, ₹{prod.max_price:.0f}].",
        )
    step_pct = abs(chosen_price - prod.current_price) / max(prod.current_price, 1.0)
    if step_pct > prod.max_change_pct + 1e-4:
        raise HTTPException(
            status_code=400,
            detail=f"Applied price ₹{chosen_price} exceeds ±{int(prod.max_change_pct * 100)}% step guardrail from ₹{prod.current_price:.0f}.",
        )

    old_price = prod.current_price
    prod.current_price = round(chosen_price, 2)
    prod.updated_at = utc_now()

    rec.applied_price = round(chosen_price, 2)
    rec.status = "approved"
    rec.reviewed_at = utc_now()
    rec.reviewed_by = body.reviewer

    db.add(
        PricingHistory(
            product_id=prod.product_id,
            old_price=old_price,
            recommended_price=rec.recommended_price,
            applied_price=rec.applied_price,
            expected_demand=rec.predicted_demand,
            expected_profit=rec.expected_profit,
            action="approved" if body.applied_price is None else "overridden",
            reason=body.notes or rec.explanation,
        )
    )
    db.commit()
    _bump_data_version()
    return {
        "status": "approved",
        "product_id": prod.product_id,
        "old_price": old_price,
        "applied_price": prod.current_price,
        "overview": _assemble_overview(db),
        "products": _assemble_products_list(db),
    }


@app.post("/api/recommendations/{rec_id}/reject")
@app.post("/recommendations/{rec_id}/reject")
def reject_recommendation(
    rec_id: int,
    body: RejectRequest,
    x_role: str | None = Header(default="manager"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_role(x_role, {"manager", "admin"})

    rec = db.query(PriceRecommendation).filter(PriceRecommendation.id == rec_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Recommendation not found.")

    rec.status = "rejected"
    rec.applied_price = rec.current_price
    rec.reviewed_at = utc_now()
    rec.reviewed_by = body.reviewer

    db.add(
        PricingHistory(
            product_id=rec.product_id,
            old_price=rec.current_price,
            recommended_price=rec.recommended_price,
            applied_price=rec.current_price,
            expected_demand=rec.predicted_demand,
            expected_profit=rec.expected_profit,
            action="rejected",
            reason=body.reason,
        )
    )
    db.commit()
    _bump_data_version()
    return {
        "status": "rejected",
        "recommendation_id": rec.id,
        "overview": _assemble_overview(db),
        "products": _assemble_products_list(db),
    }


@app.get("/api/pricing-history")
@app.get("/products/{product_id}/price-history")
def get_pricing_history(product_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    q = db.query(PricingHistory)
    if product_id:
        q = q.filter(PricingHistory.product_id == product_id)
    rows = q.order_by(PricingHistory.id.desc()).limit(40).all()
    prod_names = {p.product_id: p.name for p in db.query(Product).all()}
    return {
        "history": [
            {
                "id": h.id,
                "changed_at": h.changed_at.isoformat(),
                "product_id": h.product_id,
                "product_name": prod_names.get(h.product_id, h.product_id),
                "old_price": h.old_price,
                "recommended_price": h.recommended_price,
                "applied_price": h.applied_price,
                "expected_demand": h.expected_demand,
                "expected_profit": h.expected_profit,
                "actual_demand": h.actual_demand,
                "actual_profit": h.actual_profit,
                "action": h.action,
                "reason": h.reason,
            }
            for h in rows
        ]
    }


# ---------------------------------------------------------------------------
# Admin-Only Auth & Governance Control Center (Strictly Protected)
# ---------------------------------------------------------------------------

@app.post("/admin/auth/login")
def admin_login(req: AdminLoginRequest) -> dict[str, Any]:
    if not verify_admin_credentials(req.username, req.pin):
        raise HTTPException(status_code=401, detail="Invalid Admin username or PIN.")
    return issue_admin_token(req.username.strip())


@app.post("/admin/auth/logout")
def admin_logout(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    revoke_admin_token(extract_bearer_token(authorization))
    return {"status": "logged_out"}


@app.get("/admin/auth/status")
def admin_auth_status(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    payload = verify_admin_token(extract_bearer_token(authorization))
    return {
        "authenticated": payload is not None,
        "admin_user": payload.get("sub") if payload else None,
        "expires_at": payload.get("exp") if payload else None,
    }


@app.get("/admin/overview")
def admin_system_overview(
    _admin: dict[str, Any] = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    events_log = LIVE_EVENTS_DIR / "events.jsonl"
    log_lines = 0
    if events_log.exists():
        with open(events_log, encoding="utf-8") as fp:
            log_lines = sum(1 for _ in fp)

    return {
        "admin_user": _admin.get("sub"),
        "tables": {
            "products": db.query(Product).count(),
            "sales": db.query(Sale).count(),
            "recommendations": db.query(PriceRecommendation).count(),
            "pricing_history": db.query(PricingHistory).count(),
            "simulator_runs": db.query(SimulatorRun).count(),
        },
        "cache": {
            "data_version": _ANALYTICS_CACHE["version"],
            "monitoring_cached": _MONITORING_CACHE["data"] is not None,
        },
        "stream": {
            "running": stream_state.running,
            "tick_count": stream_state.tick_count,
            "connected_ws_clients": len(stream_state.clients),
            "events_jsonl_lines": log_lines,
        },
        "kill_switch_active": is_kill_switch_active(db),
    }


@app.get("/admin/events-log")
def admin_events_log(
    limit: int = Query(default=25, ge=5, le=100),
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    events_log = LIVE_EVENTS_DIR / "events.jsonl"
    if not events_log.exists():
        return {"events": []}
    with open(events_log, encoding="utf-8") as fp:
        lines = fp.readlines()[-limit:]
    parsed = []
    for ln in reversed(lines):
        try:
            parsed.append(json.loads(ln))
        except Exception:
            continue
    return {"events": parsed}


@app.get("/admin/audit-export")
def admin_audit_export(
    _admin: dict[str, Any] = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    recs = db.query(PriceRecommendation).order_by(PriceRecommendation.id.desc()).limit(100).all()
    hist = db.query(PricingHistory).order_by(PricingHistory.id.desc()).limit(100).all()
    return {
        "exported_by": _admin.get("sub"),
        "recommendations_count": len(recs),
        "history_count": len(hist),
        "recommendations": [
            {
                "id": r.id,
                "product_id": r.product_id,
                "current_price": r.current_price,
                "recommended_price": r.recommended_price,
                "applied_price": r.applied_price,
                "status": r.status,
                "model_version": r.model_version,
                "guardrail_status": r.guardrail_status,
                "reviewed_by": r.reviewed_by,
            }
            for r in recs
        ],
        "pricing_history": [
            {
                "id": h.id,
                "changed_at": h.changed_at.isoformat(),
                "product_id": h.product_id,
                "old_price": h.old_price,
                "applied_price": h.applied_price,
                "action": h.action,
            }
            for h in hist
        ],
    }


@app.post("/admin/system/reseed")
def admin_reseed_database(
    _admin: dict[str, Any] = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from src.data_ingestion.historical_generator import seed_database_if_empty

    db.query(PriceRecommendation).delete()
    db.query(PricingHistory).delete()
    db.query(DemandPrediction).delete()
    db.query(CompetitorPrice).delete()
    db.query(Sale).delete()
    db.query(Inventory).delete()
    db.query(SimulatorRun).delete()
    db.query(GovernanceState).delete()
    db.query(Product).delete()
    db.commit()

    seed_database_if_empty(db, days=30)
    refresh_predictions_and_recommendations(db)
    _MONITORING_CACHE["ts"] = 0.0
    _bump_data_version()
    return {
        "status": "reseeded",
        "overview": _assemble_overview(db),
        "products": _assemble_products_list(db),
    }


@app.post("/api/governance/kill-switch")
@app.post("/admin/kill-switch")
def toggle_kill_switch(
    _admin: dict[str, Any] = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = db.query(GovernanceState).filter(GovernanceState.key == "kill_switch_active").first()
    new_val = not (row and row.value.lower() == "true")
    if row:
        row.value = "true" if new_val else "false"
        row.updated_at = utc_now()
    else:
        db.add(GovernanceState(key="kill_switch_active", value="true" if new_val else "false"))
    db.commit()
    refresh_predictions_and_recommendations(db)
    _bump_data_version()
    return {
        "kill_switch_active": new_val,
        "overview": _assemble_overview(db),
        "products": _assemble_products_list(db),
    }


@app.put("/admin/guardrails/{product_id}")
@app.put("/api/admin/guardrails/{product_id}")
def update_guardrails(
    product_id: str,
    req: GuardrailUpdateRequest,
    _admin: dict[str, Any] = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    prod = db.query(Product).filter(Product.product_id == product_id).first()
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")
    if req.max_price > req.mrp:
        raise HTTPException(status_code=400, detail="max_price cannot exceed legal MRP ceiling.")
    if req.min_price > req.max_price:
        raise HTTPException(status_code=400, detail="min_price cannot exceed max_price.")

    prod.mrp = req.mrp
    prod.min_price = req.min_price
    prod.max_price = req.max_price
    prod.margin_floor_pct = req.margin_floor_pct
    prod.max_change_pct = req.max_change_pct
    prod.max_daily_changes = req.max_daily_changes
    prod.updated_at = utc_now()
    db.commit()
    refresh_predictions_and_recommendations(db, target_product_ids=[product_id])
    _bump_data_version()
    return {"status": "updated", "product_id": product_id}


# ---------------------------------------------------------------------------
# Simulator Scenarios, Experiments, Analyst & Monitoring
# ---------------------------------------------------------------------------

@app.post("/api/simulate/shock")
@app.post("/simulator/scenarios")
async def trigger_market_shock(req: ShockRequest) -> dict[str, Any]:
    async with stream_state.lock:
        events, overview, products, run_id = await asyncio.to_thread(
            _execute_market_tick_sync,
            req.shock_type,
            req.product_id,
        )

    await broadcast_live_payload(
        {
            "type": "market_tick",
            "shock": req.shock_type,
            "overview": overview,
            "products": products,
            "events": events,
            "event_feed": stream_state.event_feed[:20],
        }
    )
    return {
        "status": "triggered",
        "run_id": run_id,
        "shock_type": req.shock_type,
        "tick_count": stream_state.tick_count,
        "overview": overview,
        "products": products,
        "event_feed": stream_state.event_feed[:20],
    }


@app.get("/simulator/runs/{run_id}")
def get_simulator_run(run_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.query(SimulatorRun).filter(SimulatorRun.id == run_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Simulator run not found.")
    return {
        "id": row.id,
        "created_at": row.created_at.isoformat(),
        "scenario_type": row.scenario_type,
        "product_id": row.product_id,
        "summary": json.loads(row.summary_json),
    }


@app.get("/api/forecasting/models")
def get_forecasting_models() -> dict[str, Any]:
    metrics_path = MODELS_DIR / "model_metrics.json"
    if not metrics_path.exists():
        raise HTTPException(status_code=404, detail="Model metrics not found.")
    with open(metrics_path, encoding="utf-8") as fp:
        return json.load(fp)


@app.get("/api/elasticity")
def get_elasticity_summary() -> dict[str, Any]:
    elast_art = load_elasticity_artifact()
    dml_art = load_causal_dml_artifact()
    if elast_art is None:
        raise HTTPException(status_code=404, detail="Elasticity model not trained.")
    return {**elast_art, "causal_dml": dml_art}


@app.post("/api/analyst/ask")
def ask_pricing_analyst(req: AnalystQuestionRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    import re

    detail = _build_product_detail_payload(req.product_id, db)
    dml_art = load_causal_dml_artifact()
    q_lower = req.question.lower()

    what_if_override = None
    nums = [float(m) for m in re.findall(r"\b\d+(?:\.\d+)?\b", req.question.replace(",", ""))]
    if nums and ("competitor" in q_lower or "drop" in q_lower or "stock" in q_lower or "inventory" in q_lower):
        target_val = nums[-1]
        if ("stock" in q_lower or "inventory" in q_lower) and target_val >= 0:
            what_if_override = optimize_or_simulate(
                OptimizeRequest(product_id=req.product_id, inventory=int(target_val)),
                db,
            )
        elif target_val >= 100:
            what_if_override = optimize_or_simulate(
                OptimizeRequest(product_id=req.product_id, competitor_price=target_val),
                db,
            )

    return answer_pricing_question(req.question, detail, dml_art, what_if_override=what_if_override)


@app.post("/api/stream/toggle")
def toggle_stream() -> dict[str, Any]:
    stream_state.running = not stream_state.running
    return {"running": stream_state.running}


_MONITORING_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_MONITORING_TTL = 45.0


@app.post("/api/models/retrain")
def retrain_models(
    x_role: str | None = Header(default="admin"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_role(x_role, {"admin", "manager"})
    artifacts = bootstrap_pipeline(db, force_retrain=True)
    refresh_predictions_and_recommendations(
        db,
        artifacts["demand_artifact"],
        artifacts["elasticity_artifact"],
        artifacts["causal_dml_artifact"],
    )
    _MONITORING_CACHE["ts"] = 0.0
    _bump_data_version()
    return {
        "status": "retrained",
        "best_model": artifacts["demand_artifact"]["model_name"],
        "metrics": artifacts["demand_artifact"]["metrics"]["leaderboard"][0],
    }


@app.get("/api/monitoring")
@app.get("/experiments/strategies")
def get_monitoring(db: Session = Depends(get_db)) -> dict[str, Any]:
    now = time.time()
    if _MONITORING_CACHE["data"] is not None and (now - _MONITORING_CACHE["ts"]) < _MONITORING_TTL:
        return _MONITORING_CACHE["data"]
    data = build_monitoring_snapshot(db)
    _MONITORING_CACHE["ts"] = now
    _MONITORING_CACHE["data"] = data
    return data


# ---------------------------------------------------------------------------
# Inventory Intelligence, Stock Forecasting, Markdown, Alerts & Cohorts
# ---------------------------------------------------------------------------

@app.get("/inventory/summary")
@app.get("/api/inventory/summary")
def get_inventory_summary(
    lead_time_days: float = Query(default=2.0, ge=0.5, le=30.0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    items = _get_cached_inv_summary(db, lead_time_days=lead_time_days)
    return {"items": items, "lead_time_days": lead_time_days}


@app.get("/products/{product_id}/stock-forecast")
@app.get("/api/products/{product_id}/stock-forecast")
def get_product_stock_forecast(
    product_id: str,
    horizon_days: int = Query(default=10, ge=3, le=30),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    sales_df = _get_cached_sales_df(db)
    result = build_stock_forecast_curve(db, product_id, sales_df, horizon_days=horizon_days)
    if not result:
        raise HTTPException(status_code=404, detail=f"Product {product_id} not found.")
    return result


@app.get("/inventory/reorder-suggestions")
@app.get("/api/inventory/reorder-suggestions")
def get_reorder_suggestions(
    lead_time_days: float = Query(default=2.0, ge=0.5, le=30.0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    items = _get_cached_inv_summary(db, lead_time_days=lead_time_days)
    suggestions = [
        {
            "product_id": it["product_id"],
            "name": it["name"],
            "abc_xyz": it["abc_xyz"],
            "available_units": it["available_units"],
            "safety_stock": it["safety_stock"],
            "reorder_point": it["reorder_point"],
            "reorder_qty": it["reorder_qty"],
            "reorder_by_date": it["reorder_by_date"],
            "days_of_cover": it["days_of_cover"],
            "action_label": (
                f"Reorder {it['reorder_qty']} units by {it['reorder_by_date']}"
                if it["reorder_qty"] > 0
                else "Stock adequate"
            ),
        }
        for it in items
    ]
    suggestions.sort(key=lambda x: x["days_of_cover"])
    return {"suggestions": suggestions, "lead_time_days": lead_time_days}


@app.post("/inventory/markdown-plan")
@app.post("/api/inventory/markdown-plan")
def post_markdown_plan(req: MarkdownPlanRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    plan = generate_markdown_plan(
        db,
        product_id=req.product_id,
        target_clear_units=req.target_clear_units,
        deadline_days=req.deadline_days,
    )
    if not plan:
        raise HTTPException(status_code=404, detail="Product not found.")
    return plan


@app.get("/alerts")
@app.get("/api/alerts")
def get_alerts(db: Session = Depends(get_db)) -> dict[str, Any]:
    ver = _ANALYTICS_CACHE["version"]
    if _ANALYTICS_CACHE["alerts"] is not None and _ANALYTICS_CACHE["alerts_ver"] == ver:
        alerts = _ANALYTICS_CACHE["alerts"]
    else:
        sales_df = _get_cached_sales_df(db)
        from src.features.feature_engineering import engineer_features

        if _ANALYTICS_CACHE["feat_df"] is None or _ANALYTICS_CACHE["feat_ver"] != ver:
            _ANALYTICS_CACHE["feat_df"] = engineer_features(sales_df, drop_na=True)
            _ANALYTICS_CACHE["feat_ver"] = ver
        alerts = build_alerts_inbox(db, sales_df, _ANALYTICS_CACHE["feat_df"])
        _ANALYTICS_CACHE["alerts"] = alerts
        _ANALYTICS_CACHE["alerts_ver"] = ver
    return {"alerts": alerts, "count": len(alerts)}


@app.get("/analytics/cohorts-and-categories")
@app.get("/api/analytics/cohorts-and-categories")
def get_cohorts_and_categories(db: Session = Depends(get_db)) -> dict[str, Any]:
    ver = _ANALYTICS_CACHE["version"]
    if _ANALYTICS_CACHE["cohorts"] is not None and _ANALYTICS_CACHE["cohorts_ver"] == ver:
        return _ANALYTICS_CACHE["cohorts"]
    sales_df = _get_cached_sales_df(db)
    data = build_cohorts_and_categories(db, sales_df)
    _ANALYTICS_CACHE["cohorts"] = data
    _ANALYTICS_CACHE["cohorts_ver"] = ver
    return data


@app.post("/simulator/compare")
@app.post("/api/simulator/compare")
def compare_scenario_vs_baseline(req: ScenarioCompareRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    inv_items = _get_cached_inv_summary(db, lead_time_days=2.0)
    base_item = next((r for r in inv_items if r["product_id"] == req.product_id), None)
    if not base_item:
        raise HTTPException(status_code=404, detail="Product not found.")

    prod = db.query(Product).filter(Product.product_id == req.product_id).first()
    comp = (
        db.query(CompetitorPrice)
        .filter(CompetitorPrice.product_id == req.product_id)
        .order_by(CompetitorPrice.timestamp.desc(), CompetitorPrice.id.desc())
        .first()
    )
    comp_price = comp.competitor_price if comp else prod.current_price * 0.96
    scen_comp = round(comp_price * (1.0 - req.competitor_drop_pct / 100.0), 2)

    base_daily = base_item["forecast_daily_demand"]
    scen_daily = round(base_daily * req.demand_multiplier, 2)
    scen_cover = round(base_item["available_units"] / max(scen_daily, 0.1), 2)
    scen_safety = int(round(1.65 * base_item["daily_std"] * req.demand_multiplier * (req.lead_time_days ** 0.5)))
    scen_rop = int(round(scen_daily * req.lead_time_days + scen_safety))
    scen_reorder_qty = max(0, int(round(scen_daily * (req.lead_time_days + 5.0) + scen_safety - base_item["available_units"])))

    return {
        "product_id": req.product_id,
        "product_name": prod.name,
        "scenario_name": req.scenario_name,
        "baseline": {
            "daily_demand": base_daily,
            "days_of_cover": base_item["days_of_cover"],
            "safety_stock": base_item["safety_stock"],
            "reorder_point": base_item["reorder_point"],
            "reorder_qty": base_item["reorder_qty"],
            "competitor_price": round(comp_price, 2),
        },
        "scenario": {
            "daily_demand": scen_daily,
            "days_of_cover": scen_cover,
            "safety_stock": scen_safety,
            "reorder_point": scen_rop,
            "reorder_qty": scen_reorder_qty,
            "competitor_price": scen_comp,
            "lead_time_days": req.lead_time_days,
        },
    }


@app.websocket("/ws/live")
@app.websocket("/ws/updates")
async def websocket_live(ws: WebSocket) -> None:
    await ws.accept()
    stream_state.clients.add(ws)
    try:
        with SessionLocal() as db:
            await ws.send_text(
                json.dumps(
                    {
                        "type": "init",
                        "overview": _assemble_overview(db),
                        "products": _assemble_products_list(db),
                        "events": stream_state.last_events,
                        "event_feed": stream_state.event_feed[:20],
                    },
                    default=str,
                )
            )
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        stream_state.clients.discard(ws)
    except Exception:
        stream_state.clients.discard(ws)


_FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
if _FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIST), html=True), name="frontend")
