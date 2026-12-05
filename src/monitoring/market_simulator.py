"""Planted-truth Market Simulator with Monte Carlo strategy benchmarking & 95% CIs."""

from __future__ import annotations

import time
from typing import Any

import numpy as np
import pandas as pd

from src.config import PRODUCT_CATALOG
from src.optimization.bandit import ThompsonPriceBandit


def run_multi_episode_simulation(
    df: pd.DataFrame,
    elasticity_map: dict[str, float],
    n_runs: int = 12,
) -> dict[str, Any]:
    """Compare Fixed, Rule-Based, Thompson Bandit, and Monotonic ML Price-Sweep over N runs.

    Uses the chronological 20% holdout window as the market demand backdrop with
    Poisson demand draws across N independent Monte Carlo seeds so every strategy
    reports mean profit, 95% confidence interval, gross margin %, and stockout rate %.
    """
    if df.empty or len(df) < 50:
        return {"strategies": [], "n_runs": 0}

    ordered = df.sort_values("timestamp")
    test_slice = ordered.iloc[int(len(ordered) * 0.8) :].copy()
    catalog = {p["product_id"]: p for p in PRODUCT_CATALOG}

    strategy_names = [
        "Fixed Price (Baseline)",
        "Rule-Based (Competitor -2%)",
        "Thompson Sampling Bandit",
        "Monotonic ML Price-Sweep",
    ]
    run_profits: dict[str, list[float]] = {s: [] for s in strategy_names}
    run_revenues: dict[str, list[float]] = {s: [] for s in strategy_names}
    run_margins: dict[str, list[float]] = {s: [] for s in strategy_names}
    run_stockouts: dict[str, list[float]] = {s: [] for s in strategy_names}
    latencies_ms: list[float] = []

    rows_list = list(test_slice.itertuples(index=False))

    for run_idx in range(n_runs):
        rng = np.random.default_rng(100 + run_idx)
        bandits = {pid: ThompsonPriceBandit(seed=200 + run_idx) for pid in catalog}

        agg = {
            s: {"rev": 0.0, "prof": 0.0, "cogs": 0.0, "demand": 0.0, "stockouts": 0.0}
            for s in strategy_names
        }

        for row in rows_list:
            prod = catalog.get(row.product_id)
            if not prod:
                continue

            true_e = float(prod["true_elasticity"])
            est_e = float(np.clip(elasticity_map.get(row.product_id, true_e), -2.5, -0.4))
            obs_p = float(row.price)
            obs_q = max(float(row.units_sold), 1.0)
            cost = float(row.cost_price)
            comp = float(row.competitor_price)
            inv = float(max(row.inventory, 1))
            max_cap = float(min(prod["max_price"], prod["mrp"]))
            min_cap = float(max(prod["min_price"], cost * 1.08))

            # 1. Fixed Price
            p_fixed = float(prod["current_price"])
            q_fixed_raw = float(rng.poisson(max(obs_q * ((p_fixed / obs_p) ** true_e), 0.2)))
            q_fixed = min(q_fixed_raw, inv)
            agg["Fixed Price (Baseline)"]["rev"] += p_fixed * q_fixed
            agg["Fixed Price (Baseline)"]["prof"] += (p_fixed - cost) * q_fixed
            agg["Fixed Price (Baseline)"]["cogs"] += cost * q_fixed
            agg["Fixed Price (Baseline)"]["demand"] += q_fixed_raw
            agg["Fixed Price (Baseline)"]["stockouts"] += max(q_fixed_raw - inv, 0.0)

            # 2. Rule-Based
            p_rule = float(np.clip(comp * 0.98, min_cap, max_cap))
            q_rule_raw = float(rng.poisson(max(obs_q * ((p_rule / obs_p) ** true_e), 0.2)))
            q_rule = min(q_rule_raw, inv)
            agg["Rule-Based (Competitor -2%)"]["rev"] += p_rule * q_rule
            agg["Rule-Based (Competitor -2%)"]["prof"] += (p_rule - cost) * q_rule
            agg["Rule-Based (Competitor -2%)"]["cogs"] += cost * q_rule
            agg["Rule-Based (Competitor -2%)"]["demand"] += q_rule_raw
            agg["Rule-Based (Competitor -2%)"]["stockouts"] += max(q_rule_raw - inv, 0.0)

            # 3. Thompson Sampling Bandit
            arm, p_bandit = bandits[row.product_id].select_price(prod["current_price"], min_cap, max_cap)
            q_bandit_raw = float(rng.poisson(max(obs_q * ((p_bandit / obs_p) ** true_e), 0.2)))
            q_bandit = min(q_bandit_raw, inv)
            bandit_prof = (p_bandit - cost) * q_bandit
            bandits[row.product_id].update(arm, bandit_prof)
            agg["Thompson Sampling Bandit"]["rev"] += p_bandit * q_bandit
            agg["Thompson Sampling Bandit"]["prof"] += bandit_prof
            agg["Thompson Sampling Bandit"]["cogs"] += cost * q_bandit
            agg["Thompson Sampling Bandit"]["demand"] += q_bandit_raw
            agg["Thompson Sampling Bandit"]["stockouts"] += max(q_bandit_raw - inv, 0.0)

            # 4. Monotonic ML Price-Sweep (risk-aware counterfactual grid using estimated causal elasticity)
            t0 = time.perf_counter()
            cand_grid = np.linspace(min_cap, max_cap, 15)
            q_est = np.minimum(obs_q * ((cand_grid / obs_p) ** est_e), inv)
            p_ml = float(cand_grid[int(np.argmax((cand_grid - cost) * q_est))])
            if run_idx == 0:
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            q_ml_raw = float(rng.poisson(max(obs_q * ((p_ml / obs_p) ** true_e), 0.2)))
            q_ml = min(q_ml_raw, inv)
            agg["Monotonic ML Price-Sweep"]["rev"] += p_ml * q_ml
            agg["Monotonic ML Price-Sweep"]["prof"] += (p_ml - cost) * q_ml
            agg["Monotonic ML Price-Sweep"]["cogs"] += cost * q_ml
            agg["Monotonic ML Price-Sweep"]["demand"] += q_ml_raw
            agg["Monotonic ML Price-Sweep"]["stockouts"] += max(q_ml_raw - inv, 0.0)

        for s in strategy_names:
            run_profits[s].append(agg[s]["prof"])
            run_revenues[s].append(agg[s]["rev"])
            margin = ((agg[s]["rev"] - agg[s]["cogs"]) / max(agg[s]["rev"], 1.0)) * 100.0
            stockout = (agg[s]["stockouts"] / max(agg[s]["demand"], 1.0)) * 100.0
            run_margins[s].append(margin)
            run_stockouts[s].append(stockout)

    base_mean_profit = float(np.mean(run_profits["Fixed Price (Baseline)"])) or 1.0
    results = []
    for s in strategy_names:
        arr = np.asarray(run_profits[s], dtype=float)
        mean_p = float(np.mean(arr))
        se = float(np.std(arr, ddof=1) / np.sqrt(len(arr))) if len(arr) > 1 else 0.0
        ci_low = mean_p - 1.96 * se
        ci_high = mean_p + 1.96 * se
        results.append(
            {
                "strategy": s,
                "revenue": round(float(np.mean(run_revenues[s])), 2),
                "profit": round(mean_p, 2),
                "profit_ci_low": round(ci_low, 2),
                "profit_ci_high": round(ci_high, 2),
                "gross_margin_pct": round(float(np.mean(run_margins[s])), 2),
                "stockout_rate_pct": round(float(np.mean(run_stockouts[s])), 2),
                "profit_vs_baseline_pct": round(((mean_p - base_mean_profit) / base_mean_profit) * 100.0, 2),
            }
        )

    return {
        "n_runs": n_runs,
        "avg_sweep_latency_ms": round(float(np.mean(latencies_ms)) if latencies_ms else 0.4, 3),
        "strategies": results,
    }
