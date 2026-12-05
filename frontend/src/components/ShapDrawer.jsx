import React, { useEffect, useState } from "react";
import { CheckCircle2, Cpu, ShieldCheck, X } from "lucide-react";
import { fetchJson } from "../api";

export default function ShapDrawer({ recommendationId, onClose }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!recommendationId) return;
    let active = true;
    setLoading(true);
    setError(null);
    fetchJson(`/recommendations/${recommendationId}/explain`)
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) setError(err.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [recommendationId]);

  if (!recommendationId) return null;

  const maxAbs = Math.max(
    1,
    ...(data?.shap_drivers || []).map((d) => Math.abs(Number(d.impact || 0)))
  );

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div>
            <div className="card-title">SHAP & Guardrail Explanation</div>
            <div className="card-subtitle">
              Recommendation #{recommendationId} {data ? `• ${data.product_name}` : ""}
            </div>
          </div>
          <button className="btn" onClick={onClose} aria-label="Close drawer">
            <X size={15} />
          </button>
        </div>

        {loading && <div className="skeleton-pulse" style={{ height: "140px" }} />}

        {error && (
          <div className="alert-banner">
            <span>Unable to load explanation: {error}</span>
          </div>
        )}

        {data && !loading && (
          <>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
              <span className="pill pill-violet">
                <Cpu size={12} /> {data.model_version}
              </span>
              <span className="pill pill-cyan">Confidence: {data.confidence_level}</span>
              <span className="pill pill-emerald">
                <ShieldCheck size={12} /> {data.guardrail_status}
              </span>
            </div>

            <div className="explain-box">
              <div style={{ fontWeight: 600, color: "var(--text-primary)", marginBottom: "6px" }}>
                Optimizer Decision Rationale
              </div>
              <div>{data.explanation}</div>
              {data.constraint_notes && (
                <div style={{ marginTop: "8px", fontSize: "11px", color: "var(--text-muted)" }}>
                  {data.constraint_notes}
                </div>
              )}
            </div>

            <div>
              <div style={{ fontSize: "12.5px", fontWeight: 700, marginBottom: "10px" }}>
                Local SHAP Feature Attributions
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: "9px" }}>
                {(data.shap_drivers || []).map((d) => {
                  const pct = Math.min(100, Math.round((Math.abs(d.impact) / maxAbs) * 100));
                  const pos = d.impact >= 0;
                  return (
                    <div key={d.feature} className="explain-box" style={{ padding: "9px 11px" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "5px" }}>
                        <span className="mono" style={{ fontWeight: 600 }}>{d.feature}</span>
                        <span
                          className="mono"
                          style={{ color: pos ? "var(--accent-emerald)" : "var(--accent-rose)", fontWeight: 700 }}
                        >
                          {pos ? "+" : ""}
                          {d.impact}
                        </span>
                      </div>
                      <div style={{ height: "6px", borderRadius: "999px", background: "var(--border)", overflow: "hidden" }}>
                        <div
                          style={{
                            width: `${pct}%`,
                            height: "100%",
                            background: pos ? "var(--accent-emerald)" : "var(--accent-rose)",
                          }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            {data.guardrail_config && Object.keys(data.guardrail_config).length > 0 && (
              <div className="explain-box">
                <div style={{ fontWeight: 600, color: "var(--text-primary)", marginBottom: "6px", display: "flex", alignItems: "center", gap: "6px" }}>
                  <CheckCircle2 size={14} color="var(--accent-emerald)" /> Versioned Guardrail Config
                </div>
                <div className="mono" style={{ fontSize: "11.5px", display: "grid", gridTemplateColumns: "1fr 1fr", gap: "4px" }}>
                  <span>MRP: ₹{data.guardrail_config.mrp}</span>
                  <span>Min Floor: ₹{data.guardrail_config.min_price}</span>
                  <span>Margin Floor: {Math.round((data.guardrail_config.margin_floor_pct || 0.08) * 100)}%</span>
                  <span>Max Step: ±{Math.round((data.guardrail_config.max_change_pct || 0.15) * 100)}%</span>
                </div>
              </div>
            )}
          </>
        )}
      </aside>
    </div>
  );
}
