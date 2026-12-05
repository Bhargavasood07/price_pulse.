import React, { useMemo, useState } from "react";
import { AlertOctagon, AlertTriangle, ArrowRight, CheckCircle2, Info } from "lucide-react";

export default function AlertsView({ alerts, onOpenDetail }) {
  const [severityFilter, setSeverityFilter] = useState("all");

  const filtered = useMemo(() => {
    if (severityFilter === "all") return alerts;
    return alerts.filter((a) => a.severity === severityFilter);
  }, [alerts, severityFilter]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">Prioritized Alerts Inbox</div>
            <div className="card-subtitle">
              Real-time stockout risks, overstock flags, demand spikes, competitor drops & model drift
            </div>
          </div>
          <div className="filter-pills">
            {["all", "critical", "warning", "info"].map((sev) => (
              <button
                key={sev}
                className={`filter-pill ${severityFilter === sev ? "active" : ""}`}
                onClick={() => setSeverityFilter(sev)}
              >
                {sev.toUpperCase()}
              </button>
            ))}
          </div>
        </div>

        {filtered.length === 0 ? (
          <div className="explain-box" style={{ display: "flex", alignItems: "center", gap: "8px", padding: "20px" }}>
            <CheckCircle2 size={16} color="var(--accent-emerald)" />
            No alerts matching filter &quot;{severityFilter}&quot;. All monitored products are operating within healthy thresholds.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
            {filtered.map((a) => {
              const Icon = a.severity === "critical" ? AlertOctagon : a.severity === "warning" ? AlertTriangle : Info;
              const pillCls = a.severity === "critical" ? "pill-rose" : a.severity === "warning" ? "pill-amber" : "pill-cyan";
              return (
                <div
                  key={a.id}
                  className="explain-box"
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    flexWrap: "wrap",
                    gap: "12px",
                    borderColor:
                      a.severity === "critical"
                        ? "rgba(244,63,94,0.45)"
                        : a.severity === "warning"
                        ? "rgba(245,158,11,0.45)"
                        : undefined,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "flex-start", gap: "10px", flex: 1 }}>
                    <Icon
                      size={18}
                      color={a.severity === "critical" ? "var(--accent-rose)" : a.severity === "warning" ? "var(--accent-amber)" : "var(--accent-cyan)"}
                      style={{ marginTop: "2px", flexShrink: 0 }}
                    />
                    <div>
                      <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap", marginBottom: "4px" }}>
                        <span className={`pill ${pillCls}`}>{a.type}</span>
                        <span className="mono pill pill-violet">{a.metric}</span>
                        <strong style={{ color: "var(--text-primary)" }}>{a.title}</strong>
                      </div>
                      <div style={{ fontSize: "12px", color: "var(--text-secondary)" }}>
                        <strong>Suggested Action:</strong> {a.suggested_action}
                      </div>
                    </div>
                  </div>
                  <button className="btn btn-primary" onClick={() => onOpenDetail(a.product_id)}>
                    Inspect {a.product_id} <ArrowRight size={13} />
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
