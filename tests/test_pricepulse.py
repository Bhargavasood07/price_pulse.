"""Automated test suite for PricePulse AI monotonic ML, DML, constraints, and API."""

from __future__ import annotations

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from src.auth import ADMIN_PIN, ADMIN_USERNAME
from src.config import PRODUCT_CATALOG
from src.data_ingestion.historical_generator import generate_historical_dataset
from src.elasticity.causal_dml import fit_causal_dml_elasticity
from src.elasticity.elasticity_model import fit_elasticity_models
from src.features.feature_engineering import engineer_features
from src.forecasting.demand_model import train_and_evaluate_models
from src.optimization.bandit import ThompsonPriceBandit
from src.optimization.price_optimizer import optimize_price
from src.preprocessing.clean_data import clean_sales_dataframe


def test_clean_sales_filters_invalid_and_duplicates() -> None:
    df = pd.DataFrame(
        [
            {"timestamp": "2026-11-01 10:00:00", "product_id": "P101", "price": 2000, "cost_price": 1200, "competitor_price": 1900, "units_sold": 10, "inventory": 100},
            {"timestamp": "2026-11-01 10:00:00", "product_id": "P101", "price": 2000, "cost_price": 1200, "competitor_price": 1900, "units_sold": 12, "inventory": 98},
            {"timestamp": "2026-11-01 10:30:00", "product_id": "P101", "price": -50, "cost_price": 1200, "competitor_price": 1900, "units_sold": 5, "inventory": 95},
            {"timestamp": "2026-11-01 11:00:00", "product_id": None, "price": 2000, "cost_price": 1200, "competitor_price": 1900, "units_sold": 5, "inventory": 95},
        ]
    )
    cleaned = clean_sales_dataframe(df)
    assert len(cleaned) == 1
    assert cleaned.iloc[0]["units_sold"] == 12


def test_feature_engineering_has_no_target_leakage() -> None:
    timestamps = pd.date_range("2026-11-01", periods=12, freq="30min")
    df = pd.DataFrame(
        {
            "timestamp": timestamps,
            "product_id": ["P101"] * 12,
            "price": [2000.0] * 12,
            "cost_price": [1200.0] * 12,
            "competitor_price": [1900.0] * 12,
            "units_sold": list(range(10, 22)),
            "inventory": [150] * 12,
            "views": [300] * 12,
            "cart_additions": [30] * 12,
            "temperature": [26.0] * 12,
            "discount": [0.0] * 12,
            "holiday": [0] * 12,
        }
    )
    feat = engineer_features(df, drop_na=False)
    assert feat.loc[8, "lag_1"] == 17
    assert np.isclose(feat.loc[8, "rolling_mean_7"], 14.0)


def test_monotonic_ml_dml_bandit_and_mrp_cooldown_constraints() -> None:
    raw = generate_historical_dataset(days=7, interval_minutes=30, seed=7, save_csv=False)
    cleaned = clean_sales_dataframe(raw)
    feat = engineer_features(cleaned, drop_na=True)

    metrics = train_and_evaluate_models(feat, save_artifacts=False)
    assert len(metrics["leaderboard"]) == 4
    assert metrics["empirical_80_coverage_pct"] >= 50.0

    ols = fit_elasticity_models(cleaned, save_artifacts=False)
    dml = fit_causal_dml_elasticity(cleaned, ols_results=ols, save_artifacts=False)
    assert dml["products"]["P101"]["causal_elasticity"] < 0

    prod = PRODUCT_CATALOG[0]
    opt = optimize_price(
        product=prod,
        recent_units=[20.0, 22.0, 24.0, 25.0, 21.0, 23.0, 24.0],
        recent_inventories=[180.0] * 7,
        competitor_price=1850.0,
        inventory=180,
        views=380,
        cart_additions=48,
        temperature=26.5,
        discount=0.0,
        holiday=0,
        elasticity=dml["products"]["P101"]["causal_elasticity"],
        demand_artifact=None,
    )
    assert opt["bounds"]["min_feasible"] <= opt["recommended_price"] <= opt["mrp"]
    assert opt["pred_low"] <= opt["predicted_demand"] <= opt["pred_high"]

    # Daily flip-flop cooldown lock must freeze price at current_price
    opt_locked = optimize_price(
        product=prod,
        recent_units=[20.0] * 7,
        recent_inventories=[180.0] * 7,
        competitor_price=1850.0,
        inventory=180,
        views=380,
        cart_additions=48,
        temperature=26.5,
        discount=0.0,
        holiday=0,
        elasticity=-1.75,
        daily_changes_count=prod["max_daily_changes"],
    )
    assert opt_locked["cooldown_locked"] is True
    assert opt_locked["recommended_price"] == prod["current_price"]

    bandit = ThompsonPriceBandit()
    arm, b_price = bandit.select_price(2000.0, 1440.0, 2599.0)
    assert 1440.0 <= b_price <= 2599.0
    bandit.update(arm, 15000.0)


def test_api_endpoints_end_to_end() -> None:
    from api.main import app

    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        over = client.get("/api/overview").json()
        assert over["active_products"] >= 6
        assert "gross_margin_pct" in over["business_kpis"]

        products = client.get("/api/products").json()["products"]
        assert len(products) >= 6

        detail = client.get("/api/products/P101/detail").json()
        assert "price_curve" in detail["optimization"]
        curve = detail["optimization"]["price_curve"]
        # Verify monotonic demand sweep: higher price cannot produce higher predicted demand
        demands = [pt["predicted_demand"] for pt in curve]
        assert all(demands[i] >= demands[i + 1] - 1e-6 for i in range(len(demands) - 1))

        r_whatif = client.post(
            "/api/simulate/what-if",
            json={
                "product_id": "P101",
                "candidate_price": 1899.0,
                "competitor_price": 1850.0,
                "inventory": 180,
                "temperature": 27.0,
                "holiday": 0,
                "discount": 5.0,
            },
        )
        assert r_whatif.status_code == 200
        assert r_whatif.json()["recommended_price"] == 1899.0

        r_analyst = client.post(
            "/api/analyst/ask",
            json={"product_id": "P101", "question": "What if competitor drops to 1700?"},
        )
        assert r_analyst.status_code == 200
        assert "P101" in r_analyst.json()["answer"]
        assert "1,700" in r_analyst.json()["answer"]

        r_mon = client.get("/api/monitoring").json()
        assert len(r_mon["strategy_benchmark"]) == 4
        assert r_mon["causal_dml"] is not None

        # Admin authentication gate: unauthenticated & wrong-PIN requests must be rejected
        assert client.get("/admin/overview").status_code == 401
        assert client.post("/api/governance/kill-switch").status_code == 401
        assert client.get("/admin/overview", headers={"Authorization": "Bearer forged.invalid.token"}).status_code == 403
        assert client.post("/admin/auth/login", json={"username": ADMIN_USERNAME, "pin": "wrong-pin"}).status_code == 401

        r_login = client.post("/admin/auth/login", json={"username": ADMIN_USERNAME, "pin": ADMIN_PIN})
        assert r_login.status_code == 200
        admin_token = r_login.json()["access_token"]
        admin_headers = {"Authorization": f"Bearer {admin_token}"}
        assert client.get("/admin/auth/status", headers=admin_headers).json()["authenticated"] is True

        # Kill Switch blocks approvals, then release restores normal behavior
        ks_on = client.post("/api/governance/kill-switch", headers=admin_headers).json()
        assert ks_on["kill_switch_active"] is True
        rec_id = client.get("/api/products").json()["products"][0]["recommendation_id"]
        assert client.post(f"/api/recommendations/{rec_id}/approve", json={"reviewer": "pytest"}).status_code == 409
        ks_off = client.post("/api/governance/kill-switch", headers=admin_headers).json()
        assert ks_off["kill_switch_active"] is False

        p0 = client.get("/api/products").json()["products"][0]
        rec_id2 = p0["recommendation_id"]
        # Guardrail rejection tests: above MRP, below margin floor, beyond ±15% step cap
        assert client.post(
            f"/recommendations/{rec_id2}/approve",
            json={"applied_price": 9999.0, "reviewer": "pytest"},
        ).status_code == 400
        assert client.post(
            f"/recommendations/{rec_id2}/approve",
            json={"applied_price": 500.0, "reviewer": "pytest"},
        ).status_code == 400
        beyond_step = round(p0["current_price"] * 0.80, 2) if p0["current_price"] * 0.80 >= p0["min_price"] else round(p0["current_price"] * 1.22, 2)
        assert client.post(
            f"/recommendations/{rec_id2}/approve",
            json={"applied_price": beyond_step, "reviewer": "pytest"},
        ).status_code == 400

        assert client.post(f"/api/recommendations/{rec_id2}/approve", json={"reviewer": "pytest"}).status_code == 200

        for shock in ("demand_spike", "competitor_drop", "sudden_stockout", "supply_delay"):
            r_shock = client.post("/simulator/scenarios", json={"shock_type": shock, "product_id": "P101"})
            assert r_shock.status_code == 200
            run_id = r_shock.json()["run_id"]
            assert client.get(f"/simulator/runs/{run_id}").status_code == 200

        assert client.get("/products").status_code == 200
        assert client.get("/products/P101").status_code == 200
        r_fc = client.get("/products/P101/forecast?horizon=60")
        assert r_fc.status_code == 200
        assert "p10" in r_fc.json() and "p50" in r_fc.json() and "p90" in r_fc.json()
        assert client.get("/products/P101/elasticity").status_code == 200
        assert client.get("/monitoring/health").status_code == 200

        r_opt = client.post("/optimize", json={"product_id": "P101", "price": 1950.0, "inventory": 120})
        assert r_opt.status_code == 200
        assert "stockout_risk_pct" in r_opt.json()

        r_ev_comp = client.post("/events/competitor", json={"product_id": "P101", "competitor_price": 1790.0})
        assert r_ev_comp.status_code == 200
        r_ev_inv = client.post("/events/inventory", json={"product_id": "P101", "available_units": 90})
        assert r_ev_inv.status_code == 200
        r_ev_sale = client.post("/events/sale", json={"product_id": "P101", "units_sold": 12})
        assert r_ev_sale.status_code == 200

        # Data Reliability Engine: idempotency, invalid price rejection, storefront events & Shopify webhook
        import uuid
        idem_id = f"EVT-IDEM-{uuid.uuid4().hex[:8]}"
        r_s1 = client.post("/events/sale", json={"event_id": idem_id, "product_id": "P101", "units_sold": 1, "source": "store_webhook"})
        assert r_s1.status_code == 200 and r_s1.json()["status"] == "ingested"
        r_s2 = client.post("/events/sale", json={"event_id": idem_id, "product_id": "P101", "units_sold": 1, "source": "store_webhook"})
        assert r_s2.status_code == 200 and r_s2.json()["status"] == "duplicate_ignored"

        assert client.post("/events/competitor", json={"product_id": "P101", "competitor_price": -50.0}).status_code == 422
        assert client.post(
            "/events/competitor",
            json={"product_id": "P101", "competitor_price": 1850.0, "event_timestamp": "2099-01-01T10:00:00+00:00"},
        ).status_code == 422

        r_cust = client.post("/events/customer", json={"product_id": "P101", "event_type": "product_viewed", "count": 25})
        assert r_cust.status_code == 200 and r_cust.json()["funnel"]["views_5m"] >= 25

        wh_id = f"SHP-{uuid.uuid4().hex[:8]}"
        r_wh1 = client.post(
            "/webhooks/shopify",
            json={"product_id": "P101", "quantity": 1, "price": 1999.0},
            headers={"X-Shopify-Topic": "orders/create", "X-Shopify-Webhook-Id": wh_id},
        )
        assert r_wh1.status_code == 200 and r_wh1.json()["status"] == "ingested"
        r_wh2 = client.post(
            "/webhooks/shopify",
            json={"product_id": "P101", "quantity": 1, "price": 1999.0},
            headers={"X-Shopify-Topic": "orders/create", "X-Shopify-Webhook-Id": wh_id},
        )
        assert r_wh2.status_code == 200 and r_wh2.json()["status"] == "duplicate_ignored"

        # Stale competitor feed triggers Safety Hold, then restoring fresh feed clears hold
        assert client.post("/reliability/simulate-test", json={"action": "stale_competitor", "product_id": "P101"}).status_code == 200
        p101_stale = [p for p in client.get("/api/products").json()["products"] if p["product_id"] == "P101"][0]
        assert p101_stale["competitor_trusted"] is False
        assert p101_stale["competitor_data_status"] == "STALE"
        assert "Safety Hold" in p101_stale["guardrail_status"]
        assert p101_stale["recommended_price"] == p101_stale["current_price"]

        assert client.post("/reliability/simulate-test", json={"action": "refresh_competitor", "product_id": "P101"}).status_code == 200
        p101_fresh = [p for p in client.get("/api/products").json()["products"] if p["product_id"] == "P101"][0]
        assert p101_fresh["competitor_trusted"] is True
        assert p101_fresh["competitor_data_status"] == "FRESH"

        r_rel = client.get("/reliability/status")
        assert r_rel.status_code == 200 and len(r_rel.json()["streams"]) == 5
        r_sysperf = client.get("/analytics/system-performance")
        assert r_sysperf.status_code == 200
        assert "data_freshness" in r_sysperf.json() and "constraint_violation_rate" in r_sysperf.json()

        rec_explain_id = client.get("/recommendations?status=pending").json()["recommendations"][0]["id"]
        r_exp = client.get(f"/recommendations/{rec_explain_id}/explain")
        assert r_exp.status_code == 200
        assert len(r_exp.json()["shap_drivers"]) > 0

        # RBAC check: analyst cannot approve, and X-Role: admin alone cannot bypass bearer auth for guardrails
        assert client.post(
            f"/recommendations/{rec_explain_id}/approve",
            json={"reviewer": "analyst"},
            headers={"X-Role": "analyst"},
        ).status_code == 403
        assert client.put(
            "/admin/guardrails/P101",
            json={
                "mrp": 2999.0,
                "min_price": 1440.0,
                "max_price": 2599.0,
                "margin_floor_pct": 0.08,
                "max_change_pct": 0.15,
                "max_daily_changes": 2,
            },
            headers={"X-Role": "admin"},
        ).status_code == 401
        assert client.put(
            "/admin/guardrails/P101",
            json={
                "mrp": 2999.0,
                "min_price": 1440.0,
                "max_price": 2599.0,
                "margin_floor_pct": 0.08,
                "max_change_pct": 0.15,
                "max_daily_changes": 2,
            },
            headers=admin_headers,
        ).status_code == 200

        # Admin-only telemetry, JSONL logs, audit export, and logout revocation
        r_adm_ov = client.get("/admin/overview", headers=admin_headers)
        assert r_adm_ov.status_code == 200
        assert r_adm_ov.json()["admin_user"] == ADMIN_USERNAME
        assert client.get("/admin/events-log?limit=10", headers=admin_headers).status_code == 200
        r_adm_aud = client.get("/admin/audit-export", headers=admin_headers)
        assert r_adm_aud.status_code == 200
        assert "pricing_history" in r_adm_aud.json()

        # Inventory Intelligence, Stock Forecast, Reorder, Markdown, Alerts, Cohorts & Scenario Compare
        r_inv = client.get("/inventory/summary?lead_time_days=2.0")
        assert r_inv.status_code == 200
        inv_items = r_inv.json()["items"]
        assert len(inv_items) >= 6
        first = inv_items[0]
        assert np.isclose(first["days_of_cover"], first["available_units"] / first["forecast_daily_demand"], atol=0.05)
        assert first["abc_class"] in {"A", "B", "C"}
        assert first["xyz_class"] in {"X", "Y", "Z"}
        assert first["forecast_mae"] is not None

        r_sf = client.get("/products/P101/stock-forecast?horizon_days=7")
        assert r_sf.status_code == 200
        assert len(r_sf.json()["curve"]) == 8

        assert client.get("/inventory/reorder-suggestions").status_code == 200
        r_md = client.post("/inventory/markdown-plan", json={"product_id": "P101", "target_clear_units": 50, "deadline_days": 7})
        assert r_md.status_code == 200
        assert len(r_md.json()["schedule"]) == 3

        assert client.get("/alerts").status_code == 200
        r_coh = client.get("/analytics/cohorts-and-categories")
        assert r_coh.status_code == 200
        assert len(r_coh.json()["categories"]) >= 3

        r_cmp = client.post(
            "/simulator/compare",
            json={"product_id": "P101", "demand_multiplier": 1.4, "lead_time_days": 5.0, "competitor_drop_pct": 10.0},
        )
        assert r_cmp.status_code == 200
        assert r_cmp.json()["scenario"]["daily_demand"] > r_cmp.json()["baseline"]["daily_demand"]

        # Custom SKU onboarding via POST /products
        r_new = client.post(
            "/products",
            json={
                "product_id": "P999",
                "name": "Test Wireless Soundbar",
                "category": "Audio",
                "current_price": 4999.0,
                "cost_price": 3100.0,
                "mrp": 6499.0,
                "competitor_price": 4799.0,
                "initial_inventory": 85,
            },
            headers={"X-Role": "admin"},
        )
        assert r_new.status_code in {200, 409}

        # Logout revokes Admin token immediately
        assert client.post("/admin/auth/logout", headers=admin_headers).status_code == 200
        assert client.get("/admin/overview", headers=admin_headers).status_code == 403
