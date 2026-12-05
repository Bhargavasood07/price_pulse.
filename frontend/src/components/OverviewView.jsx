import React, { useMemo, useState } from "react";
import {
  Activity,
  ArrowDownRight,
  ArrowUpRight,
  CheckCircle2,
  Edit3,
  Eye,
  IndianRupee,
  Package,
  Search,
  ShoppingBag,
  Sparkles,
  TrendingUp,
  XCircle,
} from "lucide-react";
import { formatINR, formatNumber } from "../api";

function ConfidencePill({ level }) {
  const cls = level === "High" ? "pill-emerald" : level === "Low" ? "pill-rose" : "pill-amber";
  return <span className={`pill ${cls}`}>{level || "Medium"}</span>;
}

export default function OverviewView({
  overview,
  products,
  inventoryMap,
  selectedId,
  onSelectProduct,
  onOpenDetail,
  onOpenShap,
  onApprove,
  onReject,
  eventFeed,
  busyAction,
  canApprove,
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
      value: formatINR(overview?.total_revenue, true),
      meta: `${formatINR(overview?.total_revenue)} • RPV ${formatINR(bKpis.revenue_per_visitor || 0)}`,
      icon: <IndianRupee size={14} color="var(--accent-cyan)" />,
    },
    {
      label: "Total Profit",
      value: formatINR(overview?.total_profit, true),
      meta: `Gross Margin: ${bKpis.gross_margin_pct ?? 0}%`,
      icon: <TrendingUp size={14} color="var(--accent-emerald)" />,
    },
    {
      label: "Avg Selling Price",
      value: formatINR(overview?.avg_selling_price),
      meta: "GST-inclusive • MRP capped",
      icon: <Activity size={14} color="var(--accent-blue)" />,
    },
    {
      label: "Sell-Through Rate",
      value: `${bKpis.sell_through_rate_pct ?? 0}%`,
      meta: `${formatNumber(overview?.total_units_sold, 0)} units sold`,
      icon: <ShoppingBag size={14} color="var(--accent-violet)" />,
    },
    {
      label: "Predicted Demand",
      value: `${formatNumber(overview?.predicted_demand, 1)} u`,
      meta: `Stockout Rate: ${bKpis.stockout_rate_pct ?? 0}%`,
      icon: <Sparkles size={14} color="var(--accent-amber)" />,
    },
    {
      label: "Sweep Latency",
      value: `${bKpis.avg_latency_ms ?? 0} ms`,
      meta: `${overview?.active_products ?? products.length} SKUs guarded`,
      icon: <Package size={14} color="var(--accent-cyan)" />,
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
    <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
      <div className="kpi-grid">
        {kpis.map((kpi) => (
          <div className="kpi-card" key={kpi.label} title={kpi.meta}>
            <div className="kpi-label">
              <span>{kpi.label}</span>
              <div className="kpi-icon-box">{kpi.icon}</div>
            </div>
            <div className="kpi-value mono">{kpi.value}</div>
            <div className="kpi-meta">{kpi.meta}</div>
          </div>
        ))}
      </div>

      <div className="overview-split">
        <div className="card" style={{ minWidth: 0 }}>
          <div className="card-header">
            <div>
              <div className="card-title">Live Pricing Monitor (Click any row for SHAP Explanation Drawer)</div>
              <div className="card-subtitle">
                Monotonic counterfactual sweep • Data source: Synthetic Market Sim + Live/Fallback Weather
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
              <Search size={14} color="var(--text-muted)" style={{ position: "absolute", left: "10px", pointerEvents: "none" }} />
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
                  <th>Product</th>
                  <th>Current / AI Price</th>
                  <th>Competitor</th>
                  <th>Inventory & Cover</th>
                  <th>Demand (p10–p90)</th>
                  <th>Confidence, ABC/XYZ & MAE</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {filteredProducts.map((p) => {
                  const diff = p.recommended_price - p.current_price;
                  const invInfo = inventoryMap?.[p.product_id];
                  const invPct = Math.min(100, Math.round((p.available_inventory / 220) * 100));
                  const isEditing = overridePid === p.product_id;

                  return (
                    <tr
                      key={p.product_id}
                      className={p.product_id === selectedId ? "selected-row" : ""}
                      onClick={() => {
                        onSelectProduct(p.product_id);
                        if (p.recommendation_id) onOpenShap(p.recommendation_id);
                      }}
                      style={{ cursor: "pointer" }}
                    >
                      <td>
                        <div style={{ fontWeight: 600 }}>{p.name}</div>
                        <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                          <span className="mono">{p.product_id}</span> • MRP {formatINR(p.mrp)} • Margin{" "}
                          <span style={{ color: "var(--accent-emerald)" }}>{p.margin_pct}%</span>
                        </div>
                      </td>
                      <td className="mono">
                        <div style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
                          Now: {formatINR(p.current_price)}
                        </div>
                        <div style={{ display: "flex", alignItems: "center", gap: "4px", fontWeight: 700, color: "var(--accent-cyan)" }}>
                          {formatINR(p.recommended_price)}
                          {diff >= 0 ? <ArrowUpRight size={13} color="var(--accent-emerald)" /> : <ArrowDownRight size={13} color="var(--accent-amber)" />}
                        </div>
                      </td>
                      <td className="mono">{formatINR(p.competitor_price)}</td>
                      <td>
                        <div className="mono" style={{ fontSize: "12px", marginBottom: "2px" }}>
                          {p.available_inventory} u{" "}
                          {invInfo && (
                            <span style={{ color: invInfo.days_of_cover < 1 ? "var(--accent-rose)" : "var(--text-muted)" }}>
                              ({invInfo.days_of_cover}d)
                            </span>
                          )}
                        </div>
                        <div style={{ width: "68px", height: "5px", borderRadius: "999px", background: "var(--border)", overflow: "hidden" }}>
                          <div
                            style={{
                              width: `${invPct}%`,
                              height: "100%",
                              background: p.available_inventory <= p.reorder_point ? "var(--accent-rose)" : "var(--accent-emerald)",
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
                        <div style={{ display: "flex", flexDirection: "column", gap: "4px", alignItems: "flex-start" }}>
                          <div style={{ display: "flex", gap: "4px", alignItems: "center" }}>
                            <ConfidencePill level={p.confidence_level} />
                            {invInfo && <span className="pill pill-cyan mono">{invInfo.abc_xyz}</span>}
                            {invInfo?.forecast_mae !== null && invInfo?.forecast_mae !== undefined && (
                              <span className="mono" style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
                                MAE {invInfo.forecast_mae}
                              </span>
                            )}
                          </div>
                          <span
                            style={{
                              fontSize: "10.5px",
                              color: p.competitor_trusted === false ? "var(--accent-amber)" : "var(--accent-emerald)",
                            }}
                          >
                            {p.guardrail_status}
                            {p.competitor_trusted === false ? ` • Comp: ${p.competitor_data_status}` : ""}
                          </span>
                        </div>
                      </td>
                      <td onClick={(e) => e.stopPropagation()}>
                        {isEditing ? (
                          <div style={{ display: "flex", gap: "4px", alignItems: "center" }}>
                            <input
                              type="number"
                              className="number-input mono"
                              style={{ width: "78px", padding: "4px 6px" }}
                              value={overrideValue}
                              onChange={(e) => setOverrideValue(e.target.value)}
                            />
                            <button className="btn btn-emerald" style={{ padding: "4px 8px" }} onClick={() => submitOverride(p)}>
                              Apply
                            </button>
                            <button className="btn" style={{ padding: "4px 7px" }} onClick={() => setOverridePid(null)}>
                              ×
                            </button>
                          </div>
                        ) : (
                          <div style={{ display: "flex", gap: "5px" }}>
                            <button
                              className="btn btn-emerald"
                              style={{ padding: "5px 8px", fontSize: "11px" }}
                              disabled={!canApprove || !p.recommendation_id || busyAction || overview?.kill_switch_active}
                              onClick={() => onApprove(p)}
                              title={canApprove ? "Approve recommended price" : "Manager/Admin role required"}
                            >
                              <CheckCircle2 size={12} /> Approve
                            </button>
                            <button
                              className="btn"
                              style={{ padding: "5px 7px" }}
                              disabled={!canApprove || !p.recommendation_id || busyAction || overview?.kill_switch_active}
                              onClick={() => {
                                setOverridePid(p.product_id);
                                setOverrideValue(String(p.recommended_price));
                              }}
                              title="Edit price"
                            >
                              <Edit3 size={12} />
                            </button>
                            <button
                              className="btn btn-rose"
                              style={{ padding: "5px 7px" }}
                              disabled={!canApprove || !p.recommendation_id || busyAction}
                              onClick={() => onReject(p)}
                              title="Reject"
                            >
                              <XCircle size={12} />
                            </button>
                            <button
                              className="btn"
                              style={{ padding: "5px 7px" }}
                              onClick={() => onOpenDetail(p.product_id)}
                              title="Open Product Detail"
                            >
                              <Eye size={12} />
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

        {/* Live Decision Spotlight + Linked Live Event Feed */}
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "14px", minWidth: 0 }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div>
              <div className="card-title">Live Decision Spotlight & Event Feed</div>
              <div className="card-subtitle">
                {selected ? `${selected.name} (${selected.product_id}) • Legal MRP ${formatINR(selected.mrp)}` : "Select a product"}
              </div>
            </div>
            {selected && (
              <div style={{ display: "flex", gap: "6px" }}>
                <ConfidencePill level={selected.confidence_level} />
                <button className="btn" onClick={() => onOpenDetail(selected.product_id)}>
                  Open Product Detail →
                </button>
              </div>
            )}
          </div>

          {selected && (
            <div className="spotlight-grid">
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px" }}>
                <div className="explain-box">
                  <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>Current Price</div>
                  <div className="mono" style={{ fontSize: "19px", fontWeight: 700, color: "var(--text-primary)" }}>
                    {formatINR(selected.current_price)}
                  </div>
                </div>
                <div className="explain-box" style={{ borderColor: "var(--border-bright)" }}>
                  <div style={{ fontSize: "11px", color: "var(--accent-cyan)", fontWeight: 600 }}>AI Recommended</div>
                  <div className="mono" style={{ fontSize: "19px", fontWeight: 700, color: "var(--accent-cyan)" }}>
                    {formatINR(selected.recommended_price)}
                  </div>
                </div>
                <div className="explain-box">
                  <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>Demand (p10–p90)</div>
                  <div className="mono" style={{ fontSize: "15px", fontWeight: 600, color: "var(--text-primary)" }}>
                    {formatNumber(selected.predicted_demand, 1)} u{" "}
                    <span style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                      [{formatNumber(selected.pred_low ?? selected.predicted_demand * 0.85, 0)}–{formatNumber(selected.pred_high ?? selected.predicted_demand * 1.15, 0)}]
                    </span>
                  </div>
                </div>
                <div className="explain-box">
                  <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>Expected Profit / Tick</div>
                  <div className="mono" style={{ fontSize: "16px", fontWeight: 600, color: "var(--accent-emerald)" }}>
                    {formatINR(selected.expected_profit)}
                  </div>
                </div>
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                {corridorPositions && (
                  <div className="explain-box">
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: "11px" }}>
                      <span>Floor: <strong className="mono">{formatINR(selected.min_price)}</strong></span>
                      <span>MRP: <strong className="mono">{formatINR(selected.mrp)}</strong></span>
                    </div>
                    <div className="corridor-track">
                      <div className="corridor-marker" style={{ left: corridorPositions.compPct, background: "#f59e0b" }} />
                      <div className="corridor-marker" style={{ left: corridorPositions.currPct, background: "#94a3b8" }} />
                      <div className="corridor-marker" style={{ left: corridorPositions.recPct, background: "#22d3ee", width: "15px", height: "15px" }} />
                    </div>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: "10.5px", color: "var(--text-muted)" }}>
                      <span>● Competitor</span>
                      <span>● Current</span>
                      <span style={{ color: "var(--accent-cyan)" }}>● AI Optimal</span>
                    </div>
                  </div>
                )}

                <div className="explain-box">
                  <div style={{ fontSize: "11.5px", fontWeight: 600, color: "var(--text-primary)", marginBottom: "4px" }}>
                    {selected.guardrail_status}
                  </div>
                  <div>{selected.explanation}</div>
                </div>
              </div>

              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px" }}>
                  <span style={{ fontSize: "12px", fontWeight: 600 }}>Live Event Feed (Click to Inspect SKU)</span>
                  <span className="pill pill-emerald">Event-Driven</span>
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: "6px", maxHeight: "195px", overflowY: "auto" }}>
                  {(eventFeed && eventFeed.length > 0 ? eventFeed : []).slice(0, 10).map((ev, idx) => (
                    <button
                      key={`${ev.product_id}-${idx}`}
                      className="explain-box"
                      onClick={() => onOpenDetail(ev.product_id)}
                      style={{
                        textAlign: "left",
                        cursor: "pointer",
                        padding: "7px 10px",
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: "8px",
                        borderColor: ev.severity === "critical" ? "rgba(244,63,94,0.45)" : ev.severity === "warning" ? "rgba(245,158,11,0.45)" : undefined,
                      }}
                    >
                      <span style={{ fontSize: "11.5px", color: "var(--text-primary)" }}>{ev.message}</span>
                      <span className="mono pill pill-cyan">{ev.product_id}</span>
                    </button>
                  ))}
                  {(!eventFeed || eventFeed.length === 0) && (
                    <div className="explain-box" style={{ fontSize: "12px" }}>
                      Waiting for live market events (or trigger a scenario in the header).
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
