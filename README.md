# PricePulse AI — Real-Time Dynamic Pricing & Causal Demand Intelligence Engine

An industry-style **E-Commerce Dynamic Pricing & Causal Demand Elasticity Platform** built with **Monotonic LightGBM/XGBoost**, **Conformalized Quantile Regression (CQR)**, **Cross-Fitted Double Machine Learning (DML)**, **Thompson Sampling Multi-Armed Bandit**, **FastAPI + WebSockets**, **SQLite / PostgreSQL**, and a glassmorphic **React Pricing Intelligence Center**.

## Architecture

```mermaid
flowchart LR
  A["Data Backbone (M5 / UCI / Planted-Truth Sim) + Open-Meteo Weather"] --> B["Cleaning & Leakage-Free Features (Category Index, Indian Calendar, Shift-1 Lags)"]
  B --> C["Monotonic LightGBM + Conformal Quantiles (10th/90th)"]
  B --> D["Cross-Fitted Double ML (Causal Elasticity) vs OLS Baseline"]
  C --> E["Single-Model Counterfactual Price-Sweep Optimizer (MRP, GST, Cooldown Guardrails)"]
  D --> E
  E --> F["Human Approval Queue, Kill Switch & Pricing Analyst Explainer"]
  F --> G["React + WebSocket Live Dashboard & Multi-Run Market Simulator"]
```

## Key Technical Upgrades

1. **Unified Monotonic Demand + Counterfactual Price Sweep**:
   - Price features (`current_price`, `price_difference`, `price_ratio`, `category_price_rel`) carry strict `-1` monotone constraints in LightGBM and XGBoost so predicted demand never rises when price increases.
   - Optimization evaluates a single vectorized counterfactual curve from the trained model instead of blending contradictory external power-law formulas.
2. **Uncertainty Quantification & Risk-Aware Pricing**:
   - Trains monotone quantile regressors ($\alpha=0.10, 0.90$) calibrated via Conformalized Quantile Regression (CQR) to output `predicted_demand` with a 90% interval (`[pred_low, pred_high]`).
3. **Causal Double Machine Learning (DML) & Planted-Truth Recovery**:
   - 5-fold cross-fitted Robinson's DML residualizes both $\ln(Q)$ and $\ln(P)$ against confounders (competitor price, holiday, payday, temperature, inventory, views, hour cycles) and verifies recovery against the market simulator's planted true elasticities.
4. **Indian E-Commerce Market Realism & Governance**:
   - Hard **MRP ceiling** (cannot recommend or apply above MRP), **18% GST-inclusive** margin calculations, Indian festival tags (`Diwali Mega Sale`, `Big Billion Days`, `End-of-Season Sale`), payday windows, COD vs prepaid share, max daily price-change cooldown (`max_daily_changes = 2`), human approval audit trail, and a global **Kill Switch**.
5. **Multi-Run Market Simulator & Business KPIs**:
   - Benchmarks **Fixed Price**, **Rule-Based (-2%)**, **Thompson Sampling Bandit**, and **Monotonic ML Price-Sweep** over 12 Monte Carlo runs with 95% profit confidence intervals, gross margin %, sell-through rate %, stockout rate %, revenue per visitor, and per-SKU sweep latency (ms).
6. **Deterministic Pricing Analyst Explainer**:
   - Translates TreeSHAP attributions, CQR uncertainty bounds, DML elasticity, and MRP guardrails into plain-English explanations without letting an LLM decide prices.

## Real Data Backbone Support

Place either dataset in `data/raw/` before first startup (`src/data_ingestion/real_data_loader.py`):
- `data/raw/m5_sales.csv` (M5 Forecasting columns: `date`, `item_id`, `sell_price`, `sales`)
- `data/raw/online_retail.csv` (UCI Online Retail columns: `InvoiceDate`, `StockCode`, `UnitPrice`, `Quantity`)

When neither file is present, PricePulse AI runs its **Planted-Truth Market Simulator** (`data_source='synthetic'`) so you can test elasticity recovery and multi-strategy uplift honestly.

## Quick Start

```powershell
# Integrated one-command launcher (rebuilds React + starts FastAPI on port 8000)
.\start.ps1
```

Or run manually:
```powershell
.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```
Open **http://localhost:8000** (Dashboard) and **http://localhost:8000/docs** (Swagger API).

### Run Automated Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

### Docker Compose (PostgreSQL + FastAPI + React)
```powershell
docker compose up --build
```

## Honest Limitations & Scope

- **Simulated Market Signals**: Competitor prices, live web traffic, and event ticks are simulated because real retailers do not publish live competitor feeds or stock APIs. Synthetic rows are explicitly labeled `synthetic` / `live_sim`.
- **Counterfactual Assumptions**: Multi-run strategy uplift depends on the simulator's structural elasticity assumptions; real-world deployment requires randomized price experiments (A/B tests) to confirm uplift.
- **No Unattended Repricing**: The initial system requires human-in-the-loop approval and enforces a global Kill Switch before any price change takes effect.
