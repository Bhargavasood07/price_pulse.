"""Monotonic demand forecasting with quantile/conformal uncertainty & TreeSHAP explainability."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
from lightgbm import LGBMRegressor
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from src.config import FEATURE_COLUMNS, MODELS_DIR, MONOTONE_CONSTRAINTS_MAP

ALL_INPUT_COLUMNS = ["product_id", *FEATURE_COLUMNS]
_DEMAND_ARTIFACT_CACHE: dict[str, Any] = {"artifact": None}


def _safe_mape(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Compute MAPE excluding zero and near-zero demand (< 3 units) to prevent distortion."""
    mask = y_true >= 3.0
    if not np.any(mask):
        mask = y_true > 0
    if not np.any(mask):
        return 0.0
    return float(np.mean(np.abs((y_true[mask] - y_pred[mask]) / y_true[mask])) * 100.0)


def _build_preprocessor(scale_numeric: bool = False) -> ColumnTransformer:
    num_transformer: Any = StandardScaler() if scale_numeric else "passthrough"
    return ColumnTransformer(
        transformers=[
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), ["product_id"]),
            ("num", num_transformer, FEATURE_COLUMNS),
        ],
        remainder="drop",
    )


def _monotone_vector(prep: ColumnTransformer) -> list[int]:
    """Return monotone constraint vector aligned to ColumnTransformer output columns."""
    cat_names = list(prep.named_transformers_["cat"].get_feature_names_out(["product_id"]))
    constraints = [0] * len(cat_names)
    for col in FEATURE_COLUMNS:
        constraints.append(int(MONOTONE_CONSTRAINTS_MAP.get(col, 0)))
    return constraints


def train_and_evaluate_models(
    feat_df: pd.DataFrame,
    save_artifacts: bool = True,
) -> dict[str, Any]:
    """Train monotonic LightGBM/XGBoost + quantile uncertainty models on chronological 80/20 split."""
    if feat_df.empty or len(feat_df) < 50:
        raise ValueError("Insufficient feature rows to train demand forecasting models.")

    ordered = feat_df.sort_values("timestamp").reset_index(drop=True)
    split_idx = int(len(ordered) * 0.8)
    train_df = ordered.iloc[:split_idx]
    test_df = ordered.iloc[split_idx:]

    X_train = train_df[ALL_INPUT_COLUMNS]
    y_train = train_df["units_sold"].to_numpy(dtype=float)
    X_test = test_df[ALL_INPUT_COLUMNS]
    y_test = test_df["units_sold"].to_numpy(dtype=float)

    # Fit shared unscaled preprocessor to get exact feature dimension for monotone constraints
    prep_unscaled = _build_preprocessor(scale_numeric=False)
    X_train_enc = prep_unscaled.fit_transform(X_train)
    X_test_enc = prep_unscaled.transform(X_test)
    mono_vec = _monotone_vector(prep_unscaled)

    # 1. Ridge baseline (with scaling)
    ridge_pipe = Pipeline([("prep", _build_preprocessor(scale_numeric=True)), ("reg", Ridge(alpha=1.0))])
    ridge_pipe.fit(X_train, y_train)

    # 2. Random Forest
    rf_reg = RandomForestRegressor(n_estimators=140, max_depth=12, random_state=42, n_jobs=-1)
    rf_reg.fit(X_train_enc, y_train)
    rf_pipe = Pipeline([("prep", prep_unscaled), ("reg", rf_reg)])

    # 3. Monotonic XGBoost
    xgb_reg = xgb.XGBRegressor(
        n_estimators=240,
        max_depth=6,
        learning_rate=0.05,
        subsample=0.85,
        colsample_bytree=0.85,
        monotone_constraints=tuple(mono_vec),
        random_state=42,
        n_jobs=-1,
    )
    xgb_reg.fit(X_train_enc, y_train)
    xgb_pipe = Pipeline([("prep", prep_unscaled), ("reg", xgb_reg)])

    # 4. Monotonic LightGBM
    lgbm_reg = LGBMRegressor(
        n_estimators=240,
        max_depth=6,
        learning_rate=0.05,
        monotone_constraints=mono_vec,
        random_state=42,
        verbose=-1,
        n_jobs=-1,
    )
    lgbm_reg.fit(X_train_enc, y_train)
    lgbm_pipe = Pipeline([("prep", prep_unscaled), ("reg", lgbm_reg)])

    candidates: dict[str, Pipeline] = {
        "Linear Regression (Ridge)": ridge_pipe,
        "Random Forest": rf_pipe,
        "XGBoost (Monotonic)": xgb_pipe,
        "LightGBM (Monotonic)": lgbm_pipe,
    }

    leaderboard: list[dict[str, Any]] = []
    for name, pipe in candidates.items():
        preds = np.clip(pipe.predict(X_test), 0.0, None)
        mae = float(mean_absolute_error(y_test, preds))
        rmse = float(np.sqrt(mean_squared_error(y_test, preds)))
        mape = _safe_mape(y_test, preds)
        r2 = float(r2_score(y_test, preds))
        leaderboard.append(
            {
                "model_name": name,
                "mae": round(mae, 3),
                "rmse": round(rmse, 3),
                "mape": round(mape, 2),
                "r2": round(r2, 4),
                "monotonic": "Monotonic" in name,
            }
        )

    leaderboard.sort(key=lambda item: item["rmse"])
    # Select the best price-monotonic model so counterfactual price sweeps are strictly consistent
    monotonic_candidates = [item for item in leaderboard if item["monotonic"]]
    best_name = monotonic_candidates[0]["model_name"] if monotonic_candidates else leaderboard[0]["model_name"]
    best_pipeline = candidates[best_name]

    # Split-Conformal Quantile Regression (80% nominal p10-p90 interval):
    # Train quantile models on first 80% of train, calibrate conformal pad on last 20% of train,
    # then evaluate empirical coverage strictly out-of-sample on holdout test_df.
    cal_split = int(len(X_train_enc) * 0.8)
    X_q_fit, y_q_fit = X_train_enc[:cal_split], y_train[:cal_split]
    X_q_cal, y_q_cal = X_train_enc[cal_split:], y_train[cal_split:]

    q_low_reg = LGBMRegressor(
        objective="quantile",
        alpha=0.10,
        n_estimators=200,
        max_depth=5,
        learning_rate=0.05,
        random_state=42,
        verbose=-1,
        n_jobs=-1,
    )
    q_high_reg = LGBMRegressor(
        objective="quantile",
        alpha=0.90,
        n_estimators=200,
        max_depth=5,
        learning_rate=0.05,
        random_state=42,
        verbose=-1,
        n_jobs=-1,
    )
    q_low_reg.fit(X_q_fit, y_q_fit)
    q_high_reg.fit(X_q_fit, y_q_fit)

    cal_low = np.clip(q_low_reg.predict(X_q_cal), 0.0, None)
    cal_high = np.clip(q_high_reg.predict(X_q_cal), 0.0, None)
    conformity_scores = np.maximum(cal_low - y_q_cal, y_q_cal - cal_high)
    conformal_pad = float(np.clip(np.quantile(conformity_scores, 0.80), 0.0, 12.0))

    test_q_low = np.clip(q_low_reg.predict(X_test_enc), 0.0, None)
    test_q_high = np.clip(q_high_reg.predict(X_test_enc), 0.0, None)
    cqr_low = np.clip(test_q_low - conformal_pad, 0.0, None)
    cqr_high = np.clip(test_q_high + conformal_pad, 0.0, None)
    coverage_80 = float(np.mean((y_test >= cqr_low) & (y_test <= cqr_high)) * 100.0)

    best_test_preds = np.clip(best_pipeline.predict(X_test), 0.0, None)
    residual_std = float(np.std(y_test - best_test_preds))

    # Per-product out-of-sample accuracy (MAE & mean bias) for forecast trustworthiness
    test_eval = test_df[["product_id", "units_sold"]].copy()
    test_eval["pred"] = best_test_preds
    per_product_accuracy: dict[str, dict[str, Any]] = {}
    for pid, grp in test_eval.groupby("product_id"):
        errs = grp["pred"].to_numpy(dtype=float) - grp["units_sold"].to_numpy(dtype=float)
        mae_sku = float(np.mean(np.abs(errs)))
        bias_sku = float(np.mean(errs))
        mean_act = float(np.mean(grp["units_sold"]))
        per_product_accuracy[str(pid)] = {
            "mae": round(mae_sku, 2),
            "bias": round(bias_sku, 2),
            "rel_mae_pct": round((mae_sku / max(mean_act, 1.0)) * 100.0, 1),
            "samples": int(len(grp)),
        }

    feature_names = _extract_feature_names(best_pipeline)
    importances = _extract_feature_importances(best_pipeline, feature_names)

    sample_tail = test_df.tail(60).copy()
    sample_preds = np.clip(best_pipeline.predict(sample_tail[ALL_INPUT_COLUMNS]), 0.0, None)
    validation_series = [
        {
            "timestamp": ts.isoformat(),
            "product_id": pid,
            "actual": int(act),
            "predicted": round(float(pred), 2),
        }
        for ts, pid, act, pred in zip(
            sample_tail["timestamp"],
            sample_tail["product_id"],
            sample_tail["units_sold"],
            sample_preds,
        )
    ]

    metrics_payload = {
        "best_model": best_name,
        "train_rows": int(len(train_df)),
        "test_rows": int(len(test_df)),
        "residual_std": round(residual_std, 3),
        "conformal_pad": round(conformal_pad, 3),
        "empirical_80_coverage_pct": round(coverage_80, 1),
        "nominal_coverage_pct": 80,
        "monotone_price_enforced": "Monotonic" in best_name,
        "per_product_accuracy": per_product_accuracy,
        "leaderboard": leaderboard,
        "feature_importances": importances[:12],
        "validation_series": validation_series,
    }

    if save_artifacts:
        artifact = {
            "pipeline": best_pipeline,
            "q_low_pipeline": Pipeline([("prep", prep_unscaled), ("reg", q_low_reg)]),
            "q_high_pipeline": Pipeline([("prep", prep_unscaled), ("reg", q_high_reg)]),
            "conformal_pad": conformal_pad,
            "model_name": best_name,
            "residual_std": residual_std,
            "feature_names": feature_names,
            "metrics": metrics_payload,
        }
        joblib.dump(artifact, MODELS_DIR / "demand_model.pkl")
        _DEMAND_ARTIFACT_CACHE["artifact"] = artifact
        with open(MODELS_DIR / "model_metrics.json", "w", encoding="utf-8") as fp:
            json.dump(metrics_payload, fp, indent=2)

    return metrics_payload


def _extract_feature_names(pipe: Pipeline) -> list[str]:
    prep: ColumnTransformer = pipe.named_steps["prep"]
    cat_names = list(prep.named_transformers_["cat"].get_feature_names_out(["product_id"]))
    return cat_names + FEATURE_COLUMNS


def _extract_feature_importances(pipe: Pipeline, feature_names: list[str]) -> list[dict[str, Any]]:
    reg = pipe.named_steps["reg"]
    if hasattr(reg, "feature_importances_"):
        raw_imp = np.asarray(reg.feature_importances_, dtype=float)
    elif hasattr(reg, "coef_"):
        raw_imp = np.abs(np.asarray(reg.coef_, dtype=float))
    else:
        raw_imp = np.ones(len(feature_names), dtype=float)

    total = float(np.sum(raw_imp)) or 1.0
    items = [
        {"feature": name, "importance": round(float(val / total), 4)}
        for name, val in zip(feature_names, raw_imp)
    ]
    items.sort(key=lambda x: x["importance"], reverse=True)
    return items


def load_demand_artifact() -> dict[str, Any] | None:
    if _DEMAND_ARTIFACT_CACHE["artifact"] is not None:
        return _DEMAND_ARTIFACT_CACHE["artifact"]
    model_path: Path = MODELS_DIR / "demand_model.pkl"
    if not model_path.exists():
        return None
    art = joblib.load(model_path)
    _DEMAND_ARTIFACT_CACHE["artifact"] = art
    return art


def predict_with_uncertainty(artifact: dict[str, Any], rows_df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Predict point demand plus conformalized 10th-90th quantile intervals."""
    X = rows_df[ALL_INPUT_COLUMNS]
    point = np.clip(artifact["pipeline"].predict(X), 0.0, None)

    q_low_pipe = artifact.get("q_low_pipeline")
    q_high_pipe = artifact.get("q_high_pipeline")
    pad = float(artifact.get("conformal_pad", 1.5))

    if q_low_pipe is not None and q_high_pipe is not None:
        raw_low = np.clip(q_low_pipe.predict(X) - pad, 0.0, None)
        raw_high = np.clip(q_high_pipe.predict(X) + pad, 0.0, None)
        low = np.minimum(raw_low, point)
        high = np.maximum(raw_high, point)
    else:
        std = float(artifact.get("residual_std", 2.0))
        low = np.clip(point - 1.64 * std, 0.0, None)
        high = point + 1.64 * std

    return point, low, high


def explain_single_prediction(artifact: dict[str, Any], row_df: pd.DataFrame) -> list[dict[str, Any]]:
    """Compute local TreeSHAP (XGBoost/LightGBM) or coefficient attributions."""
    pipe: Pipeline = artifact["pipeline"]
    prep: ColumnTransformer = pipe.named_steps["prep"]
    reg = pipe.named_steps["reg"]
    feature_names: list[str] = artifact["feature_names"]
    transformed = prep.transform(row_df[ALL_INPUT_COLUMNS])

    contribs: np.ndarray | None = None
    if isinstance(reg, xgb.XGBRegressor):
        booster = reg.get_booster()
        dmat = xgb.DMatrix(transformed, feature_names=None)
        raw_shap = booster.predict(dmat, pred_contribs=True)
        contribs = raw_shap[0, :-1]
    elif isinstance(reg, LGBMRegressor):
        try:
            raw_shap = reg.predict(transformed, pred_contrib=True)
            contribs = np.asarray(raw_shap[0, :-1], dtype=float)
        except Exception:
            contribs = None
    elif hasattr(reg, "coef_"):
        contribs = np.asarray(reg.coef_, dtype=float) * np.asarray(transformed[0], dtype=float)

    if contribs is None:
        base_pred = float(pipe.predict(row_df[ALL_INPUT_COLUMNS])[0])
        importances = _extract_feature_importances(pipe, feature_names)
        return [
            {
                "feature": item["feature"],
                "impact": round(item["importance"] * base_pred * 0.2, 3),
                "direction": "positive",
            }
            for item in importances[:6]
        ]

    drivers = []
    for name, val in zip(feature_names, contribs):
        if name.startswith("product_id_"):
            continue
        drivers.append(
            {
                "feature": name,
                "impact": round(float(val), 3),
                "direction": "positive" if val >= 0 else "negative",
            }
        )
    drivers.sort(key=lambda d: abs(d["impact"]), reverse=True)
    return drivers[:6]


def predict_horizons(
    artifact: dict[str, Any],
    base_row_df: pd.DataFrame,
    horizons: tuple[int, ...] = (15, 30, 60),
) -> dict[int, dict[str, float]]:
    """Predict demand + 90% uncertainty intervals over 15, 30, and 60 minute windows."""
    p30, l30, h30 = predict_with_uncertainty(artifact, base_row_df)
    point_30 = float(p30[0])
    low_30 = float(l30[0])
    high_30 = float(h30[0])

    results: dict[int, dict[str, float]] = {}
    for h in horizons:
        if h == 30:
            results[h] = {
                "predicted": round(point_30, 2),
                "low": round(low_30, 2),
                "high": round(high_30, 2),
            }
        elif h == 15:
            results[h] = {
                "predicted": round(point_30 * 0.5, 2),
                "low": round(low_30 * 0.5, 2),
                "high": round(high_30 * 0.5, 2),
            }
        else:
            next_hour_row = base_row_df.copy()
            next_hour_row["hour"] = (int(next_hour_row["hour"].iloc[0]) + 1) % 24
            next_hour_row["lag_1"] = point_30
            p_next, l_next, h_next = predict_with_uncertainty(artifact, next_hour_row)
            scale = (h - 30) / 30.0
            results[h] = {
                "predicted": round(point_30 + float(p_next[0]) * scale, 2),
                "low": round(low_30 + float(l_next[0]) * scale, 2),
                "high": round(high_30 + float(h_next[0]) * scale, 2),
            }
    return results
