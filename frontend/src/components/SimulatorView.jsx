import React, { useEffect, useState } from "react";
import { Info, RotateCcw, Sliders, Sparkles } from "lucide-react";
import {
  Area,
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
import { fetchJson, formatINR, formatNumber } from "../api";

const tooltipStyle = {
  backgroundColor: "var(--bg-surface-solid)",
  border: "1px solid var(--border-bright)",
  borderRadius: "10px",
  fontSize: "12px",
  color: "var(--text-primary)",
};

export default function SimulatorView({ products, selectedId, onSelectProduct }) {
  const activeProd = products.find((p) => p.product_id === selectedId) || products[0];

  const [simPrice, setSimPrice] = useState(activeProd?.current_price || 2000);
  const [simComp, setSimComp] = useState(activeProd?.competitor_price || 1850);
  const [simInv, setSimInv] = useState(activeProd?.available_inventory || 180);
  const [simTemp, setSimTemp] = useState(26);
  const [simHoliday, setSimHoliday] = useState(0);
  const [simResult, setSimResult] = useState(null);
  const [scenDemandMult, setScenDemandMult] = useState(1.4);
  const [scenDelayDays, setScenDelayDays] = useState(5);
  const [scenCompDrop, setScenCompDrop] = useState(10);
  const [scenCompare, setScenCompare] = useState(null);

  const resetToBaseline = () => {
    if (!activeProd) return;
    setSimPrice(activeProd.current_price);
    setSimComp(activeProd.competitor_price);
    setSimInv(activeProd.available_inventory);
    setSimTemp(26);
    setSimHoliday(0);
  };

  useEffect(() => {
    resetToBaseline();
  }, [selectedId]);

  useEffect(() => {
    if (!activeProd) return;
    const timer = setTimeout(async () => {
      try {
        const res = await fetchJson("/optimize", {
          method: "POST",
          body: JSON.stringify({
            product_id: activeProd.product_id,
            price: Number(simPrice),
            competitor_price: Number(simComp),
            inventory: Number(simInv),
            temperature: Number(simTemp),
            holiday: Number(simHoliday),
          }),
        });
        setSimResult(res);
      } catch {
        // ignore transient error
      }
    }, 55);
    return () => clearTimeout(timer);
  }, [activeProd?.product_id, simPrice, simComp, simInv, simTemp, simHoliday]);

  const runScenarioCompare = async () => {
    if (!activeProd) return;
    try {
      const res = await fetchJson("/simulator/compare", {
        method: "POST",
        body: JSON.stringify({
          product_id: activeProd.product_id,
          scenario_name: `Demand ×${scenDemandMult}, Lead Time ${scenDelayDays}d, Comp -${scenCompDrop}%`,
          demand_multiplier: Number(scenDemandMult),
          lead_time_days: Number(scenDelayDays),
          competitor_drop_pct: Number(scenCompDrop),
        }),
      });
      setScenCompare(res);
    } catch {
      // ignore transient error
    }
  };

  useEffect(() => {
    runScenarioCompare();
  }, [activeProd?.product_id]);

  const priceCurve = simResult?.price_curve || [];
  const nearestMarkerPrice = priceCurve.length
    ? priceCurve.reduce(
        (best, pt) => (Math.abs(pt.price - simPrice) < Math.abs(best.price - simPrice) ? pt : best),
        priceCurve[0]
      ).price
    : simPrice;

  const handleChartClick = (chartState) => {
    if (chartState && chartState.activeLabel !== undefined) {
      const clickedPrice = Number(chartState.activeLabel);
      if (Number.isFinite(clickedPrice) && clickedPrice > 0) {
        setSimPrice(Math.round(clickedPrice));
      }
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
      <div className="synthetic-banner">
        <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
          <Info size={16} color="var(--accent-cyan)" />
          <span>
            <strong>Simulation Sandbox Notice:</strong> Interactive forecasts below are counterfactual estimates driven by synthetic/historical elasticity assumptions — never present simulated uplift as guaranteed live store profit.
          </span>
        </div>
        <select className="select-input" value={selectedId} onChange={(e) => onSelectProduct(e.target.value)}>
          {products.map((p) => (
            <option key={p.product_id} value={p.product_id}>
              {p.product_id} — {p.name}
            </option>
          ))}
        </select>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">Interactive Profit & Uncertainty Curve (Click Chart to Move Marker)</div>
              <div className="card-subtitle">
                Cyan line = your candidate price ({formatINR(simPrice)}) • Hover for exact p10–p90 demand
              </div>
            </div>
            {simResult?.optimal_recommended_price && (
              <span className="pill pill-emerald">Optimal: {formatINR(simResult.optimal_recommended_price)}</span>
            )}
          </div>
          <div style={{ width: "100%", height: 320, cursor: "crosshair" }}>
            <ResponsiveContainer>
              <ComposedChart data={priceCurve} onClick={handleChartClick} onMouseMove={(s) => s?.isTooltipActive && s?.activePayload && false}>
                <CartesianGrid stroke="var(--chart-grid)" strokeDasharray="3 3" />
                <XAxis dataKey="price" tick={{ fill: "var(--text-secondary)", fontSize: 11 }} tickFormatter={(v) => `₹${v}`} />
                <YAxis yAxisId="left" tick={{ fill: "var(--text-secondary)", fontSize: 11 }} />
                <YAxis yAxisId="right" orientation="right" tick={{ fill: "var(--text-secondary)", fontSize: 11 }} />
                <Tooltip
                  contentStyle={tooltipStyle}
                  formatter={(value, name, item) => {
                    if (name === "Predicted Demand (u)") {
                      return [`${value} u (p10–p90: ${item.payload.pred_low}–${item.payload.pred_high})`, name];
                    }
                    return [name.includes("Profit") || name.includes("Revenue") ? formatINR(value) : value, name];
                  }}
                />
                <Legend />
                <ReferenceLine yAxisId="left" x={nearestMarkerPrice} stroke="#22d3ee" strokeWidth={2} />
                <Area yAxisId="right" type="monotone" dataKey="pred_high" name="Demand p90" stroke="none" fill="rgba(245,158,11,0.12)" />
                <Line yAxisId="left" type="monotone" dataKey="expected_profit" name="Expected Profit (₹)" stroke="#10b981" strokeWidth={2.5} dot={false} />
                <Line yAxisId="left" type="monotone" dataKey="expected_revenue" name="Expected Revenue (₹)" stroke="#3b82f6" strokeWidth={2} dot={false} />
                <Line yAxisId="right" type="monotone" dataKey="predicted_demand" name="Predicted Demand (u)" stroke="#f59e0b" strokeWidth={2} dot={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <Sliders size={16} color="var(--accent-cyan)" />
              <div>
                <div className="card-title">Scenario Controls</div>
                <div className="card-subtitle">Adjust levers or click any point on the profit curve</div>
              </div>
            </div>
            <div style={{ display: "flex", gap: "6px" }}>
              <button className="btn" onClick={resetToBaseline}>
                <RotateCcw size={12} /> Reset to baseline
              </button>
              {simResult?.optimal_recommended_price && (
                <button className="btn btn-primary" onClick={() => setSimPrice(simResult.optimal_recommended_price)}>
                  <Sparkles size={12} /> Snap Optimal
                </button>
              )}
            </div>
          </div>

          {activeProd && (
            <>
              <div className="slider-group">
                <div className="slider-label">
                  <span>Price Marker (MRP Ceiling: {formatINR(activeProd.mrp)})</span>
                  <span className="mono" style={{ color: "var(--accent-cyan)", fontWeight: 700 }}>{formatINR(simPrice)}</span>
                </div>
                <input
                  className="range-input"
                  type="range"
                  min={activeProd.min_price}
                  max={activeProd.mrp || activeProd.max_price}
                  step={10}
                  value={simPrice}
                  onChange={(e) => setSimPrice(Number(e.target.value))}
                />
              </div>

              <div className="slider-group">
                <div className="slider-label">
                  <span>Competitor Price</span>
                  <span className="mono">{formatINR(simComp)}</span>
                </div>
                <input
                  className="range-input"
                  type="range"
                  min={Math.round(activeProd.min_price * 0.85)}
                  max={Math.round((activeProd.mrp || activeProd.max_price) * 1.05)}
                  step={10}
                  value={simComp}
                  onChange={(e) => setSimComp(Number(e.target.value))}
                />
              </div>

              <div className="slider-group">
                <div className="slider-label">
                  <span>Available Stock</span>
                  <span className="mono">{simInv} units</span>
                </div>
                <input className="range-input" type="range" min={5} max={350} step={5} value={simInv} onChange={(e) => setSimInv(Number(e.target.value))} />
              </div>

              <div style={{ display: "flex", gap: "16px", alignItems: "center" }}>
                <div className="slider-group" style={{ flex: 1 }}>
                  <div className="slider-label">
                    <span>Temperature</span>
                    <span className="mono">{simTemp}°C</span>
                  </div>
                  <input className="range-input" type="range" min={12} max={42} step={1} value={simTemp} onChange={(e) => setSimTemp(Number(e.target.value))} />
                </div>
                <label style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "12.5px", cursor: "pointer" }}>
                  <input type="checkbox" checked={simHoliday === 1} onChange={(e) => setSimHoliday(e.target.checked ? 1 : 0)} />
                  Festival ON / OFF
                </label>
              </div>

              {simResult && (
                <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: "10px" }}>
                  <div className="explain-box">
                    <div style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>Forecast (p10–p90)</div>
                    <div className="mono" style={{ fontSize: "14px", fontWeight: 700, color: "var(--text-primary)" }}>
                      {formatNumber(simResult.predicted_demand, 1)} u
                    </div>
                    <div style={{ fontSize: "10px", color: "var(--text-muted)" }}>
                      [{formatNumber(simResult.pred_low, 0)}–{formatNumber(simResult.pred_high, 0)}]
                    </div>
                  </div>
                  <div className="explain-box">
                    <div style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>Expected Profit</div>
                    <div className="mono" style={{ fontSize: "14px", fontWeight: 700, color: "var(--accent-emerald)" }}>
                      {formatINR(simResult.expected_profit)}
                    </div>
                  </div>
                  <div className="explain-box">
                    <div style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>Gross Margin</div>
                    <div className="mono" style={{ fontSize: "14px", fontWeight: 700, color: "var(--accent-cyan)" }}>
                      {simResult.gross_margin_pct}%
                    </div>
                  </div>
                  <div className="explain-box">
                    <div style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>Stockout Risk</div>
                    <div
                      className="mono"
                      style={{
                        fontSize: "14px",
                        fontWeight: 700,
                        color: simResult.stockout_risk_pct > 25 ? "var(--accent-rose)" : "var(--accent-emerald)",
                      }}
                    >
                      {simResult.stockout_risk_pct}%
                    </div>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Scenario Compare vs Baseline */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">Scenario Compare vs Baseline (Inventory & Supply Stress Test)</div>
            <div className="card-subtitle">
              Test e.g. &quot;Diwali +40% demand, supplier delay 5 days&quot; against current baseline
            </div>
          </div>
          <button className="btn btn-primary" onClick={runScenarioCompare}>
            Compare Scenario
          </button>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: "12px", marginBottom: "14px" }}>
          <div className="explain-box">
            <label style={{ fontSize: "11px", display: "block", marginBottom: "4px" }}>Demand Multiplier (e.g. 1.4 = +40%)</label>
            <input className="number-input mono" style={{ width: "100%" }} type="number" step="0.1" min="0.5" max="3.5" value={scenDemandMult} onChange={(e) => setScenDemandMult(e.target.value)} />
          </div>
          <div className="explain-box">
            <label style={{ fontSize: "11px", display: "block", marginBottom: "4px" }}>Supplier Lead Time / Delay (days)</label>
            <input className="number-input mono" style={{ width: "100%" }} type="number" step="0.5" min="0.5" max="30" value={scenDelayDays} onChange={(e) => setScenDelayDays(e.target.value)} />
          </div>
          <div className="explain-box">
            <label style={{ fontSize: "11px", display: "block", marginBottom: "4px" }}>Competitor Drop (%)</label>
            <input className="number-input mono" style={{ width: "100%" }} type="number" step="1" min="0" max="40" value={scenCompDrop} onChange={(e) => setScenCompDrop(e.target.value)} />
          </div>
        </div>

        {scenCompare && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Metric</th>
                  <th>Current Baseline</th>
                  <th>{scenCompare.scenario_name}</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>Forecast Daily Demand</td>
                  <td className="mono">{scenCompare.baseline.daily_demand} u/d</td>
                  <td className="mono" style={{ color: "var(--accent-amber)", fontWeight: 700 }}>{scenCompare.scenario.daily_demand} u/d</td>
                </tr>
                <tr>
                  <td>Days of Cover</td>
                  <td className="mono">{scenCompare.baseline.days_of_cover} d</td>
                  <td className="mono" style={{ color: "var(--accent-rose)", fontWeight: 700 }}>{scenCompare.scenario.days_of_cover} d</td>
                </tr>
                <tr>
                  <td>Safety Stock / Reorder Point</td>
                  <td className="mono">{scenCompare.baseline.safety_stock} u / {scenCompare.baseline.reorder_point} u</td>
                  <td className="mono">{scenCompare.scenario.safety_stock} u / {scenCompare.scenario.reorder_point} u</td>
                </tr>
                <tr>
                  <td>Recommended Reorder Qty</td>
                  <td className="mono">{scenCompare.baseline.reorder_qty} u</td>
                  <td className="mono" style={{ color: "var(--accent-cyan)", fontWeight: 700 }}>{scenCompare.scenario.reorder_qty} u</td>
                </tr>
                <tr>
                  <td>Competitor Price</td>
                  <td className="mono">{formatINR(scenCompare.baseline.competitor_price)}</td>
                  <td className="mono">{formatINR(scenCompare.scenario.competitor_price)}</td>
                </tr>
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
