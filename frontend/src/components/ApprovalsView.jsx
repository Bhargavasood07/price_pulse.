import React, { useEffect, useState } from "react";
import { CheckCircle2, Download, Edit3, HelpCircle, XCircle } from "lucide-react";
import { exportRowsToCsv, fetchJson, formatINR, formatNumber } from "../api";

export default function ApprovalsView({
  history,
  onApproveId,
  onRejectId,
  onOpenShap,
  busyAction,
  canApprove,
  killSwitchActive,
}) {
  const [statusFilter, setStatusFilter] = useState("pending");
  const [recs, setRecs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [focusedIdx, setFocusedIdx] = useState(0);
  const [editingId, setEditingId] = useState(null);
  const [editPrice, setEditPrice] = useState("");

  const loadQueue = async () => {
    setLoading(true);
    try {
      const q = statusFilter === "all" ? "/recommendations" : `/recommendations?status=${statusFilter}`;
      const res = await fetchJson(q);
      setRecs(res.recommendations || []);
      setFocusedIdx(0);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadQueue();
  }, [statusFilter]);

  // Keyboard shortcuts: A = approve focused recommendation, R = reject focused recommendation
  useEffect(() => {
    const onKey = (e) => {
      const tag = document.activeElement?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select") return;
      const target = recs[focusedIdx];
      if (!target || target.status !== "pending_review" || !canApprove || busyAction) return;
      if (e.key === "a" || e.key === "A") {
        e.preventDefault();
        onApproveId(target, null).then(loadQueue);
      } else if (e.key === "r" || e.key === "R") {
        e.preventDefault();
        onRejectId(target).then(loadQueue);
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        setFocusedIdx((i) => Math.min(recs.length - 1, i + 1));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setFocusedIdx((i) => Math.max(0, i - 1));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [recs, focusedIdx, canApprove, busyAction]);

  const handleAction = async (fn, rec, customPrice = null) => {
    await fn(rec, customPrice);
    await loadQueue();
  };

  const handleExportCsv = () => {
    exportRowsToCsv(
      "pricepulse_audit_log.csv",
      history.map((h) => ({
        changed_at: h.changed_at,
        product_id: h.product_id,
        product_name: h.product_name,
        old_price: h.old_price,
        recommended_price: h.recommended_price,
        applied_price: h.applied_price,
        expected_demand: h.expected_demand ?? "",
        actual_demand: h.actual_demand ?? "",
        expected_profit: h.expected_profit ?? "",
        actual_profit: h.actual_profit ?? "",
        action: h.action,
        reason: h.reason,
      }))
    );
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">Pricing Approval Queue</div>
            <div className="card-subtitle">
              Shortcuts: <kbd className="mono">↑/↓</kbd> select row • <kbd className="mono">A</kbd> approve • <kbd className="mono">R</kbd> reject
            </div>
          </div>
          <div className="filter-pills">
            {[
              { id: "pending", label: "Pending Review" },
              { id: "approved", label: "Approved" },
              { id: "rejected", label: "Rejected" },
              { id: "all", label: "All" },
            ].map((f) => (
              <button
                key={f.id}
                className={`filter-pill ${statusFilter === f.id ? "active" : ""}`}
                onClick={() => setStatusFilter(f.id)}
              >
                {f.label}
              </button>
            ))}
          </div>
        </div>

        {loading && <div className="skeleton-pulse" style={{ height: "120px" }} />}

        {!loading && recs.length === 0 && (
          <div className="explain-box" style={{ textAlign: "center", padding: "24px" }}>
            No recommendations in &quot;{statusFilter}&quot; queue. Trigger an event or switch filter to inspect past decisions.
          </div>
        )}

        {!loading && recs.length > 0 && (
          <>
            {/* Desktop Table */}
            <div className="table-wrap desktop-only">
              <table>
                <thead>
                  <tr>
                    <th>Product</th>
                    <th>Current → Recommended</th>
                    <th>Expected Demand (90% CI)</th>
                    <th>Confidence</th>
                    <th>Guardrails</th>
                    <th>Status</th>
                    <th>Decision</th>
                  </tr>
                </thead>
                <tbody>
                  {recs.map((r, idx) => (
                    <tr
                      key={r.id}
                      className={idx === focusedIdx ? "selected-row" : ""}
                      onClick={() => setFocusedIdx(idx)}
                    >
                      <td>
                        <div style={{ fontWeight: 600 }}>{r.product_name}</div>
                        <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                          <span className="mono">{r.product_id}</span> • {r.model_version}
                        </div>
                      </td>
                      <td className="mono">
                        {formatINR(r.current_price)} →{" "}
                        <strong style={{ color: "var(--accent-cyan)" }}>{formatINR(r.recommended_price)}</strong>
                      </td>
                      <td className="mono">
                        {formatNumber(r.predicted_demand, 1)} u{" "}
                        <span style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                          [{formatNumber(r.pred_low ?? r.predicted_demand * 0.85, 0)}–{formatNumber(r.pred_high ?? r.predicted_demand * 1.15, 0)}]
                        </span>
                      </td>
                      <td>
                        <span className={`pill ${r.confidence_level === "High" ? "pill-emerald" : r.confidence_level === "Low" ? "pill-rose" : "pill-amber"}`}>
                          {r.confidence_level}
                        </span>
                      </td>
                      <td style={{ fontSize: "11.5px", color: "var(--accent-emerald)" }}>{r.guardrail_status}</td>
                      <td>
                        <span className={`pill ${r.status === "approved" ? "pill-emerald" : r.status === "rejected" ? "pill-rose" : "pill-amber"}`}>
                          {r.status.replace("_", " ")}
                        </span>
                      </td>
                      <td>
                        {editingId === r.id ? (
                          <div style={{ display: "flex", gap: "4px" }}>
                            <input
                              type="number"
                              className="number-input mono"
                              style={{ width: "80px", padding: "4px 6px" }}
                              value={editPrice}
                              onChange={(e) => setEditPrice(e.target.value)}
                            />
                            <button
                              className="btn btn-emerald"
                              style={{ padding: "4px 8px" }}
                              onClick={() => {
                                handleAction(onApproveId, r, Number(editPrice));
                                setEditingId(null);
                              }}
                            >
                              Save
                            </button>
                            <button className="btn" style={{ padding: "4px 7px" }} onClick={() => setEditingId(null)}>
                              ×
                            </button>
                          </div>
                        ) : (
                          <div style={{ display: "flex", gap: "5px" }}>
                            <button
                              className="btn btn-emerald"
                              style={{ padding: "4px 8px" }}
                              disabled={!canApprove || busyAction || killSwitchActive}
                              onClick={() => handleAction(onApproveId, r)}
                            >
                              <CheckCircle2 size={12} /> Approve
                            </button>
                            <button
                              className="btn"
                              style={{ padding: "4px 7px" }}
                              disabled={!canApprove || busyAction || killSwitchActive}
                              onClick={() => {
                                setEditingId(r.id);
                                setEditPrice(String(r.recommended_price));
                              }}
                              title="Edit price"
                            >
                              <Edit3 size={12} />
                            </button>
                            <button
                              className="btn btn-rose"
                              style={{ padding: "4px 7px" }}
                              disabled={!canApprove || busyAction}
                              onClick={() => handleAction(onRejectId, r)}
                            >
                              <XCircle size={12} />
                            </button>
                            <button className="btn" style={{ padding: "4px 7px" }} onClick={() => onOpenShap(r.id)} title="Inspect SHAP">
                              <HelpCircle size={12} />
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Mobile Approval Cards */}
            <div className="mobile-only">
              {recs.map((r) => (
                <div className="explain-box" key={r.id} style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <strong>{r.product_name}</strong>
                    <span className="pill pill-cyan">{r.confidence_level}</span>
                  </div>
                  <div className="mono" style={{ fontSize: "14px" }}>
                    {formatINR(r.current_price)} → <strong style={{ color: "var(--accent-cyan)" }}>{formatINR(r.recommended_price)}</strong>
                  </div>
                  <div style={{ fontSize: "11.5px", color: "var(--accent-emerald)" }}>{r.guardrail_status}</div>
                  <div style={{ display: "flex", gap: "8px" }}>
                    <button
                      className="btn btn-emerald"
                      style={{ flex: 1, justifyContent: "center" }}
                      disabled={!canApprove || busyAction || killSwitchActive}
                      onClick={() => handleAction(onApproveId, r)}
                    >
                      Approve
                    </button>
                    <button
                      className="btn btn-rose"
                      style={{ flex: 1, justifyContent: "center" }}
                      disabled={!canApprove || busyAction}
                      onClick={() => handleAction(onRejectId, r)}
                    >
                      Reject
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </div>

      {/* Audit Log with Expected vs Actual & CSV Export */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">Pricing Audit Log (Expected vs Actual Outcomes)</div>
            <div className="card-subtitle">
              Separates recommended vs applied prices and tracks realized post-approval demand & profit
            </div>
          </div>
          <button className="btn" onClick={handleExportCsv} disabled={history.length === 0}>
            <Download size={13} /> Export CSV
          </button>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Product</th>
                <th>Old → Applied (Rec)</th>
                <th>Expected vs Actual Units</th>
                <th>Expected vs Actual Profit</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {history.length === 0 ? (
                <tr>
                  <td colSpan={6} style={{ textAlign: "center", color: "var(--text-muted)" }}>
                    No approvals recorded yet. Approve or reject a recommendation above to build the audit trail.
                  </td>
                </tr>
              ) : (
                history.map((h) => (
                  <tr key={h.id}>
                    <td className="mono" style={{ fontSize: "11px" }}>{String(h.changed_at).replace("T", " ").slice(0, 19)}</td>
                    <td style={{ fontWeight: 600 }}>{h.product_name}</td>
                    <td className="mono">
                      {formatINR(h.old_price)} → <strong style={{ color: "var(--accent-cyan)" }}>{formatINR(h.applied_price)}</strong>{" "}
                      <span style={{ fontSize: "11px", color: "var(--text-muted)" }}>(Rec {formatINR(h.recommended_price)})</span>
                    </td>
                    <td className="mono">
                      {h.expected_demand !== null ? `${formatNumber(h.expected_demand, 1)} u` : "—"} vs{" "}
                      <strong style={{ color: h.actual_demand !== null ? "var(--accent-emerald)" : "var(--text-muted)" }}>
                        {h.actual_demand !== null ? `${formatNumber(h.actual_demand, 1)} u` : "Pending next tick"}
                      </strong>
                    </td>
                    <td className="mono">
                      {h.expected_profit !== null ? formatINR(h.expected_profit) : "—"} vs{" "}
                      <strong style={{ color: h.actual_profit !== null ? "var(--accent-emerald)" : "var(--text-muted)" }}>
                        {h.actual_profit !== null ? formatINR(h.actual_profit) : "Pending"}
                      </strong>
                    </td>
                    <td>
                      <span className={`pill ${h.action === "rejected" ? "pill-rose" : "pill-emerald"}`}>{h.action}</span>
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
