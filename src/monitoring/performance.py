"""Monitoring module: Demand Spike Detection, Model Drift Detection, and Strategy Evaluation."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from src.config import FEATURE_COLUMNS, PRODUCT_CATALOG
from src.monitoring.market_simulator import run_multi_episode_simulation


def detect_demand_spikes(df: pd.DataFrame, z_threshold: float = 2.2) -> list[dict[str, Any]]:
    """Detect sudden demand surges across recent intervals using rolling z-scores."""
    if df.empty:
        return []

    alerts: list[dict[str, Any]] = []
    prod_names = {p["product_id"]: p["name"] for p in PRODUCT_CATALOG}

    for pid, grp in df.sort_values("timestamp").groupby("product_id"):
        if len(grp) < 12:
            continue
        series = grp["units_sold"].to_numpy(dtype=float)
        baseline = series[-25:-1] if len(series) > 25 else series[:-1]
        latest = float(series[-1])
        mean = float(np.mean(baseline))
        std = float(np.std(baseline)) or 1.0
        z_score = (latest - mean) / std

        if z_score >= z_threshold:
            alerts.append(
                {
                    "product_id": str(pid),
                    "product_name": prod_names.get(str(pid), str(pid)),
                    "latest_units": int(latest),
                    "baseline_avg": round(mean, 1),
                    "z_score": round(float(z_score), 2),
                    "severity": "critical" if z_score >= 3.0 else "warning",
                    "message": f"Demand spike detected: {int(latest)} units vs {mean:.1f} baseline avg (z={z_score:.2f}).",
                }
            )
    alerts.sort(key=lambda a: a["z_score"], reverse=True)
    return alerts


def evaluate_model_drift(feat_df: pd.DataFrame, demand_artifact: dict[str, Any] | None) -> dict[str, Any]:
    """Compare recent feature & residual error distributions against historical baseline."""
    if feat_df.empty or demand_artifact is None or len(feat_df) < 100:
        return {
            "drift_detected": False,
            "drift_score": 0.0,
            "baseline_mae": 0.0,
            "recent_mae": 0.0,
            "status": "Healthy",
            "details": "Insufficient recent observations to assess drift.",
        }

    ordered = feat_df.sort_values("timestamp")
    baseline = ordered.iloc[-240:-48] if len(ordered) > 240 else ordered.iloc[:-24]
    recent = ordered.iloc[-48:] if len(ordered) > 48 else ordered.iloc[-24:]

    pipe = demand_artifact["pipeline"]
    cols = ["product_id"] + [c for c in FEATURE_COLUMNS if c in ordered.columns]

    base_preds = np.clip(pipe.predict(baseline[cols]), 0.0, None)
    rec_preds = np.clip(pipe.predict(recent[cols]), 0.0, None)

    base_mae = float(np.mean(np.abs(baseline["units_sold"].to_numpy() - base_preds)))
    rec_mae = float(np.mean(np.abs(recent["units_sold"].to_numpy() - rec_preds)))
    ratio = rec_mae / max(base_mae, 0.5)

    view_shift = abs(float(recent["views"].mean() - baseline["views"].mean())) / max(
        float(baseline["views"].std()), 1.0
    )
    drift_score = round(max(ratio - 1.0, 0.0) * 0.65 + min(view_shift, 3.0) * 0.15, 3)
    drift_detected = ratio > 1.35 or drift_score > 0.45

    return {
        "drift_detected": bool(drift_detected),
        "drift_score": drift_score,
        "baseline_mae": round(base_mae, 3),
        "recent_mae": round(rec_mae, 3),
        "error_ratio": round(ratio, 3),
        "status": "Drift Alert" if drift_detected else "Healthy",
        "details": (
            f"Recent MAE ({rec_mae:.2f}) elevated vs baseline ({base_mae:.2f}); consider retraining."
            if drift_detected
            else f"Recent MAE ({rec_mae:.2f}) remains aligned with baseline ({base_mae:.2f})."
        ),
    }


def benchmark_pricing_strategies(
    df: pd.DataFrame,
    elasticity_map: dict[str, float],
) -> dict[str, Any]:
    """Run multi-episode simulation with 95% confidence intervals across 4 strategies."""
    return run_multi_episode_simulation(df, elasticity_map, n_runs=12)
