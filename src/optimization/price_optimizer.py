"""Single-model counterfactual price-sweep optimizer with risk-aware, MRP, GST & cooldown guardrails."""

from __future__ import annotations

import time
from typing import Any

import numpy as np
import pandas as pd

from src.features.feature_engineering import build_single_feature_vector
from src.forecasting.demand_model import (
    explain_single_prediction,
    predict_with_uncertainty,
)


def _snap_psychological_inr(price: float, lower: float, upper: float) -> float:
    """Snap to clean ₹...9 / ₹...99 psychological retail price within feasible bounds."""
    if price < 400:
        return round(float(np.clip(price, lower, upper)), 2)
    cand_9 = float(round(price / 10.0) * 10 - 1)
    if lower <= cand_9 <= upper and abs(cand_9 - price) <= 12.0:
        return cand_9
    return round(float(np.clip(price, lower, upper)), 2)


def _compute_confidence_level(pred_point: float, pred_low: float, pred_high: float) -> str:
    rel_width = (pred_high - pred_low) / max(pred_point, 1.0)
    if rel_width <= 0.35:
        return "High"
    if rel_width <= 0.65:
        return "Medium"
    return "Low"


def optimize_price(
    product: dict[str, Any],
    recent_units: list[float],
    recent_inventories: list[float],
    competitor_price: float,
    inventory: int,
    views: int,
    cart_additions: int,
    temperature: float,
    discount: float,
    holiday: int,
    elasticity: float,
    demand_artifact: dict[str, Any] | None = None,
    price_override: float | None = None,
    category_avg_price: float | None = None,
    daily_changes_count: int = 0,
    risk_aversion: float = 0.25,
    kill_switch_active: bool = False,
    include_shap: bool = True,
    grid_size: int = 32,
) -> dict[str, Any]:
    """Run a counterfactual price sweep using the unified monotonic ML demand model."""
    t0 = time.perf_counter()

    current_price = float(product["current_price"])
    cost_price = float(product["cost_price"])
    min_price = float(product["min_price"])
    max_price = float(product["max_price"])
    mrp = float(product.get("mrp", max_price * 1.15))
    gst_rate = float(product.get("gst_rate", 0.18))
    margin_floor_pct = float(product.get("margin_floor_pct", 0.08))
    max_change_pct = float(product.get("max_change_pct", 0.15))
    max_daily_changes = int(product.get("max_daily_changes", 2))

    margin_floor = round(cost_price * (1.0 + margin_floor_pct), 2)
    step_low = round(current_price * (1.0 - max_change_pct), 2)
    step_high = round(current_price * (1.0 + max_change_pct), 2)

    if product.get("is_essential"):
        step_high = min(step_high, round(current_price * 1.05, 2))

    lower_bound = max(min_price, margin_floor, step_low)
    upper_bound = min(max_price, mrp, step_high, round(competitor_price * 1.25, 2))
    if upper_bound <= lower_bound:
        upper_bound = min(mrp, max(lower_bound + 10.0, min(max_price, step_high)))

    base_row = build_single_feature_vector(
        recent_units=recent_units,
        recent_inventories=recent_inventories,
        candidate_price=current_price,
        competitor_price=competitor_price,
        inventory_level=inventory,
        views=views,
        cart_additions=cart_additions,
        temperature=temperature,
        discount_percentage=discount,
        holiday=holiday,
        category_avg_price=category_avg_price,
        mrp=mrp,
    )
    base_row["product_id"] = product["product_id"]

    grid_prices = np.linspace(lower_bound, upper_bound, grid_size)
    if price_override is not None and not np.any(np.isclose(grid_prices, price_override)):
        grid_prices = np.sort(np.append(grid_prices, float(np.clip(price_override, min_price, mrp))))

    sweep_df = pd.concat([base_row] * len(grid_prices), ignore_index=True)
    sweep_df["current_price"] = grid_prices
    sweep_df["price_difference"] = grid_prices - competitor_price
    sweep_df["price_ratio"] = grid_prices / max(competitor_price, 1.0)
    cat_avg = float(category_avg_price) if category_avg_price is not None else current_price
    sweep_df["category_price_rel"] = grid_prices / max(cat_avg, 1.0)
    sweep_df["mrp_headroom"] = np.maximum(mrp - grid_prices, 0.0)

    if demand_artifact is not None:
        point_arr, low_arr, high_arr = predict_with_uncertainty(demand_artifact, sweep_df)
    else:
        base_q = float(max(np.mean(recent_units[-4:]) if recent_units else product["base_demand"], 1.0))
        eff_e = float(np.clip(elasticity, -2.6, -0.35))
        point_arr = np.maximum(base_q * ((grid_prices / max(current_price, 1.0)) ** eff_e), 0.1)
        low_arr = np.maximum(point_arr * 0.82, 0.0)
        high_arr = point_arr * 1.18

    uncertainty_width = np.maximum(high_arr - low_arr, 0.0)
    risk_demand = (1.0 - risk_aversion) * point_arr + risk_aversion * low_arr
    sellable_point = np.minimum(point_arr, float(inventory))
    sellable_risk = np.minimum(risk_demand, float(inventory))

    # Stock-aware pricing: raise slightly when cover is scarce; gently incentivize clearance when overstocked
    avg_daily_est = max(float(np.mean(recent_units)) * 48.0, 1.0)
    days_of_cover = float(inventory) / avg_daily_est
    scarcity_bonus = np.zeros_like(grid_prices)
    if days_of_cover < 0.5 or inventory <= 40:
        scarcity_bonus = (grid_prices - current_price) * 0.8
    elif days_of_cover > 14.0:
        scarcity_bonus = sellable_risk * 18.0

    revenues = grid_prices * sellable_point
    profits = (grid_prices - cost_price) * sellable_point
    risk_adjusted_profits = (grid_prices - cost_price) * sellable_risk + scarcity_bonus
    stockout_risks = np.where(
        high_arr > 0,
        np.clip(((high_arr - float(inventory)) / np.maximum(high_arr, 1.0)) * 100.0, 0.0, 100.0),
        0.0,
    )

    curve = [
        {
            "price": round(float(p), 2),
            "predicted_demand": round(float(q), 2),
            "pred_low": round(float(ql), 2),
            "pred_high": round(float(qh), 2),
            "predicted_sales": round(float(sp), 2),
            "expected_revenue": round(float(rev), 2),
            "expected_profit": round(float(prof), 2),
            "margin_pct": round(((float(p) - cost_price) / max(float(p), 1.0)) * 100.0, 1),
            "stockout_risk_pct": round(float(sr), 1),
        }
        for p, q, ql, qh, sp, rev, prof, sr in zip(
            grid_prices, point_arr, low_arr, high_arr, sellable_point, revenues, profits, stockout_risks
        )
    ]

    cooldown_locked = daily_changes_count >= max_daily_changes

    if kill_switch_active or cooldown_locked:
        best_idx = int(np.argmin(np.abs(grid_prices - current_price)))
        best_price = round(current_price, 2)
    elif price_override is not None:
        best_idx = int(np.argmin(np.abs(grid_prices - price_override)))
        best_price = round(float(np.clip(price_override, min_price, mrp)), 2)
    else:
        best_idx = int(np.argmax(risk_adjusted_profits))
        raw_best = float(grid_prices[best_idx])
        snapped = _snap_psychological_inr(raw_best, lower_bound, upper_bound)
        snap_idx = int(np.argmin(np.abs(grid_prices - snapped)))
        if risk_adjusted_profits[snap_idx] >= risk_adjusted_profits[best_idx] * 0.992:
            best_price = snapped
            best_idx = snap_idx
        else:
            best_price = round(raw_best, 2)

    cur_idx = int(np.argmin(np.abs(grid_prices - current_price)))
    rec_demand = float(point_arr[best_idx])
    rec_low = float(low_arr[best_idx])
    rec_high = float(high_arr[best_idx])
    rec_rev = float(best_price * min(rec_demand, float(inventory)))
    rec_profit = float((best_price - cost_price) * min(rec_demand, float(inventory)))
    cur_demand = float(point_arr[cur_idx])
    cur_profit = float((current_price - cost_price) * min(cur_demand, float(inventory)))

    ex_gst_price = round(best_price / (1.0 + gst_rate), 2)
    gross_margin_pct = round(((best_price - cost_price) / max(best_price, 1.0)) * 100.0, 1)
    confidence_level = _compute_confidence_level(rec_demand, rec_low, rec_high)

    mrp_ok = best_price <= mrp + 1e-6
    margin_ok = best_price >= margin_floor - 1e-6
    step_ok = abs(best_price - current_price) / max(current_price, 1.0) <= max_change_pct + 1e-4
    guardrail_checks = {
        "mrp_passed": bool(mrp_ok),
        "margin_floor_passed": bool(margin_ok),
        "step_cap_passed": bool(step_ok),
        "cooldown_ok": not cooldown_locked,
    }
    if kill_switch_active:
        guardrail_status = "Frozen: Kill Switch active"
    elif cooldown_locked:
        guardrail_status = f"Locked: Cooldown ({daily_changes_count}/{max_daily_changes} today)"
    elif mrp_ok and margin_ok and step_ok:
        guardrail_status = f"Passed: MRP, ±{int(max_change_pct * 100)}%, {int(margin_floor_pct * 100)}% margin"
    else:
        guardrail_status = "Review: Guardrail boundary hit"

    reasons: list[str] = []
    if kill_switch_active:
        reasons.append("GLOBAL KILL SWITCH ACTIVE: pricing frozen at current price.")
    elif cooldown_locked:
        reasons.append(f"Daily flip-flop cooldown active ({daily_changes_count}/{max_daily_changes} changes today).")
    else:
        if competitor_price < current_price * 0.97:
            reasons.append(f"Competitor (₹{competitor_price:,.0f}) undercuts current price.")
        elif competitor_price > current_price * 1.04:
            reasons.append(f"Competitor (₹{competitor_price:,.0f}) allows margin expansion.")
        if inventory <= 40:
            reasons.append(f"Low stock ({inventory} u) triggers scarcity protection.")
        else:
            reasons.append(f"Healthy stock ({inventory} u) supports volume capture.")
        profit_delta = rec_profit - cur_profit
        reasons.append(
            f"Single-model sweep projects {rec_demand:.1f} u (90% CI: {rec_low:.1f}–{rec_high:.1f}) and "
            f"{'+' if profit_delta >= 0 else ''}₹{profit_delta:,.0f} profit delta at ₹{best_price:,.0f}."
        )

    shap_drivers = explain_single_prediction(demand_artifact, base_row) if (demand_artifact and include_shap) else []
    feature_snapshot = {k: round(float(v), 4) if isinstance(v, (int, float, np.floating, np.integer)) else str(v) for k, v in base_row.iloc[0].to_dict().items()}
    guardrail_config = {
        "mrp": mrp,
        "min_price": min_price,
        "max_price": max_price,
        "margin_floor_pct": margin_floor_pct,
        "max_change_pct": max_change_pct,
        "max_daily_changes": max_daily_changes,
    }
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    return {
        "product_id": product["product_id"],
        "current_price": round(current_price, 2),
        "recommended_price": round(best_price, 2),
        "ex_gst_price": ex_gst_price,
        "gst_rate": gst_rate,
        "mrp": mrp,
        "gross_margin_pct": gross_margin_pct,
        "competitor_price": round(competitor_price, 2),
        "predicted_demand": round(rec_demand, 2),
        "pred_low": round(rec_low, 2),
        "pred_high": round(rec_high, 2),
        "stockout_risk_pct": round(float(stockout_risks[best_idx]), 1),
        "uncertainty_width": round(float(uncertainty_width[best_idx]), 2),
        "confidence_level": confidence_level,
        "guardrail_status": guardrail_status,
        "guardrail_checks": guardrail_checks,
        "guardrail_config": guardrail_config,
        "feature_snapshot": feature_snapshot,
        "model_version": (demand_artifact or {}).get("model_name", "v2-monotonic"),
        "current_predicted_demand": round(cur_demand, 2),
        "available_inventory": int(inventory),
        "expected_revenue": round(rec_rev, 2),
        "expected_profit": round(rec_profit, 2),
        "current_expected_profit": round(cur_profit, 2),
        "profit_lift_pct": round(((rec_profit - cur_profit) / max(abs(cur_profit), 1.0)) * 100.0, 2),
        "elasticity": round(float(elasticity), 3),
        "bounds": {"min_feasible": round(lower_bound, 2), "max_feasible": round(upper_bound, 2)},
        "price_change_pct": round((abs(best_price - current_price) / max(current_price, 1.0)) * 100.0, 2),
        "cooldown_locked": cooldown_locked,
        "kill_switch_active": kill_switch_active,
        "requires_approval": True,
        "latency_ms": latency_ms,
        "explanation": " ".join(reasons),
        "shap_drivers": shap_drivers,
        "price_curve": curve,
    }
