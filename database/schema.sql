-- PricePulse AI - PostgreSQL Relational Schema
-- Compatible with PostgreSQL 15+ (and mirrored in SQLite for zero-setup local runs)

CREATE TABLE IF NOT EXISTS products (
    product_id VARCHAR(32) PRIMARY KEY,
    name VARCHAR(160) NOT NULL,
    category VARCHAR(80) NOT NULL,
    current_price DOUBLE PRECISION NOT NULL CHECK (current_price > 0),
    cost_price DOUBLE PRECISION NOT NULL CHECK (cost_price >= 0),
    min_price DOUBLE PRECISION NOT NULL CHECK (min_price > 0),
    max_price DOUBLE PRECISION NOT NULL CHECK (max_price >= min_price),
    mrp DOUBLE PRECISION NOT NULL CHECK (mrp >= max_price),
    gst_rate DOUBLE PRECISION NOT NULL DEFAULT 0.18,
    margin_floor_pct DOUBLE PRECISION NOT NULL DEFAULT 0.08,
    max_change_pct DOUBLE PRECISION NOT NULL DEFAULT 0.15,
    max_daily_changes INTEGER NOT NULL DEFAULT 2,
    base_demand DOUBLE PRECISION NOT NULL DEFAULT 25.0,
    true_elasticity DOUBLE PRECISION,
    is_essential BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sales (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMP NOT NULL,
    product_id VARCHAR(32) NOT NULL REFERENCES products(product_id),
    price DOUBLE PRECISION NOT NULL CHECK (price > 0),
    cost_price DOUBLE PRECISION NOT NULL,
    competitor_price DOUBLE PRECISION NOT NULL CHECK (competitor_price > 0),
    units_sold INTEGER NOT NULL CHECK (units_sold >= 0),
    stockout_units INTEGER NOT NULL DEFAULT 0,
    revenue DOUBLE PRECISION NOT NULL,
    profit DOUBLE PRECISION NOT NULL,
    inventory INTEGER NOT NULL CHECK (inventory >= 0),
    views INTEGER NOT NULL DEFAULT 0,
    cart_additions INTEGER NOT NULL DEFAULT 0,
    temperature DOUBLE PRECISION NOT NULL DEFAULT 25.0,
    discount DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    holiday INTEGER NOT NULL DEFAULT 0,
    festival_name VARCHAR(64),
    payday_window INTEGER NOT NULL DEFAULT 0,
    cod_share DOUBLE PRECISION NOT NULL DEFAULT 0.42,
    region_tier VARCHAR(32) NOT NULL DEFAULT 'Metro-Tier1',
    data_source VARCHAR(32) NOT NULL DEFAULT 'synthetic'
);

CREATE INDEX IF NOT EXISTS idx_sales_product_ts ON sales(product_id, timestamp);

CREATE TABLE IF NOT EXISTS inventory (
    product_id VARCHAR(32) PRIMARY KEY REFERENCES products(product_id),
    available_units INTEGER NOT NULL CHECK (available_units >= 0),
    reorder_point INTEGER NOT NULL DEFAULT 40,
    restock_eta_hours DOUBLE PRECISION NOT NULL DEFAULT 24.0,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS competitor_prices (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMP NOT NULL,
    product_id VARCHAR(32) NOT NULL REFERENCES products(product_id),
    competitor_name VARCHAR(80) NOT NULL DEFAULT 'MarketLeader',
    competitor_price DOUBLE PRECISION NOT NULL CHECK (competitor_price > 0),
    in_stock BOOLEAN NOT NULL DEFAULT TRUE,
    source VARCHAR(32) NOT NULL DEFAULT 'synthetic_feed'
);

CREATE INDEX IF NOT EXISTS idx_comp_product_ts ON competitor_prices(product_id, timestamp);

CREATE TABLE IF NOT EXISTS demand_predictions (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMP NOT NULL,
    product_id VARCHAR(32) NOT NULL REFERENCES products(product_id),
    horizon_minutes INTEGER NOT NULL,
    predicted_demand DOUBLE PRECISION NOT NULL,
    pred_low DOUBLE PRECISION,
    pred_high DOUBLE PRECISION,
    actual_demand DOUBLE PRECISION,
    model_name VARCHAR(64) NOT NULL,
    mae_rolling DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS price_recommendations (
    id SERIAL PRIMARY KEY,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    product_id VARCHAR(32) NOT NULL REFERENCES products(product_id),
    current_price DOUBLE PRECISION NOT NULL,
    recommended_price DOUBLE PRECISION NOT NULL,
    applied_price DOUBLE PRECISION,
    competitor_price DOUBLE PRECISION NOT NULL,
    predicted_demand DOUBLE PRECISION NOT NULL,
    pred_low DOUBLE PRECISION,
    pred_high DOUBLE PRECISION,
    available_inventory INTEGER NOT NULL,
    expected_revenue DOUBLE PRECISION NOT NULL,
    expected_profit DOUBLE PRECISION NOT NULL,
    elasticity DOUBLE PRECISION NOT NULL,
    causal_elasticity DOUBLE PRECISION,
    confidence_low DOUBLE PRECISION,
    confidence_high DOUBLE PRECISION,
    confidence_level VARCHAR(16) NOT NULL DEFAULT 'Medium',
    guardrail_status VARCHAR(160) NOT NULL DEFAULT 'Passed: MRP, ±15%, margin',
    model_version VARCHAR(64) NOT NULL DEFAULT 'v2-monotonic',
    feature_snapshot_json TEXT,
    guardrail_config_json TEXT,
    shap_json TEXT,
    latency_ms DOUBLE PRECISION,
    status VARCHAR(24) NOT NULL DEFAULT 'pending_review',
    requires_approval BOOLEAN NOT NULL DEFAULT TRUE,
    explanation TEXT NOT NULL,
    constraint_notes TEXT,
    reviewed_at TIMESTAMP,
    reviewed_by VARCHAR(64)
);

CREATE TABLE IF NOT EXISTS pricing_history (
    id SERIAL PRIMARY KEY,
    changed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    product_id VARCHAR(32) NOT NULL REFERENCES products(product_id),
    old_price DOUBLE PRECISION NOT NULL,
    recommended_price DOUBLE PRECISION NOT NULL,
    applied_price DOUBLE PRECISION NOT NULL,
    expected_demand DOUBLE PRECISION,
    expected_profit DOUBLE PRECISION,
    actual_demand DOUBLE PRECISION,
    actual_profit DOUBLE PRECISION,
    action VARCHAR(24) NOT NULL,
    reason TEXT
);

CREATE TABLE IF NOT EXISTS model_performance (
    id SERIAL PRIMARY KEY,
    evaluated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    model_name VARCHAR(64) NOT NULL,
    mae DOUBLE PRECISION NOT NULL,
    rmse DOUBLE PRECISION NOT NULL,
    mape DOUBLE PRECISION NOT NULL,
    r2 DOUBLE PRECISION NOT NULL,
    drift_detected BOOLEAN NOT NULL DEFAULT FALSE,
    drift_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS governance_state (
    key VARCHAR(64) PRIMARY KEY,
    value VARCHAR(256) NOT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS simulator_runs (
    id SERIAL PRIMARY KEY,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    scenario_type VARCHAR(48) NOT NULL,
    product_id VARCHAR(32) NOT NULL,
    summary_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ingested_events (
    event_id VARCHAR(64) PRIMARY KEY,
    event_type VARCHAR(32) NOT NULL,
    product_id VARCHAR(32) NOT NULL,
    source VARCHAR(48) NOT NULL DEFAULT 'event_api',
    event_timestamp TIMESTAMP NOT NULL,
    received_timestamp TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    validation_status VARCHAR(24) NOT NULL DEFAULT 'PASSED',
    data_status VARCHAR(24) NOT NULL DEFAULT 'FRESH',
    rejection_reason TEXT,
    processing_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    payload_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_ingested_product_type ON ingested_events(product_id, event_type);

CREATE TABLE IF NOT EXISTS customer_activity_metrics (
    product_id VARCHAR(32) PRIMARY KEY REFERENCES products(product_id),
    views_5m INTEGER NOT NULL DEFAULT 0,
    cart_adds_5m INTEGER NOT NULL DEFAULT 0,
    checkout_starts_5m INTEGER NOT NULL DEFAULT 0,
    purchases_5m INTEGER NOT NULL DEFAULT 0,
    removals_5m INTEGER NOT NULL DEFAULT 0,
    conversion_rate_pct DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    last_event_type VARCHAR(32) NOT NULL DEFAULT 'product_viewed',
    source VARCHAR(48) NOT NULL DEFAULT 'demo_storefront',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
