import React, { useMemo, useState } from "react";
import {
  Activity,
  ArrowDownRight,
  ArrowUpRight,
  CheckCircle2,
  Edit3,
  IndianRupee,
  Package,
  Search,
  ShoppingBag,
  Sparkles,
  TrendingUp,
  XCircle,
} from "lucide-react";
import { formatINR, formatNumber } from "../api";

export default function OverviewAndMonitor({
  overview,
  products,
  selectedId,
  onSelectProduct,
  onApprove,
  onReject,
  recentEvents,
  busyAction,
}) {
  const [categoryFilter, setCategoryFilter] = useState("All");
  const [searchQuery, setSearchQuery] = useState("");
  const [overridePid, setOverridePid] = useState(null);
  const [overrideValue, setOverrideValue] = useState("");

  const categories = useMemo(
    () => ["All", ...Array.from(new Set(products.map((p) => p.category)))],
    [products]
  );

  const filteredProducts = useMemo(() => {
    return products.filter((p) => {
      const catOk = categoryFilter === "All" || p.category === categoryFilter;
      const q = searchQuery.trim().toLowerCase();
      const qOk =
        !q ||
        p.name.toLowerCase().includes(q) ||
        p.product_id.toLowerCase().includes(q) ||
        p.category.toLowerCase().includes(q);
      return catOk && qOk;
    });
  }, [products, categoryFilter, searchQuery]);

  const selected = products.find((p) => p.product_id === selectedId) || products[0];
  const bKpis = overview?.business_kpis || {};

  const kpis = [
    {
      label: "Total Revenue",
      value: formatINR(overview?.total_revenue),
      meta: `RPV: ${formatINR(bKpis.revenue_per_visitor || 0)} / visit`,
      icon: <IndianRupee size={15} color="#22d3ee" />,
    },
    {
      label: "Total Profit",
      value: formatINR(overview?.total_profit),
      meta: `Gross Margin: ${bKpis.gross_margin_pct ?? 0}%`,
      icon: <TrendingUp size={15} color="#10b981" />,
    },
    {
      label: "Avg Selling Price",
      value: formatINR(overview?.avg_selling_price),
      meta: "GST-inclusive MRP capped",
      icon: <Activity size={15} color="#3b82f6" />,
    },
    {
      label: "Sell-Through Rate",
      value: `${bKpis.sell_through_rate_pct ?? 0}%`,
      meta: `${formatNumber(overview?.total_units_sold, 0)} units sold`,
      icon: <ShoppingBag size={15} color="#a78bfa" />,
    },
    {
      label: "Predicted Demand",
      value: `${formatNumber(overview?.predicted_demand, 1)} u`,
      meta: `Stockout Rate: ${bKpis.stockout_rate_pct ?? 0}%`,
      icon: <Sparkles size={15} color="#f59e0b" />,
    },
    {
      label: "Sweep Latency",
      value: `${bKpis.avg_latency_ms ?? 0} ms`,
      meta: `${overview?.active_products ?? products.length} SKUs guarded`,
      icon: <Package size={15} color="#22d3ee" />,
    },
  ];

  const corridorPositions = useMemo(() => {
    if (!selected) return null;
    const minP = selected.min_price;
    const maxP = selected.mrp || selected.max_price;
    const span = Math.max(maxP - minP, 1);
    const pct = (val) => `${Math.min(100, Math.max(0, ((val - minP) / span) * 100))}%`;
    return {
      compPct: pct(selected.competitor_price),
      currPct: pct(selected.current_price),
      recPct: pct(selected.recommended_price),
    };
  }, [selected]);

  const submitOverride = (prod) => {
    const val = Number(overrideValue);
    if (!Number.isFinite(val) || val <= 0) return;
    onApprove(prod, val);
    setOverridePid(null);
    setOverrideValue("");
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
      {/* A. Overview Financial + Business KPI Cards */}
      <div className="kpi-grid">
        {kpis.map((kpi) => (
          <div className="kpi-card" key={kpi.label}>
            <div className="kpi-label">
              <span>{kpi.label}</span>
              <div className="kpi-icon-box">{kpi.icon}</div>
            </div>
            <div className="kpi-value mono">{kpi.value}</div>
            <div className="kpi-meta">{kpi.meta}</div>
          </div>
        ))}
      </div>

      {/* Main Workspace: Live Pricing Monitor + Full-Width Live Decision Spotlight */}
      <div className="overview-split">
        {/* B. Live Pricing Monitor */}
        <div className="card" style={{ minWidth: 0 }}>
          <div className="card-header">
            <div>
              <div className="card-title">Live Pricing Monitor (Event-Driven Approval Queue)</div>
              <div className="card-subtitle">
                Monotonic counterfactual sweep • MRP legal ceiling enforced • Human approval required
              </div>
            </div>
            <span className="pill pill-cyan">{filteredProducts.length} / {products.length} SKUs</span>
          </div>

          <div className="filter-bar">
            <div className="filter-pills">
              {categories.map((cat) => (
                <button
                  key={cat}
                  className={`filter-pill ${categoryFilter === cat ? "active" : ""}`}
                  onClick={() => setCategoryFilter(cat)}
                >
                  {cat}
                </button>
              ))}
            </div>
            <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
              <Search
                size={14}
                color="#64748b"
                style={{ position: "absolute", left: "10px", pointerEvents: "none" }}
              />
              <input
                className="search-input"
                style={{ paddingLeft: "30px", width: "190px" }}
                placeholder="Search SKU or name..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            </div>
          </div>

          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Product (MRP / Margin)</th>
                  <th>Current</th>
                  <th>AI Recommended</th>
                  <th>Competitor</th>
                  <th>Stock Health</th>
                  <th>Demand (90% CQR)</th>
                  <th>Status</th>
                  <th>Governance</th>
                </tr>
              </thead>
              <tbody>
                {filteredProducts.map((p) => {
                  const diff = p.recommended_price - p.current_price;
                  const invPct = Math.min(100, Math.round((p.available_inventory / 220) * 100));
                  const statusClass =
                    p.recommendation_status === "approved"
                      ? "pill-emerald"
                      : p.recommendation_status === "rejected"
                      ? "pill-rose"
                      : "pill-amber";
                  const isEditing = overridePid === p.product_id;

                  return (
                    <tr
                      key={p.product_id}
                      className={p.product_id === selectedId ? "selected-row" : ""}
                      onClick={() => onSelectProduct(p.product_id)}
                      style={{ cursor: "pointer" }}
                    >
                      <td>
                        <div style={{ fontWeight: 600, color: "#f8fafc" }}>{p.name}</div>
                        <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                          <span className="mono">{p.product_id}</span> • MRP {formatINR(p.mrp)} • Margin{" "}
                          <span style={{ color: "#34d399" }}>{p.margin_pct}%</span>
                        </div>
                      </td>
                      <td className="mono">{formatINR(p.current_price)}</td>
                      <td className="mono">
                        <div style={{ display: "flex", alignItems: "center", gap: "4px", fontWeight: 700, color: "var(--accent-cyan)" }}>
                          {formatINR(p.recommended_price)}
                          {diff >= 0 ? (
                            <ArrowUpRight size={13} color="#34d399" />
                          ) : (
                            <ArrowDownRight size={13} color="#fbbf24" />
                          )}
                        </div>
                        <div style={{ fontSize: "11px", color: diff >= 0 ? "#34d399" : "#fbbf24" }}>
                          {diff >= 0 ? "+" : ""}
                          {formatINR(diff)}
                        </div>
                      </td>
                      <td className="mono">{formatINR(p.competitor_price)}</td>
                      <td>
                        <div className="mono" style={{ fontSize: "12px", marginBottom: "4px" }}>
                          {p.available_inventory} u
                        </div>
                        <div
                          style={{
                            width: "72px",
                            height: "5px",
                            borderRadius: "999px",
                            background: "#1e293b",
                            overflow: "hidden",
                          }}
                        >
                          <div
                            style={{
                              width: `${invPct}%`,
                              height: "100%",
                              background:
                                p.available_inventory <= p.reorder_point ? "#f43f5e" : "#10b981",
                            }}
                          />
                        </div>
                      </td>
                      <td className="mono">
                        <div>{formatNumber(p.predicted_demand, 1)} u</div>
                        {p.pred_low !== null && p.pred_high !== null && (
                          <div style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
                            [{formatNumber(p.pred_low, 0)}–{formatNumber(p.pred_high, 0)}]
                          </div>
                        )}
                      </td>
                      <td>
                        <span className={`pill ${statusClass}`}>
                          {p.recommendation_status.replace("_", " ")}
                        </span>
                      </td>
                      <td onClick={(e) => e.stopPropagation()}>
                        {isEditing ? (
                          <div style={{ display: "flex", gap: "5px", alignItems: "center" }}>
                            <input
                              type="number"
                              className="number-input mono"
                              style={{ width: "82px", padding: "4px 7px" }}
                              value={overrideValue}
                              onChange={(e) => setOverrideValue(e.target.value)}
                              placeholder={String(p.recommended_price)}
                            />
                            <button
                              className="btn btn-emerald"
                              style={{ padding: "5px 8px", fontSize: "11px" }}
                              onClick={() => submitOverride(p)}
                            >
                              Apply
                            </button>
                            <button
                              className="btn"
                              style={{ padding: "5px 7px", fontSize: "11px" }}
                              onClick={() => setOverridePid(null)}
                            >
                              ×
                            </button>
                          </div>
                        ) : (
                          <div style={{ display: "flex", gap: "5px" }}>
                            <button
                              className="btn btn-emerald"
                              style={{ padding: "5px 8px", fontSize: "11.5px" }}
                              disabled={!p.recommendation_id || busyAction || overview?.kill_switch_active}
                              onClick={() => onApprove(p)}
                              title="Approve & Apply Recommended Price"
                            >
                              <CheckCircle2 size={13} /> Approve
                            </button>
                            <button
                              className="btn"
                              style={{ padding: "5px 7px", fontSize: "11.5px" }}
                              disabled={!p.recommendation_id || busyAction || overview?.kill_switch_active}
                              onClick={() => {
                                setOverridePid(p.product_id);
                                setOverrideValue(String(p.recommended_price));
                              }}
                              title="Override Custom Price"
                            >
                              <Edit3 size={12} />
                            </button>
                            <button
                              className="btn btn-rose"
                              style={{ padding: "5px 7px", fontSize: "11.5px" }}
                              disabled={!p.recommendation_id || busyAction}
                              onClick={() => onReject(p)}
                              title="Reject Recommendation"
                            >
                              <XCircle size={13} />
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        {/* Live Decision Spotlight */}
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "14px", minWidth: 0 }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div>
              <div className="card-title">Live Decision Spotlight</div>
              <div className="card-subtitle">
                {selected ? `${selected.name} (${selected.product_id}) • Legal MRP ${formatINR(selected.mrp)}` : "Select a product"}
              </div>
            </div>
            <span className="pill pill-violet">{selected?.model_name || "LightGBM (Monotonic)"}</span>
          </div>

          {selected && (
            <div className="spotlight-grid">
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px" }}>
                <div className="explain-box">
                  <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>Current Price</div>
                  <div className="mono" style={{ fontSize: "20px", fontWeight: 700, color: "#fff" }}>
                    {formatINR(selected.current_price)}
                  </div>
                </div>
                <div
                  className="explain-box"
                  style={{
                    borderColor: "rgba(34,211,238,0.45)",
                    background: "linear-gradient(135deg, rgba(34,211,238,0.11), rgba(59,130,246,0.06))",
                  }}
                >
                  <div style={{ fontSize: "11px", color: "var(--accent-cyan)", fontWeight: 600 }}>
                    AI Recommended
                  </div>
                  <div className="mono" style={{ fontSize: "20px", fontWeight: 700, color: "#22d3ee" }}>
                    {formatINR(selected.recommended_price)}
                  </div>
                </div>
                <div className="explain-box">
                  <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>Demand (90% Range)</div>
                  <div className="mono" style={{ fontSize: "15px", fontWeight: 600, color: "#fff" }}>
                    {formatNumber(selected.predicted_demand, 1)} u{" "}
                    <span style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                      ({formatNumber(selected.pred_low ?? selected.predicted_demand * 0.85, 0)}–{formatNumber(selected.pred_high ?? selected.predicted_demand * 1.15, 0)})
                    </span>
                  </div>
                </div>
                <div className="explain-box">
                  <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                    Expected Profit / Tick
                  </div>
                  <div className="mono" style={{ fontSize: "16px", fontWeight: 600, color: "#34d399" }}>
                    {formatINR(selected.expected_profit)}
                  </div>
                </div>
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                {corridorPositions && (
                  <div className="explain-box">
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: "11px" }}>
                      <span>Floor: <strong className="mono">{formatINR(selected.min_price)}</strong></span>
                      <span>MRP Ceiling: <strong className="mono">{formatINR(selected.mrp)}</strong></span>
                    </div>
                    <div className="corridor-track">
                      <div
                        className="corridor-marker"
                        style={{ left: corridorPositions.compPct, background: "#f59e0b" }}
                        title={`Competitor: ${formatINR(selected.competitor_price)}`}
                      />
                      <div
                        className="corridor-marker"
                        style={{ left: corridorPositions.currPct, background: "#f8fafc" }}
                        title={`Current: ${formatINR(selected.current_price)}`}
                      />
                      <div
                        className="corridor-marker"
                        style={{
                          left: corridorPositions.recPct,
                          background: "#22d3ee",
                          width: "15px",
                          height: "15px",
                          boxShadow: "0 0 10px #22d3ee",
                        }}
                        title={`Recommended: ${formatINR(selected.recommended_price)}`}
                      />
                    </div>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: "10.5px", color: "var(--text-muted)" }}>
                      <span>● Amber: Competitor</span>
                      <span>● White: Current</span>
                      <span style={{ color: "var(--accent-cyan)" }}>● Cyan: AI Optimal</span>
                    </div>
                  </div>
                )}

                <div className="explain-box">
                  <div style={{ fontSize: "11.5px", fontWeight: 600, color: "#f8fafc", marginBottom: "6px" }}>
                    AI Reasoning & Compliance Guardrails
                  </div>
                  <div style={{ lineHeight: 1.5 }}>{selected.explanation}</div>
                  {selected.constraint_notes && (
                    <div style={{ marginTop: "8px", fontSize: "11px", color: "var(--text-muted)" }}>
                      {selected.constraint_notes}
                    </div>
                  )}
                </div>
              </div>

              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px" }}>
                  <span style={{ fontSize: "12px", fontWeight: 600 }}>Latest Event Triggers</span>
                  <span className="pill pill-emerald">Event-Driven</span>
                </div>
                <div
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: "6px",
                    maxHeight: "195px",
                    overflowY: "auto",
                  }}
                >
                  {(recentEvents && recentEvents.length > 0 ? recentEvents : []).map((ev) => (
                    <div
                      key={ev.product_id}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        fontSize: "12px",
                        padding: "7px 10px",
                        borderRadius: "9px",
                        background: "var(--bg-elevated)",
                        border: "1px solid rgba(51,70,110,0.35)",
                      }}
                    >
                      <span>
                        <strong className="mono" style={{ color: "var(--accent-cyan)" }}>{ev.product_id}</strong>{" "}
                        • {ev.units_sold} sold ({ev.triggers?.[0] || "interval"})
                      </span>
                      <span className="mono" style={{ color: "var(--accent-emerald)", fontWeight: 600 }}>
                        +{formatINR(ev.profit)}
                      </span>
                    </div>
                  ))}
                  {(!recentEvents || recentEvents.length === 0) && (
                    <div style={{ fontSize: "12px", color: "var(--text-muted)" }}>
                      Event-driven loop emits every 8 seconds (or trigger a scenario above).
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
