"""Causal Double Machine Learning (Robinson's Cross-Fitted DML) elasticity estimator."""

from __future__ import annotations

import json
from typing import Any

import joblib
import numpy as np
import pandas as pd
import statsmodels.api as sm
from lightgbm import LGBMRegressor
from sklearn.model_selection import KFold

from src.config import MODELS_DIR, PRODUCT_CATALOG


_DML_CACHE: dict[str, Any] = {"artifact": None}


def fit_causal_dml_elasticity(
    df: pd.DataFrame,
    ols_results: dict[str, Any] | None = None,
    save_artifacts: bool = True,
) -> dict[str, Any]:
    """Estimate debiased causal price elasticity via 5-fold cross-fitted Double ML.

    Model:
        ln(Q) = theta * ln(P) + g(W) + eps
        ln(P) = m(W) + nu

    Cross-fitted nuisance learners residualize both log-demand and log-price against
    confounders W (competitor price, holiday, payday, temperature, inventory, views,
    weekend, diurnal hour cycles), then estimate theta by HC3 OLS on residuals.
    Compares recovered causal elasticity vs planted simulator ground truth and OLS.
    """
    if df.empty:
        raise ValueError("Cannot run Causal DML on empty DataFrame.")

    work = df[(df["price"] > 0) & (df["competitor_price"] > 0) & (df["units_sold"] > 0)].copy()
    work["timestamp"] = pd.to_datetime(work["timestamp"])
    work["log_price"] = np.log(work["price"])
    work["log_demand"] = np.log(work["units_sold"])
    work["log_comp_price"] = np.log(work["competitor_price"])
    work["is_weekend"] = (work["timestamp"].dt.dayofweek >= 5).astype(int)
    work["is_payday"] = (
        work["payday_window"].astype(int)
        if "payday_window" in work.columns
        else ((work["timestamp"].dt.day <= 5) | (work["timestamp"].dt.day >= 28)).astype(int)
    )
    work["hour_sin"] = np.sin(2.0 * np.pi * work["timestamp"].dt.hour / 24.0)
    work["hour_cos"] = np.cos(2.0 * np.pi * work["timestamp"].dt.hour / 24.0)
    work["log_views"] = np.log1p(work["views"].clip(lower=0)) if "views" in work.columns else 5.5

    confounders = [
        "log_comp_price",
        "holiday",
        "is_payday",
        "temperature",
        "is_weekend",
        "hour_sin",
        "hour_cos",
        "inventory",
        "log_views",
    ]

    catalog_truth = {p["product_id"]: p["true_elasticity"] for p in PRODUCT_CATALOG}
    ols_prods = (ols_results or {}).get("products", {})

    per_product: dict[str, dict[str, Any]] = {}
    kf = KFold(n_splits=5, shuffle=True, random_state=42)

    for pid, grp in work.groupby("product_id"):
        if len(grp) < 60:
            continue
        W = grp[confounders].to_numpy(dtype=float)
        T = grp["log_price"].to_numpy(dtype=float)
        Y = grp["log_demand"].to_numpy(dtype=float)

        y_res = np.zeros_like(Y)
        t_res = np.zeros_like(T)

        for train_idx, val_idx in kf.split(W):
            m_y = LGBMRegressor(n_estimators=90, max_depth=4, learning_rate=0.06, random_state=42, verbose=-1)
            m_t = LGBMRegressor(n_estimators=90, max_depth=4, learning_rate=0.06, random_state=42, verbose=-1)
            m_y.fit(W[train_idx], Y[train_idx])
            m_t.fit(W[train_idx], T[train_idx])
            y_res[val_idx] = Y[val_idx] - m_y.predict(W[val_idx])
            t_res[val_idx] = T[val_idx] - m_t.predict(W[val_idx])

        # Guard degenerate zero-variance treatment residuals
        if np.std(t_res) < 1e-6:
            continue

        dml_fit = sm.OLS(y_res, t_res).fit(cov_type="HC3")
        theta = float(dml_fit.params[0])
        se = float(dml_fit.bse[0])
        ci_low, ci_high = [float(v) for v in dml_fit.conf_int()[0]]
        p_val = float(dml_fit.pvalues[0])

        planted_true = catalog_truth.get(str(pid))
        ols_est = ols_prods.get(str(pid), {}).get("elasticity")

        per_product[str(pid)] = {
            "product_id": str(pid),
            "causal_elasticity": round(theta, 4),
            "std_err": round(se, 4),
            "ci_low": round(ci_low, 4),
            "ci_high": round(ci_high, 4),
            "p_value": round(p_val, 6),
            "ols_baseline_elasticity": round(float(ols_est), 4) if ols_est is not None else None,
            "planted_true_elasticity": planted_true,
            "dml_abs_error": round(abs(theta - planted_true), 4) if planted_true is not None else None,
            "ols_abs_error": round(abs(float(ols_est) - planted_true), 4)
            if (planted_true is not None and ols_est is not None)
            else None,
            "recovered_within_95_ci": bool(ci_low <= planted_true <= ci_high)
            if planted_true is not None
            else None,
            "sample_size": int(len(grp)),
        }

    payload = {
        "method": "5-Fold Cross-Fitted Double Machine Learning (Robinson's Orthogonalized DML)",
        "products": per_product,
    }

    if save_artifacts:
        joblib.dump(payload, MODELS_DIR / "causal_dml.pkl")
        _DML_CACHE["artifact"] = payload
        with open(MODELS_DIR / "causal_dml_summary.json", "w", encoding="utf-8") as fp:
            json.dump(payload, fp, indent=2)

    return payload


def load_causal_dml_artifact() -> dict[str, Any] | None:
    if _DML_CACHE["artifact"] is not None:
        return _DML_CACHE["artifact"]
    path = MODELS_DIR / "causal_dml.pkl"
    if not path.exists():
        return None
    art = joblib.load(path)
    _DML_CACHE["artifact"] = art
    return art
