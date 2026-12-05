"""SQLAlchemy database layer supporting SQLite (zero-setup) and PostgreSQL."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Generator

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    create_engine,
    event,
)
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from src.config import DATABASE_URL

Base = declarative_base()


def utc_now() -> datetime:
    """Return timezone-naive UTC timestamp for consistent DB storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Product(Base):
    __tablename__ = "products"

    product_id = Column(String(32), primary_key=True)
    name = Column(String(160), nullable=False)
    category = Column(String(80), nullable=False)
    current_price = Column(Float, nullable=False)
    cost_price = Column(Float, nullable=False)
    min_price = Column(Float, nullable=False)
    max_price = Column(Float, nullable=False)
    mrp = Column(Float, nullable=False, default=5000.0)
    gst_rate = Column(Float, nullable=False, default=0.18)
    margin_floor_pct = Column(Float, nullable=False, default=0.08)
    max_change_pct = Column(Float, nullable=False, default=0.15)
    max_daily_changes = Column(Integer, nullable=False, default=2)
    base_demand = Column(Float, nullable=False, default=25.0)
    true_elasticity = Column(Float, nullable=True)
    is_essential = Column(Boolean, nullable=False, default=False)
    updated_at = Column(DateTime, nullable=False, default=utc_now)


class Sale(Base):
    __tablename__ = "sales"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, nullable=False)
    product_id = Column(String(32), ForeignKey("products.product_id"), nullable=False)
    price = Column(Float, nullable=False)
    cost_price = Column(Float, nullable=False)
    competitor_price = Column(Float, nullable=False)
    units_sold = Column(Integer, nullable=False)
    stockout_units = Column(Integer, nullable=False, default=0)
    revenue = Column(Float, nullable=False)
    profit = Column(Float, nullable=False)
    inventory = Column(Integer, nullable=False)
    views = Column(Integer, nullable=False, default=0)
    cart_additions = Column(Integer, nullable=False, default=0)
    temperature = Column(Float, nullable=False, default=25.0)
    discount = Column(Float, nullable=False, default=0.0)
    holiday = Column(Integer, nullable=False, default=0)
    festival_name = Column(String(64), nullable=True)
    payday_window = Column(Integer, nullable=False, default=0)
    cod_share = Column(Float, nullable=False, default=0.42)
    region_tier = Column(String(32), nullable=False, default="Metro-Tier1")
    data_source = Column(String(32), nullable=False, default="synthetic")

    __table_args__ = (Index("idx_sales_product_ts", "product_id", "timestamp"),)


class Inventory(Base):
    __tablename__ = "inventory"

    product_id = Column(String(32), ForeignKey("products.product_id"), primary_key=True)
    available_units = Column(Integer, nullable=False)
    reorder_point = Column(Integer, nullable=False, default=40)
    restock_eta_hours = Column(Float, nullable=False, default=24.0)
    updated_at = Column(DateTime, nullable=False, default=utc_now)


class CompetitorPrice(Base):
    __tablename__ = "competitor_prices"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, nullable=False)
    product_id = Column(String(32), ForeignKey("products.product_id"), nullable=False)
    competitor_name = Column(String(80), nullable=False, default="MarketLeader")
    competitor_price = Column(Float, nullable=False)
    in_stock = Column(Boolean, nullable=False, default=True)
    source = Column(String(32), nullable=False, default="synthetic_feed")

    __table_args__ = (Index("idx_comp_product_ts", "product_id", "timestamp"),)


class DemandPrediction(Base):
    __tablename__ = "demand_predictions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, nullable=False)
    product_id = Column(String(32), ForeignKey("products.product_id"), nullable=False)
    horizon_minutes = Column(Integer, nullable=False)
    predicted_demand = Column(Float, nullable=False)
    pred_low = Column(Float, nullable=True)
    pred_high = Column(Float, nullable=True)
    actual_demand = Column(Float, nullable=True)
    model_name = Column(String(64), nullable=False)
    mae_rolling = Column(Float, nullable=True)


class PriceRecommendation(Base):
    __tablename__ = "price_recommendations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)
    product_id = Column(String(32), ForeignKey("products.product_id"), nullable=False)
    current_price = Column(Float, nullable=False)
    recommended_price = Column(Float, nullable=False)
    applied_price = Column(Float, nullable=True)
    competitor_price = Column(Float, nullable=False)
    predicted_demand = Column(Float, nullable=False)
    pred_low = Column(Float, nullable=True)
    pred_high = Column(Float, nullable=True)
    available_inventory = Column(Integer, nullable=False)
    expected_revenue = Column(Float, nullable=False)
    expected_profit = Column(Float, nullable=False)
    elasticity = Column(Float, nullable=False)
    causal_elasticity = Column(Float, nullable=True)
    confidence_low = Column(Float, nullable=True)
    confidence_high = Column(Float, nullable=True)
    confidence_level = Column(String(16), nullable=False, default="Medium")
    guardrail_status = Column(String(160), nullable=False, default="Passed: MRP, ±15%, margin")
    model_version = Column(String(64), nullable=False, default="v2-monotonic")
    feature_snapshot_json = Column(Text, nullable=True)
    guardrail_config_json = Column(Text, nullable=True)
    shap_json = Column(Text, nullable=True)
    latency_ms = Column(Float, nullable=True)
    status = Column(String(24), nullable=False, default="pending_review")
    requires_approval = Column(Boolean, nullable=False, default=True)
    explanation = Column(Text, nullable=False)
    constraint_notes = Column(Text, nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    reviewed_by = Column(String(64), nullable=True)


class PricingHistory(Base):
    __tablename__ = "pricing_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    changed_at = Column(DateTime, nullable=False, default=utc_now)
    product_id = Column(String(32), ForeignKey("products.product_id"), nullable=False)
    old_price = Column(Float, nullable=False)
    recommended_price = Column(Float, nullable=False)
    applied_price = Column(Float, nullable=False)
    expected_demand = Column(Float, nullable=True)
    expected_profit = Column(Float, nullable=True)
    actual_demand = Column(Float, nullable=True)
    actual_profit = Column(Float, nullable=True)
    action = Column(String(24), nullable=False)
    reason = Column(Text, nullable=True)


class ModelPerformance(Base):
    __tablename__ = "model_performance"

    id = Column(Integer, primary_key=True, autoincrement=True)
    evaluated_at = Column(DateTime, nullable=False, default=utc_now)
    model_name = Column(String(64), nullable=False)
    mae = Column(Float, nullable=False)
    rmse = Column(Float, nullable=False)
    mape = Column(Float, nullable=False)
    r2 = Column(Float, nullable=False)
    drift_detected = Column(Boolean, nullable=False, default=False)
    drift_score = Column(Float, nullable=False, default=0.0)
    notes = Column(Text, nullable=True)


class GovernanceState(Base):
    __tablename__ = "governance_state"

    key = Column(String(64), primary_key=True)
    value = Column(String(256), nullable=False)
    updated_at = Column(DateTime, nullable=False, default=utc_now)


class SimulatorRun(Base):
    __tablename__ = "simulator_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)
    scenario_type = Column(String(48), nullable=False)
    product_id = Column(String(32), nullable=False)
    summary_json = Column(Text, nullable=False)


class IngestedEvent(Base):
    __tablename__ = "ingested_events"

    event_id = Column(String(64), primary_key=True)
    event_type = Column(String(32), nullable=False)
    product_id = Column(String(32), nullable=False)
    source = Column(String(48), nullable=False, default="event_api")
    event_timestamp = Column(DateTime, nullable=False)
    received_timestamp = Column(DateTime, nullable=False, default=utc_now)
    validation_status = Column(String(24), nullable=False, default="PASSED")
    data_status = Column(String(24), nullable=False, default="FRESH")
    rejection_reason = Column(Text, nullable=True)
    processing_ms = Column(Float, nullable=False, default=0.0)
    payload_json = Column(Text, nullable=True)

    __table_args__ = (
        Index("idx_ingested_product_type", "product_id", "event_type"),
        Index("idx_ingested_received", "received_timestamp"),
    )


class CustomerActivityMetric(Base):
    __tablename__ = "customer_activity_metrics"

    product_id = Column(String(32), ForeignKey("products.product_id"), primary_key=True)
    views_5m = Column(Integer, nullable=False, default=0)
    cart_adds_5m = Column(Integer, nullable=False, default=0)
    checkout_starts_5m = Column(Integer, nullable=False, default=0)
    purchases_5m = Column(Integer, nullable=False, default=0)
    removals_5m = Column(Integer, nullable=False, default=0)
    conversion_rate_pct = Column(Float, nullable=False, default=0.0)
    last_event_type = Column(String(32), nullable=False, default="product_viewed")
    source = Column(String(48), nullable=False, default="demo_storefront")
    updated_at = Column(DateTime, nullable=False, default=utc_now)


def create_db_engine(db_url: str | None = None):
    url = db_url or DATABASE_URL
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    eng = create_engine(url, connect_args=connect_args, future=True)
    if url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute("PRAGMA temp_store=MEMORY;")
            cursor.close()
    return eng


engine = create_db_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def init_db(custom_engine=None) -> None:
    """Create all relational tables if they do not exist."""
    target_engine = custom_engine or engine
    Base.metadata.create_all(bind=target_engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
