import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  Bot,
  CheckCircle2,
  Send,
  ShieldAlert,
  Sliders,
  Sparkles,
} from "lucide-react";
import {
  Area,
  Bar,
  BarChart,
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

const chartTooltipStyle = {
  backgroundColor: "rgba(10, 15, 28, 0.96)",
  border: "1px solid rgba(56, 189, 248, 0.35)",
  borderRadius: "10px",
  fontSize: "12px",
  color: "#f8fafc",
  boxShadow: "0 10px 25px rgba(0, 0, 0, 0.4)",
};

export default function ElasticityAndOptimizer({
  products,
  productDetail,
  elasticityData,
  monitoring,
  history,
  selectedId,
  onSelectProduct,
}) {
  const activeProd = products.find((p) => p.product_id === selectedId) || products[0];

  const [simPrice, setSimPrice] = useState(activeProd?.current_price || 2000);
  const [simComp, setSimComp] = useState(activeProd?.competitor_price || 1850);
  const [simInv, setSimInv] = useState(activeProd?.available_inventory || 180);
  const [simTemp, setSimTemp] = useState(26);
  const [simHoliday, setSimHoliday] = useState(0);
  const [simResult, setSimResult] = useState(null);

  const [analystQuestion, setAnalystQuestion] = useState(
    "Why did the model recommend this price?"
  );
  const [analystAnswer, setAnalystAnswer] = useState(null);
  const [askingAnalyst, setAskingAnalyst] = useState(false);

  useEffect(() => {
    if (activeProd) {
      setSimPrice(activeProd.current_price);
      setSimComp(activeProd.competitor_price);
      setSimInv(activeProd.available_inventory);
    }
  }, [selectedId]);

  useEffect(() => {
    if (!activeProd) return;
    const timer = setTimeout(async () => {
      try {
        const res = await fetchJson("/api/simulate/what-if", {
          method: "POST",
          body: JSON.stringify({
            product_id: activeProd.product_id,
            candidate_price: Number(simPrice),
            competitor_price: Number(simComp),
            inventory: Number(simInv),
            temperature: Number(simTemp),
            holiday: Number(simHoliday),
            discount: 0,
          }),
        });
        setSimResult(res);
      } catch {
        // ignore transient error
      }
    }, 150);
    return () => clearTimeout(timer);
  }, [activeProd?.product_id, simPrice, simComp, simInv, simTemp, simHoliday]);

  const askAnalyst = async (customQ = null) => {
    const q = (customQ ?? analystQuestion).trim();
    if (!q) return;
    if (customQ) setAnalystQuestion(customQ);
    setAskingAnalyst(true);
    try {
      const res = await fetchJson("/api/analyst/ask", {
        method: "POST",
        body: JSON.stringify({ product_id: selectedId, question: q }),
      });
      setAnalystAnswer(res);
    } finally {
      setAskingAnalyst(false);
    }
  };

  useEffect(() => {
    askAnalyst("Why did the model recommend this price?");
  }, [selectedId]);

  const priceCurve = simResult?.price_curve || productDetail?.optimization?.price_curve || [];
  const dmlProducts = Object.values(
    monitoring?.causal_dml?.products || elasticityData?.causal_dml?.products || {}
  );
  const spikes = monitoring?.demand_spikes || [];
  const drift = monitoring?.model_drift || {};
  const benchmark = monitoring?.strategy_benchmark || [];
  const simMeta = monitoring?.simulation_meta || {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
      {/* Header selector */}
      <div className="card" style={{ padding: "14px 18px" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "12px" }}>
          <div>
            <div className="card-title">Counterfactual Price Sweep, Causal DML Recovery & Pricing Analyst</div>
            <div className="card-subtitle">
              Single-model monotone counterfactual curve • Cross-fitted Double ML vs Planted Truth • Multi-run strategy CIs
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

      {/* E. Single-Model Counterfactual Price-Sweep Curve & What-If Simulator */}
      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">Monotonic Counterfactual Price-Sweep Curve</div>
              <div className="card-subtitle">
                Single-model profit & demand curve with 90% uncertainty band ({selectedId})
              </div>
            </div>
            {simResult && (
              <span className="pill pill-cyan">
                Optimal: {formatINR(simResult.optimal_recommended_price)}
              </span>
            )}
          </div>
          <div style={{ width: "100%", height: 295 }}>
            <ResponsiveContainer>
              <ComposedChart data={priceCurve}>
                <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                <XAxis
                  dataKey="price"
                  tick={{ fill: "#94a3b8", fontSize: 11 }}
                  tickFormatter={(v) => `₹${v}`}
                />
                <YAxis yAxisId="left" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <YAxis yAxisId="right" orientation="right" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <Tooltip contentStyle={chartTooltipStyle} />
                <Legend />
                {simResult?.optimal_recommended_price && (
                  <ReferenceLine
                    yAxisId="left"
                    x={priceCurve.reduce(
                      (best, pt) =>
                        Math.abs(pt.price - simResult.optimal_recommended_price) <
                        Math.abs(best.price - simResult.optimal_recommended_price)
                          ? pt
                          : best,
                      priceCurve[0] || { price: simResult.optimal_recommended_price }
                    ).price}
                    stroke="#22d3ee"
                    strokeDasharray="3 3"
                  />
                )}
                <Area
                  yAxisId="right"
                  type="monotone"
                  dataKey="pred_high"
                  name="Demand 90% Upper"
                  stroke="none"
                  fill="rgba(245,158,11,0.12)"
                />
                <Line
                  yAxisId="left"
                  type="monotone"
                  dataKey="expected_profit"
                  name="Expected Profit (₹)"
                  stroke="#10b981"
                  strokeWidth={2.5}
                  dot={false}
                />
                <Line
                  yAxisId="left"
                  type="monotone"
                  dataKey="expected_revenue"
                  name="Expected Revenue (₹)"
                  stroke="#3b82f6"
                  strokeWidth={2}
                  dot={false}
                />
                <Line
                  yAxisId="right"
                  type="monotone"
                  dataKey="predicted_demand"
                  name="Predicted Demand (u)"
                  stroke="#f59e0b"
                  strokeWidth={2}
                  strokeDasharray="4 4"
                  dot={false}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Interactive What-If Simulator */}
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <Sliders size={16} color="#22d3ee" />
              <div>
                <div className="card-title">Interactive What-If Simulator</div>
                <div className="card-subtitle">Test price, competitor drops & stock levels live</div>
              </div>
            </div>
            {simResult?.optimal_recommended_price && (
              <button
                className="btn btn-primary"
                style={{ padding: "5px 10px", fontSize: "11.5px" }}
                onClick={() => setSimPrice(simResult.optimal_recommended_price)}
              >
                <Sparkles size={12} /> Snap to Optimal ({formatINR(simResult.optimal_recommended_price)})
              </button>
            )}
          </div>

          {activeProd && (
            <>
              <div className="slider-group">
                <div className="slider-label">
                  <span>Candidate Selling Price (MRP Cap: {formatINR(activeProd.mrp)})</span>
                  <span className="mono" style={{ color: "var(--accent-cyan)", fontWeight: 700 }}>
                    {formatINR(simPrice)}
                  </span>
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
                  <span>Available Inventory</span>
                  <span className="mono">{simInv} units</span>
                </div>
                <input
                  className="range-input"
                  type="range"
                  min={5}
                  max={350}
                  step={5}
                  value={simInv}
                  onChange={(e) => setSimInv(Number(e.target.value))}
                />
              </div>

              <div style={{ display: "flex", gap: "16px", alignItems: "center" }}>
                <div className="slider-group" style={{ flex: 1 }}>
                  <div className="slider-label">
                    <span>Temperature</span>
                    <span className="mono">{simTemp}°C</span>
                  </div>
                  <input
                    className="range-input"
                    type="range"
                    min={12}
                    max={42}
                    step={1}
                    value={simTemp}
                    onChange={(e) => setSimTemp(Number(e.target.value))}
                  />
                </div>
                <label style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "12.5px", cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    checked={simHoliday === 1}
                    onChange={(e) => setSimHoliday(e.target.checked ? 1 : 0)}
                  />
                  Diwali / BBD Festival Surge
                </label>
              </div>

              {simResult && (
                <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: "10px" }}>
                  <div className="explain-box">
                    <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>Sim Demand (90% CI)</div>
                    <div className="mono" style={{ fontSize: "15px", fontWeight: 700, color: "#fff" }}>
                      {formatNumber(simResult.predicted_demand, 1)} u{" "}
                      <span style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
                        [{formatNumber(simResult.pred_low, 0)}–{formatNumber(simResult.pred_high, 0)}]
                      </span>
                    </div>
                  </div>
                  <div className="explain-box">
                    <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>Sim Revenue</div>
                    <div className="mono" style={{ fontSize: "15px", fontWeight: 700, color: "#3b82f6" }}>
                      {formatINR(simResult.expected_revenue)}
                    </div>
                  </div>
                  <div className="explain-box">
                    <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>Sim Profit</div>
                    <div className="mono" style={{ fontSize: "15px", fontWeight: 700, color: "#10b981" }}>
                      {formatINR(simResult.expected_profit)}
                    </div>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Causal Double ML Recovery vs Planted Truth + Pricing Analyst */}
      <div className="grid-2" style={{ gridTemplateColumns: "1.35fr 1fr" }}>
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">Causal Elasticity Recovery (Double ML vs OLS vs Planted Truth)</div>
              <div className="card-subtitle">
                5-Fold Cross-Fitted Robinson&apos;s DML validates whether causal elasticity recovers planted ground truth
              </div>
            </div>
            <span className="pill pill-violet">Causal Validation</span>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>SKU</th>
                  <th>Planted Truth</th>
                  <th>DML Causal (θ)</th>
                  <th>95% CI</th>
                  <th>OLS Baseline</th>
                  <th>DML |Err|</th>
                  <th>OLS |Err|</th>
                </tr>
              </thead>
              <tbody>
                {dmlProducts.map((d) => (
                  <tr key={d.product_id}>
                    <td className="mono" style={{ fontWeight: 600 }}>{d.product_id}</td>
                    <td className="mono">{d.planted_true_elasticity}</td>
                    <td className="mono" style={{ color: "var(--accent-cyan)", fontWeight: 700 }}>
                      {d.causal_elasticity}
                    </td>
                    <td className="mono" style={{ fontSize: "11.5px" }}>
                      [{d.ci_low}, {d.ci_high}]
                    </td>
                    <td className="mono">{d.ols_baseline_elasticity}</td>
                    <td className="mono">
                      <span className="pill pill-emerald">{d.dml_abs_error}</span>
                    </td>
                    <td className="mono">
                      <span className="pill pill-amber">{d.ols_abs_error}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Deterministic Pricing Analyst Explanation Panel */}
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <Bot size={17} color="#22d3ee" />
              <div>
                <div className="card-title">Pricing Analyst Explainer</div>
                <div className="card-subtitle">
                  Grounded strictly in SHAP, DML & MRP guardrails (never decides prices)
                </div>
              </div>
            </div>
          </div>

          <div className="filter-pills">
            {[
              "Why did the model recommend this price?",
              "What if competitor drops?",
              "Check inventory & MRP guardrails",
            ].map((q) => (
              <button
                key={q}
                className="filter-pill"
                onClick={() => askAnalyst(q)}
                disabled={askingAnalyst}
              >
                {q}
              </button>
            ))}
          </div>

          <div style={{ display: "flex", gap: "8px" }}>
            <input
              className="search-input"
              style={{ flex: 1 }}
              value={analystQuestion}
              onChange={(e) => setAnalystQuestion(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && askAnalyst()}
              placeholder="Ask about price drivers, elasticity, or stock..."
            />
            <button
              className="btn btn-primary"
              onClick={() => askAnalyst()}
              disabled={askingAnalyst}
            >
              <Send size={13} /> Ask
            </button>
          </div>

          {analystAnswer && (
            <div
              className="explain-box"
              style={{
                whiteSpace: "pre-line",
                lineHeight: 1.55,
                maxHeight: "230px",
                overflowY: "auto",
                color: "#e2e8f0",
              }}
            >
              {analystAnswer.answer}
            </div>
          )}
        </div>
      </div>

      {/* Monitoring: Demand Spikes, Model Drift & Multi-Run Strategy Evaluation with CIs */}
      <div className="grid-2">
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <ShieldAlert size={16} color="#f59e0b" />
              <div>
                <div className="card-title">AI Demand Spike & Model Drift Monitoring</div>
                <div className="card-subtitle">Real-time statistical anomaly & rolling MAE drift detection</div>
              </div>
            </div>
            <span className={`pill ${drift.drift_detected ? "pill-rose" : "pill-emerald"}`}>
              {drift.status || "Healthy"}
            </span>
          </div>

          <div className="explain-box">
            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "4px" }}>
              <span style={{ fontWeight: 600, color: "#fff" }}>Model Drift Score</span>
              <span className="mono">{drift.drift_score ?? 0}</span>
            </div>
            <div>{drift.details}</div>
            <div style={{ marginTop: "6px", fontSize: "12px", color: "var(--text-muted)" }}>
              Baseline MAE: {drift.baseline_mae} • Recent MAE: {drift.recent_mae}
            </div>
          </div>

          <div>
            <div style={{ fontSize: "12.5px", fontWeight: 600, marginBottom: "8px" }}>
              Active Demand Spike Alerts ({spikes.length})
            </div>
            {spikes.length === 0 ? (
              <div className="explain-box" style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <CheckCircle2 size={15} color="#10b981" />
                No abnormal demand spikes in the latest interval. Use &quot;Festival Spike&quot; in the header to test alerts.
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                {spikes.map((sp) => (
                  <div className="alert-banner" key={sp.product_id}>
                    <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                      <AlertTriangle size={16} color="#f59e0b" />
                      <div>
                        <strong>{sp.product_name}</strong> — {sp.message}
                      </div>
                    </div>
                    <span className="pill pill-rose">z = {sp.z_score}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <BarChart3 size={16} color="#10b981" />
              <div>
                <div className="card-title">
                  Multi-Run Market Simulator Benchmark ({simMeta.n_runs || 12} Monte Carlo Runs)
                </div>
                <div className="card-subtitle">
                  Fixed vs Rule-Based vs Thompson Bandit vs Monotonic ML Sweep (95% CIs)
                </div>
              </div>
            </div>
          </div>
          <div style={{ width: "100%", height: 215 }}>
            <ResponsiveContainer>
              <BarChart data={benchmark}>
                <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                <XAxis
                  dataKey="strategy"
                  interval={0}
                  tick={{ fill: "#94a3b8", fontSize: 10.5 }}
                  tickFormatter={(v) =>
                    String(v).startsWith("Fixed")
                      ? "Fixed"
                      : String(v).startsWith("Rule")
                      ? "Rule (-2%)"
                      : String(v).startsWith("Thompson")
                      ? "Bandit"
                      : "Monotonic ML"
                  }
                />
                <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <Tooltip contentStyle={chartTooltipStyle} />
                <Legend />
                <Bar dataKey="profit" name="Mean Profit (₹)" fill="#10b981" radius={[6, 6, 0, 0]} />
                <Bar dataKey="revenue" name="Mean Revenue (₹)" fill="#3b82f6" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(2, 1fr)", gap: "10px", marginTop: "10px" }}>
            {benchmark.map((b) => (
              <div className="explain-box" key={b.strategy}>
                <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>{b.strategy}</div>
                <div className="mono" style={{ fontWeight: 700, color: "#fff" }}>
                  {formatINR(b.profit)}{" "}
                  <span style={{ fontSize: "11px", color: b.profit_vs_baseline_pct >= 0 ? "#34d399" : "#fb7185" }}>
                    ({b.profit_vs_baseline_pct >= 0 ? "+" : ""}
                    {b.profit_vs_baseline_pct}%)
                  </span>
                </div>
                <div style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
                  95% CI: [{formatINR(b.profit_ci_low)}, {formatINR(b.profit_ci_high)}] • Margin {b.gross_margin_pct}% • Stockout {b.stockout_rate_pct}%
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Pricing Audit History (Recommended vs Applied) */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">Pricing Decision Audit Log (Recommended vs Applied Price)</div>
            <div className="card-subtitle">
              Tracks human approvals, overrides, rejections, and outcome accountability
            </div>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Product</th>
                <th>Old Price</th>
                <th>Recommended</th>
                <th>Applied</th>
                <th>Action</th>
                <th>Reason</th>
              </tr>
            </thead>
            <tbody>
              {history.length === 0 ? (
                <tr>
                  <td colSpan={7} style={{ color: "var(--text-muted)", textAlign: "center" }}>
                    No approvals recorded yet. Click &quot;Approve&quot; in the Live Pricing Monitor to apply a recommended price.
                  </td>
                </tr>
              ) : (
                history.map((h) => (
                  <tr key={h.id}>
                    <td className="mono" style={{ fontSize: "11.5px" }}>
                      {String(h.changed_at).replace("T", " ").slice(0, 19)}
                    </td>
                    <td style={{ fontWeight: 600 }}>{h.product_name}</td>
                    <td className="mono">{formatINR(h.old_price)}</td>
                    <td className="mono">{formatINR(h.recommended_price)}</td>
                    <td className="mono" style={{ color: "var(--accent-cyan)", fontWeight: 700 }}>
                      {formatINR(h.applied_price)}
                    </td>
                    <td>
                      <span
                        className={`pill ${
                          h.action === "rejected" ? "pill-rose" : "pill-emerald"
                        }`}
                      >
                        {h.action}
                      </span>
                    </td>
                    <td style={{ maxWidth: "360px", color: "var(--text-secondary)", fontSize: "12px" }}>
                      {h.reason}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
