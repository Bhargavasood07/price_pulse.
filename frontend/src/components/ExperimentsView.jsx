import React, { useEffect, useState } from "react";
import { AlertTriangle, BarChart3, Bot, CheckCircle2, Send, ShieldAlert } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { fetchJson, formatINR } from "../api";

const tooltipStyle = {
  backgroundColor: "var(--bg-surface-solid)",
  border: "1px solid var(--border-bright)",
  borderRadius: "10px",
  fontSize: "12px",
  color: "var(--text-primary)",
};

export default function ExperimentsView({ products, modelMetrics, monitoring, cohorts, selectedId, onSelectProduct }) {
  const [analystQuestion, setAnalystQuestion] = useState("Why did the model recommend this price?");
  const [analystAnswer, setAnalystAnswer] = useState(null);
  const [askingAnalyst, setAskingAnalyst] = useState(false);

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

  const benchmark = monitoring?.strategy_benchmark || [];
  const simMeta = monitoring?.simulation_meta || {};
  const dmlProducts = Object.values(monitoring?.causal_dml?.products || {});
  const leaderboard = modelMetrics?.leaderboard || [];
  const validationSeries = modelMetrics?.validation_series || [];
  const spikes = monitoring?.demand_spikes || [];
  const drift = monitoring?.model_drift || {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
      {/* Strategy Experiment Comparison */}
      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <BarChart3 size={17} color="var(--accent-emerald)" />
              <div>
                <div className="card-title">Strategy Benchmark ({simMeta.n_runs || 12} Monte Carlo Runs)</div>
                <div className="card-subtitle">Fixed vs Rule-Based vs Thompson Bandit vs Monotonic ML Sweep</div>
              </div>
            </div>
            <span className="pill pill-cyan">
              Sweep {simMeta.avg_sweep_latency_ms !== undefined ? `${simMeta.avg_sweep_latency_ms} ms` : "—"}
            </span>
          </div>
          <div style={{ width: "100%", height: 240 }}>
            <ResponsiveContainer>
              <BarChart data={benchmark}>
                <CartesianGrid stroke="var(--chart-grid)" strokeDasharray="3 3" />
                <XAxis
                  dataKey="strategy"
                  interval={0}
                  tick={{ fill: "var(--text-secondary)", fontSize: 10.5 }}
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
                <YAxis tick={{ fill: "var(--text-secondary)", fontSize: 11 }} />
                <Tooltip contentStyle={tooltipStyle} />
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
                <div className="mono" style={{ fontWeight: 700, color: "var(--text-primary)" }}>
                  {formatINR(b.profit, true)}{" "}
                  <span style={{ fontSize: "11px", color: b.profit_vs_baseline_pct >= 0 ? "var(--accent-emerald)" : "var(--accent-rose)" }}>
                    ({b.profit_vs_baseline_pct >= 0 ? "+" : ""}
                    {b.profit_vs_baseline_pct}%)
                  </span>
                </div>
                <div style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
                  95% CI: [{formatINR(b.profit_ci_low, true)}, {formatINR(b.profit_ci_high, true)}] • Stockout {b.stockout_rate_pct}%
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* ML Leaderboard & Holdout Chart */}
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div>
              <div className="card-title">ML Model Leaderboard & Holdout Validation</div>
              <div className="card-subtitle">
                Out-of-sample 80% CQR empirical coverage: {modelMetrics?.empirical_80_coverage_pct ?? "—"}% (data: synthetic sim)
              </div>
            </div>
            <span className="pill pill-emerald">{modelMetrics?.best_model || "XGBoost (Monotonic)"}</span>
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
                      {row.model_name} {idx === 0 && <span className="pill pill-emerald">Winner</span>}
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
          <div style={{ width: "100%", height: 175 }}>
            <ResponsiveContainer>
              <LineChart data={validationSeries.slice(-30)}>
                <CartesianGrid stroke="var(--chart-grid)" strokeDasharray="3 3" />
                <XAxis
                  dataKey="timestamp"
                  tick={{ fill: "var(--text-secondary)", fontSize: 10 }}
                  tickFormatter={(v, i) => {
                    const row = validationSeries.slice(-30)[i];
                    return row?.product_id ? `${row.product_id} ${String(v).slice(11, 16)}` : String(v).slice(11, 16);
                  }}
                />
                <YAxis tick={{ fill: "var(--text-secondary)", fontSize: 10 }} />
                <Tooltip contentStyle={tooltipStyle} />
                <Line type="monotone" dataKey="actual" name="Actual" stroke="#22d3ee" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="predicted" name="Predicted" stroke="#a78bfa" strokeWidth={2} strokeDasharray="4 4" dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Causal DML Recovery & Pricing Analyst */}
      <div className="grid-2" style={{ gridTemplateColumns: "1.35fr 1fr" }}>
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">Causal Elasticity Recovery (Double ML vs OLS vs Planted Truth)</div>
              <div className="card-subtitle">5-Fold Cross-Fitted Robinson&apos;s DML reduces endogeneity bias</div>
            </div>
            <span className="pill pill-violet">Causal Validation</span>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>SKU</th>
                  <th>Planted Truth</th>
                  <th>DML Causal</th>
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
                    <td className="mono" style={{ color: "var(--accent-cyan)", fontWeight: 700 }}>{d.causal_elasticity}</td>
                    <td className="mono" style={{ fontSize: "11px" }}>[{d.ci_low}, {d.ci_high}]</td>
                    <td className="mono">{d.ols_baseline_elasticity}</td>
                    <td><span className="pill pill-emerald mono">{d.dml_abs_error}</span></td>
                    <td><span className="pill pill-amber mono">{d.ols_abs_error}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <Bot size={17} color="var(--accent-cyan)" />
              <div>
                <div className="card-title">Pricing Analyst Explainer</div>
                <div className="card-subtitle">Deterministic Q&A grounded in SHAP, DML & guardrails</div>
              </div>
            </div>
            <select className="select-input" value={selectedId} onChange={(e) => onSelectProduct(e.target.value)}>
              {products.map((p) => (
                <option key={p.product_id} value={p.product_id}>{p.product_id}</option>
              ))}
            </select>
          </div>
          <div className="filter-pills">
            {["Why did the model recommend this price?", "What if competitor drops?", "Check inventory & MRP guardrails"].map((q) => (
              <button key={q} className="filter-pill" onClick={() => askAnalyst(q)} disabled={askingAnalyst}>{q}</button>
            ))}
          </div>
          <div style={{ display: "flex", gap: "8px" }}>
            <input
              className="search-input"
              style={{ flex: 1 }}
              value={analystQuestion}
              onChange={(e) => setAnalystQuestion(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && askAnalyst()}
            />
            <button className="btn btn-primary" onClick={() => askAnalyst()} disabled={askingAnalyst}>
              <Send size={13} /> Ask
            </button>
          </div>
          {analystAnswer && (
            <div className="explain-box" style={{ whiteSpace: "pre-line", maxHeight: "220px", overflowY: "auto", color: "var(--text-primary)" }}>
              {analystAnswer.answer}
            </div>
          )}
        </div>
      </div>

      {/* Drift & Spike Alerts */}
      <div className="card">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <ShieldAlert size={16} color="var(--accent-amber)" />
            <div>
              <div className="card-title">Drift & Demand Spike Monitoring</div>
              <div className="card-subtitle">
                Last retrain: {monitoring?.last_retrain_at ? monitoring.last_retrain_at.replace("T", " ").slice(0, 19) : "Active"}
              </div>
            </div>
          </div>
          <span className={`pill ${drift.drift_detected ? "pill-rose" : "pill-emerald"}`}>{drift.status || "Healthy"}</span>
        </div>
        <div className="grid-2">
          <div className="explain-box">
            <strong>Drift Score: {drift.drift_score ?? 0}</strong> — {drift.details} (Baseline MAE {drift.baseline_mae}, Recent MAE {drift.recent_mae})
          </div>
          <div>
            {spikes.length === 0 ? (
              <div className="explain-box" style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <CheckCircle2 size={15} color="var(--accent-emerald)" /> No active demand spike anomalies.
              </div>
            ) : (
              spikes.map((sp) => (
                <div className="alert-banner" key={sp.product_id} style={{ marginBottom: "6px" }}>
                  <span style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                    <AlertTriangle size={14} color="var(--accent-amber)" />
                    <strong>{sp.product_name}</strong>: {sp.message}
                  </span>
                  <span className="pill pill-rose">z = {sp.z_score}</span>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* Category Comparison & Seasonality Cohorts */}
      {cohorts && (
        <div className="grid-2">
          <div className="card">
            <div className="card-header">
              <div>
                <div className="card-title">Category Comparison (Margin, Turnover & Elasticity)</div>
                <div className="card-subtitle">Side-by-side category performance across catalog</div>
              </div>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Category</th>
                    <th>Margin %</th>
                    <th>Sell-Through</th>
                    <th>Avg Cover</th>
                    <th>Causal Elast.</th>
                  </tr>
                </thead>
                <tbody>
                  {(cohorts.categories || []).map((c) => (
                    <tr key={c.category}>
                      <td style={{ fontWeight: 600 }}>{c.category} ({c.sku_count})</td>
                      <td className="mono">{c.gross_margin_pct}%</td>
                      <td className="mono">{c.avg_sell_through_pct}%</td>
                      <td className="mono">{c.avg_days_of_cover} d</td>
                      <td className="mono" style={{ color: "var(--accent-cyan)" }}>{c.avg_causal_elasticity}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <div className="card-header">
              <div>
                <div className="card-title">Seasonality & Cohort Demand (Hour & Festival/Region)</div>
                <div className="card-subtitle">Diurnal demand pattern + Indian festival & region lift</div>
              </div>
            </div>
            <div style={{ width: "100%", height: 185 }}>
              <ResponsiveContainer>
                <BarChart data={cohorts.hourly || []}>
                  <CartesianGrid stroke="var(--chart-grid)" strokeDasharray="3 3" />
                  <XAxis dataKey="hour" tick={{ fill: "var(--text-secondary)", fontSize: 9.5 }} />
                  <YAxis tick={{ fill: "var(--text-secondary)", fontSize: 10 }} />
                  <Tooltip contentStyle={tooltipStyle} />
                  <Bar dataKey="avg_units" name="Avg Units / 30m" fill="#22d3ee" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", marginTop: "8px" }}>
              {(cohorts.festival || []).map((f) => (
                <span key={f.cohort} className="pill pill-amber mono">{f.cohort}: {f.avg_units} u/tick</span>
              ))}
              {(cohorts.region || []).map((r) => (
                <span key={r.region} className="pill pill-violet mono">{r.region}: {r.avg_units} u (COD {r.avg_cod_share_pct}%)</span>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
