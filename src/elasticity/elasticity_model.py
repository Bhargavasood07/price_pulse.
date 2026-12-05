"""Econometric log-log price elasticity estimation per product and globally."""

from __future__ import annotations

import json
from typing import Any

import joblib
import numpy as np
import pandas as pd
import statsmodels.api as sm

from src.config import MODELS_DIR


_ELAST_CACHE: dict[str, Any] = {"artifact": None}


def _classify_sensitivity(elasticity: float) -> str:
    abs_e = abs(elasticity)
    if abs_e >= 1.5:
        return "Highly Elastic"
    if abs_e >= 1.0:
        return "Elastic"
    if abs_e >= 0.6:
        return "Moderately Inelastic"
    return "Inelastic"


def fit_elasticity_models(df: pd.DataFrame, save_artifacts: bool = True) -> dict[str, Any]:
    """Estimate price elasticity using multivariate log-log OLS controlling for confounders.

    Model:
        ln(Q + 1) = b0 + b1*ln(P) + b2*ln(P_comp) + b3*holiday + b4*temperature + b5*is_weekend + eps

    Filtering positive prices and including competitor prices, holidays, and weather
    mitigates omitted-variable endogeneity bias in historical observational pricing data.
    """
    if df.empty:
        raise ValueError("Cannot fit elasticity model on empty dataset.")

    work = df[(df["price"] > 0) & (df["competitor_price"] > 0) & (df["units_sold"] > 0)].copy()
    work["timestamp"] = pd.to_datetime(work["timestamp"])
    work["log_price"] = np.log(work["price"])
    work["log_demand"] = np.log(work["units_sold"])
    work["log_comp_price"] = np.log(work["competitor_price"])
    work["is_weekend"] = (work["timestamp"].dt.dayofweek >= 5).astype(int)
    work["hour_sin"] = np.sin(2.0 * np.pi * work["timestamp"].dt.hour / 24.0)
    work["hour_cos"] = np.cos(2.0 * np.pi * work["timestamp"].dt.hour / 24.0)

    exog_cols = [
        "log_price",
        "log_comp_price",
        "holiday",
        "temperature",
        "is_weekend",
        "hour_sin",
        "hour_cos",
    ]

    per_product: dict[str, dict[str, Any]] = {}
    for pid, grp in work.groupby("product_id"):
        if len(grp) < 30 or grp["log_price"].nunique() < 3:
            continue
        X = sm.add_constant(grp[exog_cols], has_constant="add")
        y = grp["log_demand"]
        ols = sm.OLS(y, X).fit(cov_type="HC3")
        beta = float(ols.params["log_price"])
        se = float(ols.bse["log_price"])
        ci_low, ci_high = [float(v) for v in ols.conf_int().loc["log_price"]]
        p_val = float(ols.pvalues["log_price"])
        comp_beta = float(ols.params["log_comp_price"])
        per_product[str(pid)] = {
            "product_id": str(pid),
            "elasticity": round(beta, 4),
            "std_err": round(se, 4),
            "ci_low": round(ci_low, 4),
            "ci_high": round(ci_high, 4),
            "p_value": round(p_val, 6),
            "cross_price_elasticity": round(comp_beta, 4),
            "r_squared": round(float(ols.rsquared), 4),
            "sample_size": int(len(grp)),
            "sensitivity": _classify_sensitivity(beta),
        }

    # Global fallback model
    X_all = sm.add_constant(work[exog_cols], has_constant="add")
    ols_all = sm.OLS(work["log_demand"], X_all).fit(cov_type="HC3")
    global_ci = [float(v) for v in ols_all.conf_int().loc["log_price"]]
    global_summary = {
        "elasticity": round(float(ols_all.params["log_price"]), 4),
        "std_err": round(float(ols_all.bse["log_price"]), 4),
        "ci_low": round(global_ci[0], 4),
        "ci_high": round(global_ci[1], 4),
        "p_value": round(float(ols_all.pvalues["log_price"]), 6),
        "r_squared": round(float(ols_all.rsquared), 4),
        "sample_size": int(len(work)),
        "sensitivity": _classify_sensitivity(float(ols_all.params["log_price"])),
    }

    payload = {
        "global": global_summary,
        "products": per_product,
    }

    if save_artifacts:
        joblib.dump(payload, MODELS_DIR / "elasticity_model.pkl")
        _ELAST_CACHE["artifact"] = payload
        with open(MODELS_DIR / "elasticity_summary.json", "w", encoding="utf-8") as fp:
            json.dump(payload, fp, indent=2)

    return payload


def load_elasticity_artifact() -> dict[str, Any] | None:
    if _ELAST_CACHE["artifact"] is not None:
        return _ELAST_CACHE["artifact"]
    path = MODELS_DIR / "elasticity_model.pkl"
    if not path.exists():
        return None
    art = joblib.load(path)
    _ELAST_CACHE["artifact"] = art
    return art
