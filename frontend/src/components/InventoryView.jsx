import React, { useEffect, useState } from "react";
import { AlertTriangle, Download, PackageCheck, Printer, Sparkles, Tag } from "lucide-react";
import { exportRowsToCsv, fetchJson, formatINR, formatNumber } from "../api";

export default function InventoryView({
  products,
  inventorySummary,
  selectedId,
  onSelectProduct,
  onOpenDetail,
  onRefreshInventory,
}) {
  const [leadTime, setLeadTime] = useState(2);
  const [reorderList, setReorderList] = useState([]);
  const [clearUnits, setClearUnits] = useState(80);
  const [deadlineDays, setDeadlineDays] = useState(7);
  const [markdownPlan, setMarkdownPlan] = useState(null);
  const [loadingMd, setLoadingMd] = useState(false);

  useEffect(() => {
    fetchJson(`/inventory/reorder-suggestions?lead_time_days=${leadTime}`)
      .then((res) => setReorderList(res.suggestions || []))
      .catch(() => {});
  }, [leadTime, inventorySummary]);

  const runMarkdown = async (pid = selectedId) => {
    setLoadingMd(true);
    try {
      const res = await fetchJson("/inventory/markdown-plan", {
        method: "POST",
        body: JSON.stringify({
          product_id: pid,
          target_clear_units: Number(clearUnits),
          deadline_days: Number(deadlineDays),
        }),
      });
      setMarkdownPlan(res);
    } finally {
      setLoadingMd(false);
    }
  };

  useEffect(() => {
    runMarkdown(selectedId);
  }, [selectedId]);

  const totalStock = inventorySummary.reduce((s, r) => s + (r.available_units || 0), 0);
  const minCover = inventorySummary.length
    ? inventorySummary.reduce((m, r) => (r.days_of_cover < m.days_of_cover ? r : m), inventorySummary[0])
    : null;
  const reorderCount = reorderList.filter((r) => r.reorder_qty > 0).length;
  const overstockCount = inventorySummary.filter((r) => r.overstock_flag).length;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
      {/* Top Inventory KPIs */}
      <div className="kpi-grid" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))" }}>
        <div className="kpi-card">
          <div className="kpi-label"><span>Total Stock on Hand</span><PackageCheck size={14} color="var(--accent-cyan)" /></div>
          <div className="kpi-value mono">{formatNumber(totalStock, 0)} units</div>
          <div className="kpi-meta">Across {inventorySummary.length} active SKUs</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label"><span>Lowest Days of Cover</span><AlertTriangle size={14} color="var(--accent-amber)" /></div>
          <div className="kpi-value mono">{minCover ? `${minCover.days_of_cover} d` : "—"}</div>
          <div className="kpi-meta">{minCover ? `${minCover.product_id} (${minCover.hours_of_cover}h)` : ""}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label"><span>SKUs Needing Reorder</span></div>
          <div className="kpi-value mono">{reorderCount}</div>
          <div className="kpi-meta">At {leadTime}-day supplier lead time</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label"><span>Overstock / Aging Flags</span><Tag size={14} color="var(--accent-violet)" /></div>
          <div className="kpi-value mono">{overstockCount}</div>
          <div className="kpi-meta">Eligible for Markdown Planner</div>
        </div>
      </div>

      {/* Main Inventory Intelligence Table */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">Inventory Intelligence (Days of Cover, Stockout Risk, ABC/XYZ & Forecast Trust)</div>
            <div className="card-subtitle">
              Days of cover = stock ÷ forecast daily demand • Stockout risk uses p10–p90 forecast uncertainty
            </div>
          </div>
          <div style={{ display: "flex", gap: "8px" }}>
            <button
              className="btn"
              onClick={() => exportRowsToCsv("pricepulse_inventory_report.csv", inventorySummary)}
              disabled={inventorySummary.length === 0}
            >
              <Download size={13} /> Export CSV
            </button>
            <button className="btn" onClick={() => window.print()}>
              <Printer size={13} /> Print / PDF Review
            </button>
          </div>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Product</th>
                <th>Stock / Daily Demand</th>
                <th>Days of Cover</th>
                <th>Stockout Risk (24h / 3d / 7d)</th>
                <th>ABC / XYZ</th>
                <th>Velocity & Sell-Through</th>
                <th>Forecast MAE / Bias</th>
              </tr>
            </thead>
            <tbody>
              {inventorySummary.map((r) => (
                <tr key={r.product_id} onClick={() => onOpenDetail(r.product_id)} style={{ cursor: "pointer" }}>
                  <td>
                    <div style={{ fontWeight: 600 }}>{r.name}</div>
                    <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                      <span className="mono">{r.product_id}</span> • {r.category} • {r.revenue_share_pct}% rev share
                    </div>
                  </td>
                  <td className="mono">
                    <strong>{r.available_units} u</strong>{" "}
                    <span style={{ color: "var(--text-muted)" }}>/ {formatNumber(r.forecast_daily_demand, 0)}/d</span>
                  </td>
                  <td className="mono">
                    <span className={`pill ${r.days_of_cover < 1 ? "pill-rose" : r.days_of_cover < 3 ? "pill-amber" : "pill-emerald"}`}>
                      {r.days_of_cover} d ({r.hours_of_cover}h)
                    </span>
                    {r.overstock_flag && <span className="pill pill-violet" style={{ marginLeft: "4px" }}>Overstock</span>}
                  </td>
                  <td className="mono">
                    <span style={{ color: r.stockout_risk_24h >= 60 ? "var(--accent-rose)" : "var(--text-primary)" }}>
                      {r.stockout_risk_24h}%
                    </span>{" "}
                    / {r.stockout_risk_3d}% / {r.stockout_risk_7d}%
                  </td>
                  <td>
                    <span className="pill pill-cyan mono">{r.abc_xyz}</span>
                  </td>
                  <td>
                    <span className={`pill ${r.velocity === "Fast Mover" ? "pill-emerald" : r.velocity === "Slow Mover" ? "pill-amber" : "pill-cyan"}`}>
                      {r.velocity} ({r.sell_through_pct}%)
                    </span>
                  </td>
                  <td className="mono" style={{ fontSize: "11.5px" }}>
                    MAE {r.forecast_mae ?? "—"} • Bias {r.forecast_bias !== null && r.forecast_bias !== undefined ? (r.forecast_bias >= 0 ? `+${r.forecast_bias}` : r.forecast_bias) : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Reorder Suggestions + Markdown Planner */}
      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">Reorder Point & Safety Stock Planner</div>
              <div className="card-subtitle">
                Safety Stock = 1.65 × σ × √LeadTime • Reorder Point = Lead Demand + Safety Stock
              </div>
            </div>
            <label style={{ fontSize: "12px", display: "flex", alignItems: "center", gap: "6px" }}>
              Lead Time (days):
              <input
                type="number"
                className="number-input mono"
                style={{ width: "64px", padding: "4px 7px" }}
                min={0.5}
                max={30}
                step={0.5}
                value={leadTime}
                onChange={(e) => {
                  const val = Math.max(0.5, Number(e.target.value) || 1);
                  setLeadTime(val);
                  onRefreshInventory?.(val);
                }}
              />
            </label>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>SKU</th>
                  <th>On Hand</th>
                  <th>Safety Stock</th>
                  <th>ROP</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {reorderList.map((s) => (
                  <tr key={s.product_id}>
                    <td className="mono" style={{ fontWeight: 600 }}>{s.product_id} ({s.abc_xyz})</td>
                    <td className="mono">{s.available_units} u</td>
                    <td className="mono">{s.safety_stock} u</td>
                    <td className="mono">{s.reorder_point} u</td>
                    <td>
                      <span className={`pill ${s.reorder_qty > 0 ? "pill-amber" : "pill-emerald"}`}>
                        {s.action_label}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Markdown Planner */}
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div>
              <div className="card-title">Overstock Markdown Clearance Planner</div>
              <div className="card-subtitle">Uses monotonic price-sweep optimizer to clear stock at best margin</div>
            </div>
            <select className="select-input" value={selectedId} onChange={(e) => onSelectProduct(e.target.value)}>
              {products.map((p) => (
                <option key={p.product_id} value={p.product_id}>{p.product_id} — {p.name}</option>
              ))}
            </select>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr auto", gap: "10px", alignItems: "end" }}>
            <div className="explain-box" style={{ padding: "8px 10px" }}>
              <label style={{ fontSize: "11px", display: "block" }}>Target Clear Units</label>
              <input className="number-input mono" style={{ width: "100%" }} type="number" min={10} value={clearUnits} onChange={(e) => setClearUnits(e.target.value)} />
            </div>
            <div className="explain-box" style={{ padding: "8px 10px" }}>
              <label style={{ fontSize: "11px", display: "block" }}>Deadline (Days)</label>
              <input className="number-input mono" style={{ width: "100%" }} type="number" min={1} max={30} value={deadlineDays} onChange={(e) => setDeadlineDays(e.target.value)} />
            </div>
            <button className="btn btn-primary" onClick={() => runMarkdown(selectedId)} disabled={loadingMd}>
              <Sparkles size={13} /> Compute Plan
            </button>
          </div>

          {markdownPlan && (
            <>
              <div className="explain-box">
                <strong>Recommended Clearance:</strong>{" "}
                {markdownPlan.recommended_markdown
                  ? `${markdownPlan.recommended_markdown.discount_pct}% off → ${formatINR(markdownPlan.recommended_markdown.markdown_price)} (${markdownPlan.recommended_markdown.gross_margin_pct}% margin, clears ~${markdownPlan.recommended_markdown.est_cleared_in_deadline} u in ${markdownPlan.deadline_days}d)`
                  : "No feasible discount above margin floor."}
              </div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Clearance Phase</th>
                      <th>Discount</th>
                      <th>Markdown Price</th>
                      <th>Gross Margin</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(markdownPlan.schedule || []).map((st) => (
                      <tr key={st.phase}>
                        <td style={{ fontWeight: 600 }}>{st.phase}</td>
                        <td className="mono">{st.discount_pct}%</td>
                        <td className="mono" style={{ color: "var(--accent-cyan)", fontWeight: 700 }}>{formatINR(st.price)}</td>
                        <td className="mono">{st.margin_pct}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
