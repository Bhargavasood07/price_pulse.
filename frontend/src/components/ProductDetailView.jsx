import React, { useEffect, useState } from "react";
import { Activity, ArrowLeft, Download, Flame, Package, Printer, TrendingDown } from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { exportRowsToCsv, fetchJson, formatINR, formatNumber } from "../api";

const tooltipStyle = {
  backgroundColor: "var(--bg-surface-solid)",
  border: "1px solid var(--border-bright)",
  borderRadius: "10px",
  fontSize: "12px",
  color: "var(--text-primary)",
};

export default function ProductDetailView({
  products,
  productDetail,
  selectedId,
  onSelectProduct,
  onBackOverview,
  onRefresh,
  onToast,
}) {
  const [busyEvent, setBusyEvent] = useState(false);
  const [stockForecast, setStockForecast] = useState(null);

  useEffect(() => {
    fetchJson(`/products/${selectedId}/stock-forecast?horizon_days=10`)
      .then(setStockForecast)
      .catch(() => {});
  }, [selectedId, productDetail?.product?.available_inventory]);

  const prod = productDetail?.product;
  const horizons = productDetail?.horizons || {};
  const opt = productDetail?.optimization || {};
  const elast = productDetail?.elasticity || {};
  const dml = productDetail?.causal_dml || {};
  const timeSeries = productDetail?.time_series || [];
  const priceCurve = opt.price_curve || [];
  const stockSummary = stockForecast?.summary;

  const sendEvent = async (path, payload, label) => {
    setBusyEvent(true);
    try {
      await fetchJson(path, { method: "POST", body: JSON.stringify(payload) });
      await onRefresh();
      const sf = await fetchJson(`/products/${selectedId}/stock-forecast?horizon_days=10`);
      setStockForecast(sf);
      onToast(label);
    } catch (err) {
      onToast(`Event error: ${err.message}`);
    } finally {
      setBusyEvent(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
      <div className="card" style={{ padding: "14px 18px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "12px" }}>
          <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
            <button className="btn" onClick={onBackOverview}>
              <ArrowLeft size={14} /> Overview
            </button>
            <div>
              <div className="card-title">{prod?.name || selectedId}</div>
              <div className="card-subtitle">
                MRP {formatINR(prod?.mrp)} • Stock {prod?.available_inventory} u •{" "}
                {stockSummary ? `${stockSummary.days_of_cover}d cover (${stockSummary.abc_xyz})` : ""} • Causal Elasticity{" "}
                <strong className="mono">{dml?.causal_elasticity ?? elast?.elasticity ?? "—"}</strong>
              </div>
            </div>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
            <select className="select-input" value={selectedId} onChange={(e) => onSelectProduct(e.target.value)}>
              {products.map((p) => (
                <option key={p.product_id} value={p.product_id}>
                  {p.product_id} — {p.name}
                </option>
              ))}
            </select>
            <button
              className="btn btn-rose"
              disabled={busyEvent}
              onClick={() =>
                sendEvent(
                  "/events/competitor",
                  { product_id: selectedId, competitor_price: Math.round((prod?.competitor_price || 1800) * 0.9) },
                  `Competitor drop event ingested for ${selectedId}`
                )
              }
            >
              <TrendingDown size={13} /> Comp Drop (-10%)
            </button>
            <button
              className="btn btn-amber"
              disabled={busyEvent}
              onClick={() =>
                sendEvent(
                  "/events/inventory",
                  { product_id: selectedId, available_units: 24, restock_eta_hours: 48 },
                  `Low inventory event ingested for ${selectedId}`
                )
              }
            >
              <Package size={13} /> Low Stock (24u)
            </button>
            <button
              className="btn btn-primary"
              disabled={busyEvent}
              onClick={() =>
                sendEvent(
                  "/events/sale",
                  { product_id: selectedId, units_sold: 38, views: 520, cart_additions: 75 },
                  `High-volume sale event ingested for ${selectedId}`
                )
              }
            >
              <Flame size={13} /> Sale Burst
            </button>
            <button className="btn" onClick={() => exportRowsToCsv(`${selectedId}_history.csv`, timeSeries)} disabled={timeSeries.length === 0}>
              <Download size={13} /> CSV
            </button>
            <button className="btn" onClick={() => window.print()}>
              <Printer size={13} /> PDF
            </button>
          </div>
        </div>
      </div>

      {/* Multi-Horizon Forecast (p10 / p50 / p90) + Stockout Window */}
      <div className="grid-3">
        {[
          { label: "15-Min Forecast", key: "15" },
          { label: "30-Min Forecast", key: "30" },
          { label: "60-Min Forecast", key: "60" },
        ].map((h) => {
          const entry = horizons[h.key] ?? horizons[Number(h.key)] ?? {};
          const p50 = entry.predicted ?? 0;
          const p10 = entry.low ?? p50 * 0.85;
          const p90 = entry.high ?? p50 * 1.15;
          return (
            <div className="kpi-card" key={h.key}>
              <div className="kpi-label">
                <span>{h.label}</span>
                <span className="pill pill-cyan">p10 / p50 / p90</span>
              </div>
              <div className="kpi-value mono">{formatNumber(p50, 1)} units</div>
              <div className="kpi-meta">
                80% CQR Range: <strong className="mono">{formatNumber(p10, 1)} – {formatNumber(p90, 1)} u</strong>
              </div>
            </div>
          );
        })}
      </div>

      {/* Projected Inventory Curve (p10/p50/p90) & Unified Cause-Effect Timeline */}
      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">Projected Stock Depletion & Stockout Window</div>
              <div className="card-subtitle">
                Stockout range: Earliest <strong>{stockForecast?.stockout_window?.earliest || "—"}</strong> • Expected{" "}
                <strong>{stockForecast?.stockout_window?.expected || "—"}</strong> • Latest{" "}
                <strong>{stockForecast?.stockout_window?.latest || "—"}</strong>
              </div>
            </div>
            {stockSummary && (
              <span className="pill pill-amber">
                Reorder {stockSummary.reorder_qty}u by {stockSummary.reorder_by_date}
              </span>
            )}
          </div>
          <div style={{ width: "100%", height: 270 }}>
            <ResponsiveContainer>
              <ComposedChart data={stockForecast?.curve || []}>
                <CartesianGrid stroke="var(--chart-grid)" strokeDasharray="3 3" />
                <XAxis dataKey="date" tick={{ fill: "var(--text-secondary)", fontSize: 10.5 }} />
                <YAxis tick={{ fill: "var(--text-secondary)", fontSize: 11 }} />
                <Tooltip contentStyle={tooltipStyle} />
                <Legend />
                {stockSummary && (
                  <ReferenceLine y={stockSummary.reorder_point} stroke="#f43f5e" strokeDasharray="3 3" label={{ value: "ROP", fill: "#fb7185", fontSize: 10 }} />
                )}
                <Area type="monotone" dataKey="stock_high" name="Stock Upper (p90)" stroke="none" fill="rgba(34,211,238,0.12)" />
                <Line type="monotone" dataKey="stock_p50" name="Projected Stock (p50)" stroke="#22d3ee" strokeWidth={2.5} dot={false} />
                <Line type="monotone" dataKey="stock_low" name="Downside Stock (p10)" stroke="#f59e0b" strokeWidth={1.8} strokeDasharray="4 4" dot={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">Counterfactual Elasticity & Profit Curve</div>
              <div className="card-subtitle">Single-model monotone sweep with p10–p90 demand band</div>
            </div>
            <span className="pill pill-emerald">Best: {formatINR(opt.recommended_price)}</span>
          </div>
          <div style={{ width: "100%", height: 270 }}>
            <ResponsiveContainer>
              <ComposedChart data={priceCurve}>
                <CartesianGrid stroke="var(--chart-grid)" strokeDasharray="3 3" />
                <XAxis dataKey="price" tick={{ fill: "var(--text-secondary)", fontSize: 10 }} tickFormatter={(v) => `₹${v}`} />
                <YAxis yAxisId="left" tick={{ fill: "var(--text-secondary)", fontSize: 11 }} />
                <YAxis yAxisId="right" orientation="right" tick={{ fill: "var(--text-secondary)", fontSize: 11 }} />
                <Tooltip
                  contentStyle={tooltipStyle}
                  formatter={(value, name, item) => {
                    if (name === "Demand (u)") {
                      return [`${value} u (p10–p90: ${item.payload.pred_low}–${item.payload.pred_high})`, name];
                    }
                    return [name.includes("Profit") ? formatINR(value) : value, name];
                  }}
                />
                <Legend />
                <Area yAxisId="right" type="monotone" dataKey="pred_high" name="Demand p90" stroke="none" fill="rgba(245,158,11,0.12)" />
                <Line yAxisId="left" type="monotone" dataKey="expected_profit" name="Expected Profit (₹)" stroke="#10b981" strokeWidth={2.5} dot={false} />
                <Line yAxisId="right" type="monotone" dataKey="predicted_demand" name="Demand (u)" stroke="#f59e0b" strokeWidth={2} dot={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Unified Sales, Price, Stock & Competitor Timeline */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">Unified Drill-Down: Sales, Price, Inventory & Competitor Timeline</div>
            <div className="card-subtitle">Inspect cause and effect across recent intervals (data: synthetic sim + events)</div>
          </div>
          <span className="pill pill-cyan">
            <Activity size={12} /> {timeSeries.length} Intervals
          </span>
        </div>
        <div style={{ width: "100%", height: 265 }}>
          <ResponsiveContainer>
            <ComposedChart data={timeSeries}>
              <CartesianGrid stroke="var(--chart-grid)" strokeDasharray="3 3" />
              <XAxis dataKey="timestamp" tick={{ fill: "var(--text-secondary)", fontSize: 10 }} />
              <YAxis yAxisId="price" tick={{ fill: "var(--text-secondary)", fontSize: 11 }} domain={["auto", "auto"]} />
              <YAxis yAxisId="qty" orientation="right" tick={{ fill: "var(--text-secondary)", fontSize: 11 }} />
              <Tooltip contentStyle={tooltipStyle} />
              <Legend />
              <Line yAxisId="price" type="monotone" dataKey="price" name="Your Price (₹)" stroke="#22d3ee" strokeWidth={2.2} dot={false} />
              <Line yAxisId="price" type="monotone" dataKey="competitor_price" name="Competitor (₹)" stroke="#f59e0b" strokeWidth={2} dot={false} />
              <Line yAxisId="qty" type="monotone" dataKey="units_sold" name="Units Sold" stroke="#10b981" strokeWidth={2} dot={false} />
              <Line yAxisId="qty" type="monotone" dataKey="inventory" name="Inventory (u)" stroke="#8b5cf6" strokeWidth={1.8} strokeDasharray="4 4" dot={false} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}
