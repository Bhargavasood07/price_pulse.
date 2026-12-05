"""End-to-end PricePulse AI training, causal estimation, inference & analyst pipeline."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from src.data_ingestion.historical_generator import seed_database_if_empty
from src.data_ingestion.weather_api import get_live_weather
from src.db import (
    CompetitorPrice,
    CustomerActivityMetric,
    DemandPrediction,
    GovernanceState,
    Inventory,
    ModelPerformance,
    PriceRecommendation,
    PricingHistory,
    Product,
    Sale,
    utc_now,
)
from src.elasticity.causal_dml import fit_causal_dml_elasticity, load_causal_dml_artifact
from src.elasticity.elasticity_model import fit_elasticity_models, load_elasticity_artifact
from src.features.feature_engineering import build_single_feature_vector, engineer_features
from src.forecasting.demand_model import (
    load_demand_artifact,
    predict_horizons,
    train_and_evaluate_models,
)
from src.monitoring.performance import (
    benchmark_pricing_strategies,
    detect_demand_spikes,
    evaluate_model_drift,
)
from src.optimization.price_optimizer import optimize_price
from src.preprocessing.clean_data import clean_sales_dataframe
from src.reliability import resolve_trusted_competitor


def is_kill_switch_active(db: Session) -> bool:
    row = db.query(GovernanceState).filter(GovernanceState.key == "kill_switch_active").first()
    return bool(row and row.value.lower() == "true")


def load_sales_dataframe(db: Session, limit_per_product: int | None = None) -> pd.DataFrame:
    """Load sales records from the relational database quickly using pandas SQL."""
    df = pd.read_sql_query(
        """
        SELECT timestamp, product_id, price, cost_price, competitor_price,
               units_sold, stockout_units, revenue, profit, inventory,
               views, cart_additions, temperature, discount, holiday,
               festival_name, payday_window, cod_share, region_tier, data_source
        FROM sales
        ORDER BY timestamp ASC
        """,
        db.get_bind(),
    )
    if df.empty:
        return df
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    if limit_per_product is not None:
        df = df.groupby("product_id", group_keys=False).tail(limit_per_product)
    return df


def sync_actual_outcomes_to_history(db: Session) -> None:
    """Backfill actual realized demand & profit onto recent approved pricing history rows."""
    pending_hist = (
        db.query(PricingHistory)
        .filter(PricingHistory.action.in_(["approved", "overridden"]), PricingHistory.actual_demand.is_(None))
        .all()
    )
    for h in pending_hist:
        subsequent_sale = (
            db.query(Sale)
            .filter(Sale.product_id == h.product_id, Sale.timestamp >= h.changed_at)
            .order_by(Sale.timestamp.asc())
            .first()
        )
        if subsequent_sale:
            h.actual_demand = float(subsequent_sale.units_sold)
            h.actual_profit = float(subsequent_sale.profit)
    if pending_hist:
        db.commit()


def bootstrap_pipeline(db: Session, force_retrain: bool = False) -> dict[str, Any]:
    """Ensure DB is seeded and monotonic ML, quantile, OLS, & causal DML models are loaded."""
    seed_database_if_empty(db, days=30)

    demand_art = None if force_retrain else load_demand_artifact()
    elast_art = None if force_retrain else load_elasticity_artifact()
    dml_art = None if force_retrain else load_causal_dml_artifact()

    if demand_art is None or elast_art is None or dml_art is None:
        raw_df = load_sales_dataframe(db)
        cleaned = clean_sales_dataframe(raw_df, save_processed=True)
        feat_df = engineer_features(cleaned, drop_na=True, save_csv=True)

        metrics = train_and_evaluate_models(feat_df, save_artifacts=True)
        elast_art = fit_elasticity_models(cleaned, save_artifacts=True)
        dml_art = fit_causal_dml_elasticity(cleaned, ols_results=elast_art, save_artifacts=True)
        demand_art = load_demand_artifact()

        best = metrics["leaderboard"][0]
        drift_info = evaluate_model_drift(feat_df, demand_art)
        db.add(
            ModelPerformance(
                model_name=best["model_name"],
                mae=best["mae"],
                rmse=best["rmse"],
                mape=best["mape"],
                r2=best["r2"],
                drift_detected=drift_info["drift_detected"],
                drift_score=drift_info["drift_score"],
                notes="Offline training evaluation on 20% chronological holdout (monotonic + CQR).",
            )
        )
        db.commit()

    existing_recs = db.query(PriceRecommendation).count()
    if existing_recs == 0:
        refresh_predictions_and_recommendations(db, demand_art, elast_art, dml_art)

    return {
        "demand_artifact": demand_art,
        "elasticity_artifact": elast_art,
        "causal_dml_artifact": dml_art,
    }


def refresh_predictions_and_recommendations(
    db: Session,
    demand_artifact: dict[str, Any] | None = None,
    elasticity_artifact: dict[str, Any] | None = None,
    causal_dml_artifact: dict[str, Any] | None = None,
    target_product_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Run monotonic demand + uncertainty forecasting and price-sweep optimization."""
    sync_actual_outcomes_to_history(db)

    demand_art = demand_artifact or load_demand_artifact()
    elast_art = elasticity_artifact or load_elasticity_artifact()
    dml_art = causal_dml_artifact or load_causal_dml_artifact()
    weather = get_live_weather()
    temp = float(weather["temperature_c"])
    kill_switch = is_kill_switch_active(db)

    all_products = db.query(Product).order_by(Product.product_id).all()
    cat_prices: dict[str, list[float]] = {}
    for p in all_products:
        cat_prices.setdefault(p.category, []).append(float(p.current_price))

    products = [p for p in all_products if target_product_ids is None or p.product_id in target_product_ids]
    cutoff_24h = utc_now() - timedelta(hours=24)
    results: list[dict[str, Any]] = []

    for prod in products:
        recent_sales = (
            db.query(Sale)
            .filter(Sale.product_id == prod.product_id)
            .order_by(Sale.timestamp.desc(), Sale.id.desc())
            .limit(20)
            .all()
        )
        recent_sales = list(reversed(recent_sales))
        recent_units = [float(s.units_sold) for s in recent_sales] or [prod.base_demand]
        recent_invs = [float(s.inventory) for s in recent_sales] or [120.0]

        latest_sale = recent_sales[-1] if recent_sales else None
        inv_rec = db.query(Inventory).filter(Inventory.product_id == prod.product_id).first()
        comp_trust = resolve_trusted_competitor(db, prod)
        cust_rec = db.query(CustomerActivityMetric).filter(CustomerActivityMetric.product_id == prod.product_id).first()

        inventory = inv_rec.available_units if inv_rec else (latest_sale.inventory if latest_sale else 120)
        # Data Reliability Gate: exclude STALE or UNAVAILABLE competitor prices from active optimization
        comp_price = float(comp_trust["trusted_price"])
        base_views = latest_sale.views if latest_sale else 320
        base_carts = latest_sale.cart_additions if latest_sale else 40
        views = int(base_views + (cust_rec.views_5m if cust_rec else 0))
        carts = int(base_carts + (cust_rec.cart_adds_5m if cust_rec else 0))
        holiday_flag = latest_sale.holiday if latest_sale else 0

        prod_elast_info = (elast_art or {}).get("products", {}).get(prod.product_id)
        dml_info = (dml_art or {}).get("products", {}).get(prod.product_id)
        if prod_elast_info:
            elast = float(prod_elast_info["elasticity"])
            ci_low = float(prod_elast_info["ci_low"])
            ci_high = float(prod_elast_info["ci_high"])
        else:
            elast = float((elast_art or {}).get("global", {}).get("elasticity", prod.true_elasticity or -1.4))
            ci_low, ci_high = elast - 0.25, elast + 0.25

        causal_elast = float(dml_info["causal_elasticity"]) if dml_info else elast

        daily_changes = (
            db.query(PricingHistory)
            .filter(
                PricingHistory.product_id == prod.product_id,
                PricingHistory.changed_at >= cutoff_24h,
                PricingHistory.action.in_(["approved", "overridden"]),
            )
            .count()
        )

        cat_avg = float(sum(cat_prices[prod.category]) / max(len(cat_prices[prod.category]), 1))

        prod_dict = {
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
        }

        opt = optimize_price(
            product=prod_dict,
            recent_units=recent_units,
            recent_inventories=recent_invs,
            competitor_price=comp_price,
            inventory=inventory,
            views=views,
            cart_additions=carts,
            temperature=temp,
            discount=0.0,
            holiday=holiday_flag,
            elasticity=causal_elast,
            demand_artifact=demand_art,
            category_avg_price=cat_avg,
            daily_changes_count=daily_changes,
            kill_switch_active=kill_switch,
        )

        # Safety Gate (Stage 2): if critical competitor feed is STALE or UNAVAILABLE, hold existing price safely
        if not comp_trust["trusted"] and not kill_switch:
            opt["recommended_price"] = round(float(prod.current_price), 2)
            opt["expected_revenue"] = round(float(prod.current_price) * float(opt["predicted_demand"]), 2)
            opt["expected_profit"] = round((float(prod.current_price) - float(prod.cost_price)) * float(opt["predicted_demand"]), 2)
            opt["guardrail_status"] = f"Safety Hold: Competitor {comp_trust['data_status']}"
            opt["explanation"] = (
                f"[Data Reliability Hold] {comp_trust['reason']}. "
                f"Keeping existing price ₹{prod.current_price:,.0f} until trusted competitor feed refreshes. "
                + opt["explanation"]
            )

        if demand_art is not None:
            row_df = build_single_feature_vector(
                recent_units=recent_units,
                recent_inventories=recent_invs,
                candidate_price=prod.current_price,
                competitor_price=comp_price,
                inventory_level=inventory,
                views=views,
                cart_additions=carts,
                temperature=temp,
                discount_percentage=0.0,
                holiday=holiday_flag,
                category_avg_price=cat_avg,
                mrp=prod.mrp,
            )
            row_df["product_id"] = prod.product_id
            horizons = predict_horizons(demand_art, row_df)
            now_ts = utc_now()
            for h_min, h_vals in horizons.items():
                db.add(
                    DemandPrediction(
                        timestamp=now_ts,
                        product_id=prod.product_id,
                        horizon_minutes=h_min,
                        predicted_demand=h_vals["predicted"],
                        pred_low=h_vals["low"],
                        pred_high=h_vals["high"],
                        actual_demand=recent_units[-1] if h_min == 30 else None,
                        model_name=demand_art["model_name"],
                    )
                )

        db.query(PriceRecommendation).filter(
            PriceRecommendation.product_id == prod.product_id,
            PriceRecommendation.status == "pending_review",
        ).update({"status": "superseded"})

        rec_row = PriceRecommendation(
            product_id=prod.product_id,
            current_price=opt["current_price"],
            recommended_price=opt["recommended_price"],
            applied_price=None,
            competitor_price=opt["competitor_price"],
            predicted_demand=opt["predicted_demand"],
            pred_low=opt["pred_low"],
            pred_high=opt["pred_high"],
            available_inventory=opt["available_inventory"],
            expected_revenue=opt["expected_revenue"],
            expected_profit=opt["expected_profit"],
            elasticity=elast,
            causal_elasticity=causal_elast,
            confidence_low=round(ci_low, 3),
            confidence_high=round(ci_high, 3),
            confidence_level=opt["confidence_level"],
            guardrail_status=opt["guardrail_status"],
            model_version=opt["model_version"],
            feature_snapshot_json=json.dumps(opt["feature_snapshot"]),
            guardrail_config_json=json.dumps(opt["guardrail_config"]),
            shap_json=json.dumps(opt["shap_drivers"]),
            latency_ms=opt["latency_ms"],
            status="pending_review",
            requires_approval=True,
            explanation=opt["explanation"],
            constraint_notes=(
                f"MRP Cap: ₹{prod.mrp:,.0f} (18% GST incl.) • Corridor: "
                f"₹{opt['bounds']['min_feasible']:,.0f}–₹{opt['bounds']['max_feasible']:,.0f} • "
                f"Daily changes: {daily_changes}/{prod.max_daily_changes}"
            ),
        )
        db.add(rec_row)
        db.flush()
        opt["recommendation_id"] = rec_row.id
        opt["product_name"] = prod.name
        opt["category"] = prod.category
        opt["causal_elasticity"] = causal_elast
        results.append(opt)

    db.commit()
    return results


def build_monitoring_snapshot(db: Session) -> dict[str, Any]:
    """Compile demand spikes, model drift, causal DML recovery, and multi-run CI benchmarks."""
    raw_df = load_sales_dataframe(db)
    cleaned = clean_sales_dataframe(raw_df)
    feat_df = engineer_features(cleaned, drop_na=True)
    demand_art = load_demand_artifact()
    dml_art = load_causal_dml_artifact()

    spikes = detect_demand_spikes(cleaned)
    drift = evaluate_model_drift(feat_df, demand_art)
    dml_map = {
        pid: info["causal_elasticity"] for pid, info in (dml_art or {}).get("products", {}).items()
    }
    sim_benchmark = benchmark_pricing_strategies(cleaned, dml_map)

    last_perf = db.query(ModelPerformance).order_by(ModelPerformance.id.desc()).first()

    return {
        "demand_spikes": spikes,
        "model_drift": drift,
        "causal_dml": dml_art,
        "strategy_benchmark": sim_benchmark.get("strategies", []),
        "simulation_meta": {
            "n_runs": sim_benchmark.get("n_runs", 0),
            "avg_sweep_latency_ms": sim_benchmark.get("avg_sweep_latency_ms", 0.0),
        },
        "last_retrain_at": last_perf.evaluated_at.isoformat() if last_perf else None,
        "last_model_metrics": {
            "model_name": last_perf.model_name,
            "mae": last_perf.mae,
            "rmse": last_perf.rmse,
            "mape": last_perf.mape,
            "r2": last_perf.r2,
        }
        if last_perf
        else None,
    }


def answer_pricing_question(
    question: str,
    product_detail: dict[str, Any],
    causal_dml: dict[str, Any] | None,
    what_if_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministic Pricing Analyst explainer grounded strictly in model & optimizer outputs."""
    prod = product_detail["product"]
    opt = product_detail["optimization"]
    elast = product_detail["elasticity"]
    pid = prod["product_id"]
    dml_prod = (causal_dml or {}).get("products", {}).get(pid, {})

    q_lower = question.lower()
    drivers = opt.get("shap_drivers", [])[:4]
    drivers_text = ", ".join(
        f"{d['feature']} ({'+' if d['impact'] >= 0 else ''}{d['impact']})" for d in drivers
    ) or "price_ratio, views, lag_1"

    lines = [
        f"**SKU Brief — {prod['name']} ({pid})**",
        f"• Current Price: **₹{prod['current_price']:,.0f}** (MRP ceiling: ₹{prod['mrp']:,.0f}, GST 18% incl.) | Recommended: **₹{opt['recommended_price']:,.0f}** ({'+' if opt['recommended_price'] >= prod['current_price'] else ''}₹{opt['recommended_price'] - prod['current_price']:,.0f}).",
        f"• Confidence & Forecast: **{opt['confidence_level']} confidence** — **{opt['predicted_demand']} units** per 30m (80% CQR range: **{opt['pred_low']}–{opt['pred_high']} units**).",
        f"• Guardrails: {opt['guardrail_status']}.",
        f"• Top SHAP Drivers: {drivers_text}.",
    ]

    if dml_prod:
        lines.append(
            f"• Causal Elasticity (Cross-Fitted DML): **{dml_prod['causal_elasticity']}** "
            f"(95% CI [{dml_prod['ci_low']}, {dml_prod['ci_high']}]), vs OLS baseline {dml_prod.get('ols_baseline_elasticity')}."
        )
    else:
        lines.append(f"• Estimated Elasticity: **{elast.get('elasticity')}** ({elast.get('sensitivity')}).")

    if what_if_override is not None:
        sim_opt_p = what_if_override.get("optimal_recommended_price", what_if_override["recommended_price"])
        sim_opt_prof = what_if_override.get("optimal_expected_profit", what_if_override["expected_profit"])
        lines.append(
            f"• Live Counterfactual Re-Optimization: At competitor **₹{what_if_override['competitor_price']:,.0f}** and stock **{what_if_override['available_inventory']} u**, "
            f"the optimizer recommends **₹{sim_opt_p:,.0f}** (projected demand **{what_if_override['predicted_demand']} u**, expected profit **₹{sim_opt_prof:,.0f}**)."
        )
    elif "competitor" in q_lower or "drop" in q_lower:
        gap = prod["current_price"] - prod["competitor_price"]
        lines.append(
            f"• Competitor Analysis: MarketLeader is at **₹{prod['competitor_price']:,.0f}** "
            f"(gap: {'+' if gap >= 0 else ''}₹{gap:,.0f}). Monotonic price-sweep protects gross margin "
            f"({opt['gross_margin_pct']}%) above the floor (₹{opt['bounds']['min_feasible']:,.0f})."
        )
    elif "inventory" in q_lower or "stock" in q_lower:
        lines.append(
            f"• Inventory Posture: **{prod['available_inventory']} units** on hand (stockout risk {opt['stockout_risk_pct']}%). "
            f"{'Low stock triggers scarcity pricing to prevent stockout.' if prod['available_inventory'] <= 40 else 'Stock is sufficient to capture price-elastic volume.'}"
        )
    elif "why" in q_lower or "lower" in q_lower or "raise" in q_lower or "recommend" in q_lower:
        lines.append(f"• Optimizer Rationale: {opt['explanation']}")
    else:
        lines.append(
            f"• Guardrails & Latency: Feasible corridor ₹{opt['bounds']['min_feasible']:,.0f}–₹{opt['bounds']['max_feasible']:,.0f}, "
            f"sweep computed in **{opt['latency_ms']} ms**. Human approval is required before live price update."
        )

    return {
        "product_id": pid,
        "question": question,
        "answer": "\n".join(lines),
        "grounded_metrics": {
            "recommended_price": opt["recommended_price"],
            "predicted_demand": opt["predicted_demand"],
            "pred_low": opt["pred_low"],
            "pred_high": opt["pred_high"],
            "confidence_level": opt["confidence_level"],
            "causal_elasticity": dml_prod.get("causal_elasticity", elast.get("elasticity")),
            "latency_ms": opt["latency_ms"],
        },
    }
