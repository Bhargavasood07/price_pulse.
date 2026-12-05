import React from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatINR, formatNumber } from "../api";

const chartTooltipStyle = {
  backgroundColor: "rgba(10, 15, 28, 0.96)",
  border: "1px solid rgba(56, 189, 248, 0.35)",
  borderRadius: "10px",
  fontSize: "12px",
  color: "#f8fafc",
  boxShadow: "0 10px 25px rgba(0, 0, 0, 0.4)",
};

export default function ForecastAndCompetitor({
  products,
  productDetail,
  modelMetrics,
  selectedId,
  onSelectProduct,
}) {
  const horizons = productDetail?.horizons || {};
  const validationSeries = modelMetrics?.validation_series || [];
  const leaderboard = modelMetrics?.leaderboard || [];
  const importances = modelMetrics?.feature_importances || [];
  const shapDrivers = productDetail?.optimization?.shap_drivers || [];
  const timeSeries = productDetail?.time_series || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
      {/* Product Switcher */}
      <div className="card" style={{ padding: "14px 18px" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "12px" }}>
          <div>
            <div className="card-title">Monotonic Demand Forecasting & Competitor Intelligence</div>
            <div className="card-subtitle">
              Conformalized quantile intervals (90% empirical coverage: {modelMetrics?.empirical_90_coverage_pct ?? 90}%) • Price-monotone trees
            </div>
          </div>
          <select
            className="select-input"
            value={selectedId}
            onChange={(e) => onSelectProduct(e.target.value)}
          >
            {products.map((p) => (
              <option key={p.product_id} value={p.product_id}>
                {p.product_id} — {p.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Multi-horizon forecast cards with Quantile/Conformal Uncertainty */}
      <div className="grid-3">
        {[
          { label: "Next 15-Min Forecast", key: "15", badge: "Short Horizon" },
          { label: "Next 30-Min Forecast", key: "30", badge: "Primary Interval" },
          { label: "Next 60-Min Forecast", key: "60", badge: "Extended Window" },
        ].map((h) => {
          const entry = horizons[h.key] ?? horizons[Number(h.key)] ?? {};
          const val = typeof entry === "object" ? entry.predicted ?? 0 : Number(entry);
          const low = typeof entry === "object" ? entry.low ?? val * 0.85 : val * 0.85;
          const high = typeof entry === "object" ? entry.high ?? val * 1.15 : val * 1.15;
          return (
            <div className="kpi-card" key={h.key}>
              <div className="kpi-label">
                <span>{h.label}</span>
                <span className="pill pill-cyan">{h.badge}</span>
              </div>
              <div className="kpi-value mono">{formatNumber(val, 1)} units</div>
              <div className="kpi-meta">
                90% CQR Range: <strong className="mono">{formatNumber(low, 1)} – {formatNumber(high, 1)} u</strong>
              </div>
            </div>
          );
        })}
      </div>

      {/* Actual vs Predicted & Competitor Price Movements */}
      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">Actual vs Predicted Demand (Chronological Holdout)</div>
              <div className="card-subtitle">Out-of-sample test validation across recent intervals</div>
            </div>
            <span className="pill pill-emerald">{modelMetrics?.best_model || "Monotonic ML"}</span>
          </div>
          <div style={{ width: "100%", height: 280 }}>
            <ResponsiveContainer>
              <LineChart data={validationSeries.slice(-36)}>
                <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                <XAxis
                  dataKey="timestamp"
                  tick={{ fill: "#94a3b8", fontSize: 10 }}
                  tickFormatter={(v, i) => {
                    const row = validationSeries.slice(-36)[i];
                    const hhmm = String(v).slice(11, 16);
                    return row?.product_id ? `${row.product_id} ${hhmm}` : hhmm;
                  }}
                />
                <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <Tooltip contentStyle={chartTooltipStyle} />
                <Legend />
                <Line
                  type="monotone"
                  dataKey="actual"
                  name="Actual Units"
                  stroke="#22d3ee"
                  strokeWidth={2.2}
                  dot={false}
                />
                <Line
                  type="monotone"
                  dataKey="predicted"
                  name="Predicted Units"
                  stroke="#a78bfa"
                  strokeWidth={2.2}
                  strokeDasharray="4 4"
                  dot={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">Competitor Intelligence — Price Movements</div>
              <div className="card-subtitle">
                Your price vs MarketLeader price ({productDetail?.product?.name || selectedId})
              </div>
            </div>
            <span className="pill pill-amber">
              Gap:{" "}
              {formatINR(
                (productDetail?.product?.current_price || 0) -
                  (productDetail?.product?.competitor_price || 0)
              )}
            </span>
          </div>
          <div style={{ width: "100%", height: 280 }}>
            <ResponsiveContainer>
              <AreaChart data={timeSeries}>
                <defs>
                  <linearGradient id="gradCyan" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#22d3ee" stopOpacity={0.28} />
                    <stop offset="95%" stopColor="#22d3ee" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="gradAmber" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#f59e0b" stopOpacity={0.22} />
                    <stop offset="95%" stopColor="#f59e0b" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                <XAxis dataKey="timestamp" tick={{ fill: "#94a3b8", fontSize: 10 }} />
                <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} domain={["auto", "auto"]} />
                <Tooltip contentStyle={chartTooltipStyle} />
                <Legend />
                <Area
                  type="monotone"
                  dataKey="price"
                  name="Your Price (₹)"
                  stroke="#22d3ee"
                  fill="url(#gradCyan)"
                  strokeWidth={2.2}
                />
                <Area
                  type="monotone"
                  dataKey="competitor_price"
                  name="Competitor Price (₹)"
                  stroke="#f59e0b"
                  fill="url(#gradAmber)"
                  strokeWidth={2.2}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Model Leaderboard & SHAP Drivers */}
      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">ML Model Benchmark (80/20 Chronological Split)</div>
              <div className="card-subtitle">
                Price-monotone LightGBM & XGBoost vs Ridge & Random Forest
              </div>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Algorithm</th>
                  <th>MAE</th>
                  <th>RMSE</th>
                  <th>MAPE</th>
                  <th>R²</th>
                </tr>
              </thead>
              <tbody>
                {leaderboard.map((row, idx) => (
                  <tr key={row.model_name}>
                    <td style={{ fontWeight: idx === 0 ? 700 : 500 }}>
                      {row.model_name}{" "}
                      {idx === 0 && <span className="pill pill-emerald">Winner</span>}{" "}
                      {row.monotonic && <span className="pill pill-cyan">Monotonic</span>}
                    </td>
                    <td className="mono">{row.mae}</td>
                    <td className="mono">{row.rmse}</td>
                    <td className="mono">{row.mape}%</td>
                    <td className="mono">{row.r2}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">Explainable AI (SHAP Local Drivers + Global Importance)</div>
              <div className="card-subtitle">
                Feature impact breakdown for {selectedId}
              </div>
            </div>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "14px" }}>
            <div>
              <div style={{ fontSize: "12px", fontWeight: 600, marginBottom: "8px", color: "var(--accent-cyan)" }}>
                Local TreeSHAP Attribution ({selectedId})
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                {shapDrivers.map((d) => (
                  <div
                    key={d.feature}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      padding: "7px 10px",
                      borderRadius: "8px",
                      background: "var(--bg-elevated)",
                      fontSize: "12px",
                    }}
                  >
                    <span>{d.feature}</span>
                    <span
                      className="mono"
                      style={{ color: d.impact >= 0 ? "#34d399" : "#fb7185", fontWeight: 600 }}
                    >
                      {d.impact >= 0 ? "+" : ""}
                      {d.impact}
                    </span>
                  </div>
                ))}
              </div>
            </div>
            <div style={{ width: "100%", height: 215 }}>
              <ResponsiveContainer>
                <BarChart data={importances.slice(0, 6)} layout="vertical" margin={{ left: 24 }}>
                  <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                  <XAxis type="number" tick={{ fill: "#94a3b8", fontSize: 10 }} />
                  <YAxis
                    type="category"
                    dataKey="feature"
                    width={95}
                    tick={{ fill: "#cbd5e1", fontSize: 10 }}
                  />
                  <Tooltip contentStyle={chartTooltipStyle} />
                  <Bar dataKey="importance" name="Importance" radius={[0, 6, 6, 0]}>
                    {importances.slice(0, 6).map((_, idx) => (
                      <Cell key={idx} fill={idx === 0 ? "#22d3ee" : "#3b82f6"} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>
      </div>

      {/* Full Competitor Positioning Table */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">Catalog Competitor Comparison</div>
            <div className="card-subtitle">Authorized market feed benchmark across all SKUs</div>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Product</th>
                <th>Your Price</th>
                <th>Competitor Price</th>
                <th>Price Gap</th>
                <th>Competitor Stock</th>
                <th>Recommended Action</th>
              </tr>
            </thead>
            <tbody>
              {products.map((p) => (
                <tr key={p.product_id}>
                  <td style={{ fontWeight: 600 }}>{p.name}</td>
                  <td className="mono">{formatINR(p.current_price)}</td>
                  <td className="mono">{formatINR(p.competitor_price)}</td>
                  <td className="mono">
                    <span className={`pill ${p.price_gap > 0 ? "pill-rose" : "pill-emerald"}`}>
                      {p.price_gap > 0 ? "+" : ""}
                      {formatINR(p.price_gap)}
                    </span>
                  </td>
                  <td>
                    <span className={`pill ${p.competitor_in_stock ? "pill-cyan" : "pill-amber"}`}>
                      {p.competitor_in_stock ? "In Stock" : "Out of Stock"}
                    </span>
                  </td>
                  <td className="mono" style={{ color: "var(--accent-cyan)", fontWeight: 600 }}>
                    Move to {formatINR(p.recommended_price)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
