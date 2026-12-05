"""Inventory intelligence: Days of Cover, Stockout Risk, Safety Stock, ABC/XYZ, Markdown & Alerts."""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import norm
from sqlalchemy.orm import Session

from src.db import CompetitorPrice, Inventory, PriceRecommendation, Product, Sale, utc_now
from src.elasticity.causal_dml import load_causal_dml_artifact
from src.features.feature_engineering import build_single_feature_vector
from src.forecasting.demand_model import load_demand_artifact, predict_with_uncertainty
from src.monitoring.performance import detect_demand_spikes, evaluate_model_drift


def _compute_daily_stats(sales_df: pd.DataFrame) -> dict[str, dict[str, float]]:
    if sales_df.empty:
        return {}
    work = sales_df.copy()
    work["date"] = pd.to_datetime(work["timestamp"]).dt.date
    daily = work.groupby(["product_id", "date"], as_index=False).agg(
        daily_units=("units_sold", "sum"),
        daily_rev=("revenue", "sum"),
        daily_cogs=("cost_price", "mean"),
    )
    stats: dict[str, dict[str, float]] = {}
    for pid, grp in daily.groupby("product_id"):
        arr = grp["daily_units"].to_numpy(dtype=float)
        recent_arr = arr[-7:] if len(arr) >= 7 else arr
        mean_d = float(np.mean(recent_arr))
        std_d = float(np.std(recent_arr, ddof=1)) if len(recent_arr) > 1 else max(mean_d * 0.15, 1.0)
        total_rev = float(grp["daily_rev"].sum())
        total_units = float(arr.sum())
        cv = std_d / max(mean_d, 1.0)
        last_sale_date = grp.loc[grp["daily_units"] > 0, "date"].max()
        days_since = (grp["date"].max() - last_sale_date).days if pd.notna(last_sale_date) else 30
        stats[str(pid)] = {
            "daily_mean": max(mean_d, 0.5),
            "daily_std": max(std_d, 0.5),
            "cv": cv,
            "total_revenue": total_rev,
            "total_units": total_units,
            "days_since_sale": int(days_since),
            "days_observed": int(len(arr)),
        }
    return stats


def compute_inventory_summary(
    db: Session,
    sales_df: pd.DataFrame,
    lead_time_days: float = 2.0,
    service_level_z: float = 1.65,
) -> list[dict[str, Any]]:
    """Compute Days of Cover, 24h/3d/7d Stockout Risk, Safety Stock, Reorder & ABC/XYZ."""
    products = db.query(Product).order_by(Product.product_id).all()
    if not products:
        return []

    daily_stats = _compute_daily_stats(sales_df)
    latest_recs = {
        r.product_id: r
        for r in db.query(PriceRecommendation).order_by(PriceRecommendation.id.desc()).all()
        if r.status != "superseded"
    }

    # ABC classification by cumulative revenue share
    revs = [(p.product_id, daily_stats.get(p.product_id, {}).get("total_revenue", 1.0)) for p in products]
    revs.sort(key=lambda x: x[1], reverse=True)
    grand_rev = sum(r[1] for r in revs) or 1.0
    abc_map: dict[str, str] = {}
    cum = 0.0
    for pid, rv in revs:
        cum += rv / grand_rev
        abc_map[pid] = "A" if cum <= 0.80 else ("B" if cum <= 0.95 else "C")

    # Per-product forecast accuracy from saved model_metrics.json if available
    demand_art = load_demand_artifact()
    per_prod_acc = (demand_art or {}).get("metrics", {}).get("per_product_accuracy", {})

    now_dt = utc_now()
    rows: list[dict[str, Any]] = []
    for p in products:
        inv = db.query(Inventory).filter(Inventory.product_id == p.product_id).first()
        stock = int(inv.available_units) if inv else 100
        sku_lead_days = max(float(inv.restock_eta_hours / 24.0) if inv else lead_time_days, 0.5)
        st = daily_stats.get(
            p.product_id,
            {"daily_mean": p.base_demand * 24.0, "daily_std": p.base_demand * 4.0, "cv": 0.2, "total_revenue": 0.0, "total_units": 0.0, "days_since_sale": 0, "days_observed": 30},
        )
        rec = latest_recs.get(p.product_id)

        # Forecast daily demand blends ML 30-min rate (x48) with recent daily run rate
        ml_daily = float(rec.predicted_demand) * 48.0 if rec else st["daily_mean"]
        forecast_daily = round(0.55 * ml_daily + 0.45 * st["daily_mean"], 2)
        if rec and rec.pred_low is not None and rec.pred_high is not None:
            interval_sigma = max((rec.pred_high - rec.pred_low) / 2.563, 0.5) * math.sqrt(48.0)
            daily_sigma = max(0.5 * interval_sigma + 0.5 * st["daily_std"], 1.0)
        else:
            daily_sigma = st["daily_std"]

        days_of_cover = round(stock / max(forecast_daily, 0.1), 2)

        def stockout_prob(horizon_days: float) -> float:
            mean_h = forecast_daily * horizon_days
            std_h = max(daily_sigma * math.sqrt(horizon_days), 1.0)
            return round(float(norm.sf(stock, loc=mean_h, scale=std_h) * 100.0), 1)

        risk_24h = stockout_prob(1.0)
        risk_3d = stockout_prob(3.0)
        risk_7d = stockout_prob(7.0)

        safety_stock = math.ceil(service_level_z * daily_sigma * math.sqrt(sku_lead_days))
        reorder_point = math.ceil(forecast_daily * sku_lead_days + safety_stock)
        target_cover_days = sku_lead_days + 5.0
        reorder_qty = max(0, math.ceil(forecast_daily * target_cover_days + safety_stock - stock))
        days_until_rop = max(0.0, (stock - reorder_point) / max(forecast_daily, 0.1))
        reorder_by_date = (now_dt + timedelta(days=days_until_rop)).strftime("%Y-%m-%d")

        cv = st["cv"]
        xyz_class = "X" if cv <= 0.35 else ("Y" if cv <= 0.70 else "Z")

        sell_through = round((st["total_units"] / max(st["total_units"] + stock, 1.0)) * 100.0, 1)
        velocity = "Fast Mover" if days_of_cover < 3.0 or sell_through >= 70.0 else ("Slow Mover" if days_of_cover > 14.0 else "Steady")
        overstock_flag = bool(days_of_cover > 14.0 or (velocity == "Slow Mover" and risk_7d < 5.0))

        acc = per_prod_acc.get(p.product_id, {})

        rows.append(
            {
                "product_id": p.product_id,
                "name": p.name,
                "category": p.category,
                "available_units": stock,
                "forecast_daily_demand": forecast_daily,
                "daily_std": round(daily_sigma, 2),
                "days_of_cover": days_of_cover,
                "hours_of_cover": round(days_of_cover * 24.0, 1),
                "stockout_risk_24h": risk_24h,
                "stockout_risk_3d": risk_3d,
                "stockout_risk_7d": risk_7d,
                "overstock_flag": overstock_flag,
                "safety_stock": int(safety_stock),
                "reorder_point": int(reorder_point),
                "reorder_qty": int(reorder_qty),
                "reorder_by_date": reorder_by_date,
                "lead_time_days": round(sku_lead_days, 2),
                "abc_class": abc_map.get(p.product_id, "B"),
                "xyz_class": xyz_class,
                "abc_xyz": f"{abc_map.get(p.product_id, 'B')}{xyz_class}",
                "velocity": velocity,
                "sell_through_pct": sell_through,
                "days_since_sale": st["days_since_sale"],
                "revenue_share_pct": round((st["total_revenue"] / grand_rev) * 100.0, 1),
                "forecast_mae": acc.get("mae"),
                "forecast_bias": acc.get("bias"),
            }
        )
    return rows


def build_stock_forecast_curve(
    db: Session,
    product_id: str,
    sales_df: pd.DataFrame,
    horizon_days: int = 10,
) -> dict[str, Any]:
    """Project remaining inventory over horizon_days with p10/p50/p90 uncertainty bands."""
    summary_rows = compute_inventory_summary(db, sales_df)
    item = next((r for r in summary_rows if r["product_id"] == product_id), None)
    if item is None:
        return {}

    stock0 = item["available_units"]
    daily_mean = item["forecast_daily_demand"]
    daily_std = item["daily_std"]
    now_dt = utc_now()

    curve = []
    stockout_p50_date = None
    stockout_p90_date = None
    stockout_p10_date = None

    for day in range(0, horizon_days + 1):
        dt_str = (now_dt + timedelta(days=day)).strftime("%b %d")
        cum_mean = daily_mean * day
        cum_pad = 1.2816 * daily_std * math.sqrt(day)  # 80% interval (p10/p90)
        rem_p50 = max(0.0, round(stock0 - cum_mean, 1))
        # High demand -> low remaining stock (p10 stock); low demand -> high remaining stock (p90 stock)
        rem_low = max(0.0, round(stock0 - (cum_mean + cum_pad), 1))
        rem_high = max(0.0, round(stock0 - max(0.0, cum_mean - cum_pad), 1))

        if stockout_p90_date is None and rem_low <= 0 and day > 0:
            stockout_p90_date = dt_str
        if stockout_p50_date is None and rem_p50 <= 0 and day > 0:
            stockout_p50_date = dt_str
        if stockout_p10_date is None and rem_high <= 0 and day > 0:
            stockout_p10_date = dt_str

        curve.append(
            {
                "day": f"Day {day}",
                "date": dt_str,
                "stock_p50": rem_p50,
                "stock_low": rem_low,
                "stock_high": rem_high,
                "reorder_point": item["reorder_point"],
                "safety_stock": item["safety_stock"],
            }
        )

    return {
        "product_id": product_id,
        "summary": item,
        "stockout_window": {
            "earliest": stockout_p90_date or f">{horizon_days}d",
            "expected": stockout_p50_date or f">{horizon_days}d",
            "latest": stockout_p10_date or f">{horizon_days}d",
        },
        "curve": curve,
    }


def generate_markdown_plan(
    db: Session,
    product_id: str,
    target_clear_units: int | None = None,
    deadline_days: int = 7,
) -> dict[str, Any]:
    """Use monotonic demand sweep to propose a staged clearance markdown schedule."""
    prod = db.query(Product).filter(Product.product_id == product_id).first()
    if not prod:
        return {}
    inv = db.query(Inventory).filter(Inventory.product_id == product_id).first()
    avail = int(inv.available_units) if inv else 100
    clear_target = int(target_clear_units if target_clear_units is not None else max(avail - 20, 20))

    comp = (
        db.query(CompetitorPrice)
        .filter(CompetitorPrice.product_id == product_id)
        .order_by(CompetitorPrice.timestamp.desc(), CompetitorPrice.id.desc())
        .first()
    )
    comp_price = comp.competitor_price if comp else prod.current_price * 0.96

    recent_sales = (
        db.query(Sale)
        .filter(Sale.product_id == product_id)
        .order_by(Sale.timestamp.desc(), Sale.id.desc())
        .limit(15)
        .all()
    )
    recent_units = [float(s.units_sold) for s in reversed(recent_sales)] or [prod.base_demand]
    recent_invs = [float(s.inventory) for s in reversed(recent_sales)] or [float(avail)]
    latest_sale = recent_sales[0] if recent_sales else None

    demand_art = load_demand_artifact()
    margin_floor = prod.cost_price * (1.0 + getattr(prod, "margin_floor_pct", 0.08))
    discounts = [0, 5, 10, 15, 20, 25, 30]

    options = []
    for disc in discounts:
        cand_price = round(prod.current_price * (1.0 - disc / 100.0), 2)
        if cand_price < margin_floor:
            continue
        if demand_art is not None:
            row = build_single_feature_vector(
                recent_units=recent_units,
                recent_inventories=recent_invs,
                candidate_price=cand_price,
                competitor_price=comp_price,
                inventory_level=avail,
                views=latest_sale.views if latest_sale else 350,
                cart_additions=latest_sale.cart_additions if latest_sale else 45,
                temperature=26.0,
                discount_percentage=float(disc),
                holiday=0,
                mrp=prod.mrp,
            )
            row["product_id"] = product_id
            pt, _, _ = predict_with_uncertainty(demand_art, row)
            interval_units = float(pt[0])
        else:
            interval_units = prod.base_demand * ((cand_price / prod.current_price) ** (prod.true_elasticity or -1.4))

        # Effective daily clearance velocity
        daily_units = interval_units * 48.0 * 0.35  # conservative daily realization factor
        est_cleared = min(avail, round(daily_units * deadline_days, 1))
        margin_pct = round(((cand_price - prod.cost_price) / max(cand_price, 1.0)) * 100.0, 1)
        total_margin = round((cand_price - prod.cost_price) * est_cleared, 2)
        options.append(
            {
                "discount_pct": disc,
                "markdown_price": cand_price,
                "est_daily_units": round(daily_units, 1),
                "est_cleared_in_deadline": est_cleared,
                "clears_target": est_cleared >= clear_target,
                "gross_margin_pct": margin_pct,
                "preserved_profit": total_margin,
            }
        )

    feasible = [o for o in options if o["clears_target"]]
    best_opt = max(feasible, key=lambda o: o["preserved_profit"]) if feasible else (options[-1] if options else None)

    schedule = []
    if options:
        stage1 = options[min(1, len(options) - 1)]
        stage2 = best_opt or options[-1]
        stage3 = options[-1]
        schedule = [
            {"phase": "Days 1–2 (Soft Markdown)", "discount_pct": stage1["discount_pct"], "price": stage1["markdown_price"], "margin_pct": stage1["gross_margin_pct"]},
            {"phase": f"Days 3–{max(deadline_days - 1, 4)} (Target Clearance)", "discount_pct": stage2["discount_pct"], "price": stage2["markdown_price"], "margin_pct": stage2["gross_margin_pct"]},
            {"phase": f"Day {deadline_days} (Final Margin-Floored Push)", "discount_pct": stage3["discount_pct"], "price": stage3["markdown_price"], "margin_pct": stage3["gross_margin_pct"]},
        ]

    return {
        "product_id": product_id,
        "product_name": prod.name,
        "current_price": prod.current_price,
        "margin_floor_price": round(margin_floor, 2),
        "available_units": avail,
        "target_clear_units": clear_target,
        "deadline_days": deadline_days,
        "recommended_markdown": best_opt,
        "schedule": schedule,
        "options": options,
    }


def build_alerts_inbox(db: Session, sales_df: pd.DataFrame, feat_df: pd.DataFrame) -> list[dict[str, Any]]:
    """Aggregate prioritized alerts across stockout, overstock, demand spikes, competitors & drift."""
    alerts: list[dict[str, Any]] = []
    inv_rows = compute_inventory_summary(db, sales_df)
    demand_art = load_demand_artifact()

    for r in inv_rows:
        if r["stockout_risk_24h"] >= 60.0 or r["available_units"] <= r["reorder_point"]:
            sev = "critical" if r["stockout_risk_24h"] >= 80.0 else "warning"
            alerts.append(
                {
                    "id": f"stockout-{r['product_id']}",
                    "type": "Stockout Risk",
                    "severity": sev,
                    "product_id": r["product_id"],
                    "product_name": r["name"],
                    "title": f"{r['name']}: {r['stockout_risk_24h']}% 24h stockout risk ({r['days_of_cover']}d cover)",
                    "suggested_action": f"Reorder {r['reorder_qty']} units by {r['reorder_by_date']} & raise price slightly to protect stock.",
                    "metric": f"{r['available_units']} u left",
                }
            )
        elif r["overstock_flag"]:
            alerts.append(
                {
                    "id": f"overstock-{r['product_id']}",
                    "type": "Overstock / Aging",
                    "severity": "info",
                    "product_id": r["product_id"],
                    "product_name": r["name"],
                    "title": f"{r['name']}: {r['days_of_cover']} days of cover ({r['velocity']})",
                    "suggested_action": "Run Markdown Planner to schedule a margin-preserving clearance discount.",
                    "metric": f"{r['days_of_cover']}d cover",
                }
            )

    for sp in detect_demand_spikes(sales_df):
        alerts.append(
            {
                "id": f"spike-{sp['product_id']}",
                "type": "Demand Spike",
                "severity": sp["severity"],
                "product_id": sp["product_id"],
                "product_name": sp["product_name"],
                "title": sp["message"],
                "suggested_action": "Inspect forecast p10–p90 band and verify stock cover before discounting.",
                "metric": f"z={sp['z_score']}",
            }
        )

    # Competitor undercut alerts (> 6% below our current price)
    for p in db.query(Product).all():
        comp = (
            db.query(CompetitorPrice)
            .filter(CompetitorPrice.product_id == p.product_id)
            .order_by(CompetitorPrice.timestamp.desc(), CompetitorPrice.id.desc())
            .first()
        )
        if comp and comp.competitor_price < p.current_price * 0.94:
            gap_pct = round(((p.current_price - comp.competitor_price) / p.current_price) * 100.0, 1)
            alerts.append(
                {
                    "id": f"comp-{p.product_id}",
                    "type": "Competitor Drop",
                    "severity": "warning",
                    "product_id": p.product_id,
                    "product_name": p.name,
                    "title": f"{p.name}: Competitor at ₹{comp.competitor_price:,.0f} (-{gap_pct}% vs yours)",
                    "suggested_action": "Review counterfactual price sweep in Approvals to balance margin vs share.",
                    "metric": f"-{gap_pct}% gap",
                }
            )

    drift = evaluate_model_drift(feat_df, demand_art)
    if drift.get("drift_detected"):
        alerts.append(
            {
                "id": "model-drift",
                "type": "Model Drift",
                "severity": "critical",
                "product_id": "P101",
                "product_name": "Global Demand Model",
                "title": drift["details"],
                "suggested_action": "Trigger Retrain ML from header to recalibrate on recent intervals.",
                "metric": f"MAE {drift['recent_mae']}",
            }
        )

    rank = {"critical": 0, "warning": 1, "info": 2}
    alerts.sort(key=lambda a: rank.get(a["severity"], 3))
    return alerts


def build_cohorts_and_categories(db: Session, sales_df: pd.DataFrame) -> dict[str, Any]:
    """Compare categories (margin, turnover, elasticity) and demand cohorts (hour, weekday, festival, region)."""
    if sales_df.empty:
        return {"categories": [], "hourly": [], "weekday": [], "festival": [], "region": []}

    products = {p.product_id: p for p in db.query(Product).all()}
    dml_art = (load_causal_dml_artifact() or {}).get("products", {})
    inv_rows = {r["product_id"]: r for r in compute_inventory_summary(db, sales_df)}

    work = sales_df.copy()
    work["timestamp"] = pd.to_datetime(work["timestamp"])
    work["category"] = work["product_id"].map(lambda pid: products[pid].category if pid in products else "Other")
    work["hour"] = work["timestamp"].dt.hour
    work["day_name"] = work["timestamp"].dt.day_name().str[:3]
    work["dow"] = work["timestamp"].dt.dayofweek

    categories = []
    for cat, grp in work.groupby("category"):
        rev = float(grp["revenue"].sum())
        prof = float(grp["profit"].sum())
        units = int(grp["units_sold"].sum())
        pids = grp["product_id"].unique().tolist()
        elasts = [dml_art[pid]["causal_elasticity"] for pid in pids if pid in dml_art]
        avg_cover = float(np.mean([inv_rows[pid]["days_of_cover"] for pid in pids if pid in inv_rows])) if pids else 0.0
        avg_turn = float(np.mean([inv_rows[pid]["sell_through_pct"] for pid in pids if pid in inv_rows])) if pids else 0.0
        categories.append(
            {
                "category": str(cat),
                "sku_count": len(pids),
                "revenue": round(rev, 2),
                "profit": round(prof, 2),
                "gross_margin_pct": round((prof / max(rev, 1.0)) * 100.0, 1),
                "units_sold": units,
                "avg_sell_through_pct": round(avg_turn, 1),
                "avg_days_of_cover": round(avg_cover, 2),
                "avg_causal_elasticity": round(float(np.mean(elasts)), 3) if elasts else -1.4,
            }
        )

    hourly = [
        {"hour": f"{int(h):02d}:00", "avg_units": round(float(val), 2)}
        for h, val in work.groupby("hour")["units_sold"].mean().items()
    ]
    weekday_df = work.groupby(["dow", "day_name"], as_index=False)["units_sold"].mean().sort_values("dow")
    weekday = [{"day": r["day_name"], "avg_units": round(float(r["units_sold"]), 2)} for _, r in weekday_df.iterrows()]

    fest_normal = work.groupby("holiday")["units_sold"].mean().to_dict()
    festival = [
        {"cohort": "Regular Days", "avg_units": round(float(fest_normal.get(0, 0.0)), 2)},
        {"cohort": "Indian Festival / Sale", "avg_units": round(float(fest_normal.get(1, 0.0)), 2)},
    ]

    region = []
    if "region_tier" in work.columns:
        for reg, grp in work.groupby("region_tier"):
            region.append(
                {
                    "region": str(reg),
                    "avg_units": round(float(grp["units_sold"].mean()), 2),
                    "avg_cod_share_pct": round(float(grp["cod_share"].mean() * 100.0), 1) if "cod_share" in grp else 42.0,
                }
            )

    return {
        "categories": categories,
        "hourly": hourly,
        "weekday": weekday,
        "festival": festival,
        "region": region,
    }
