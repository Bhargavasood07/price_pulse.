import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  ShoppingCart,
  Sparkles,
  XCircle,
} from "lucide-react";
import { fetchJson, formatINR, formatNumber } from "../api";

function StatusBadge({ status }) {
  const s = (status || "").toUpperCase();
  const cls =
    s === "FRESH" || s === "PASSED" || s === "STABLE"
      ? "pill-emerald"
      : s === "AGING" || s === "FALLBACK" || s === "MODERATE_CHURN"
      ? "pill-amber"
      : s === "DUPLICATE_IGNORED"
      ? "pill-cyan"
      : "pill-rose";
  return <span className={`pill ${cls}`}>{s}</span>;
}

function formatAge(seconds) {
  if (seconds === null || seconds === undefined) return "N/A";
  const sec = Math.round(Number(seconds));
  if (sec < 60) return `${sec}s ago`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m ago`;
  return `${(sec / 3600).toFixed(1)}h ago`;
}

export default function ReliabilityView({ products, selectedId, onSelectProduct, onRefreshGlobal, onToast }) {
  const [reliability, setReliability] = useState(null);
  const [sysPerf, setSysPerf] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busyTest, setBusyTest] = useState(null);
  const [lastResult, setLastResult] = useState(null);

  const loadReliability = useCallback(async () => {
    try {
      const [rel, perf] = await Promise.all([
        fetchJson("/reliability/status"),
        fetchJson("/analytics/system-performance"),
      ]);
      setReliability(rel);
      setSysPerf(perf);
    } catch (err) {
      onToast(`Reliability fetch error: ${err.message}`);
    } finally {
      setLoading(false);
    }
  }, [onToast]);

  useEffect(() => {
    loadReliability();
  }, [loadReliability]);

  const runShowcaseTest = async (action) => {
    setBusyTest(action);
    try {
      const res = await fetchJson("/reliability/simulate-test", {
        method: "POST",
        body: JSON.stringify({ action, product_id: selectedId }),
      });
      setLastResult(res);
      await loadReliability();
      if (onRefreshGlobal) await onRefreshGlobal();
      onToast(res.message || `Executed ${action}`);
    } catch (err) {
      onToast(`Test error: ${err.message}`);
    } finally {
      setBusyTest(null);
    }
  };

  if (loading && !reliability) {
    return <div className="card">Loading Data Reliability & Real-Time Performance telemetry...</div>;
  }

  const streams = reliability?.streams || [];
  const compTrust = reliability?.competitor_trust || [];
  const recentEvents = reliability?.recent_events || [];
  const summary = reliability?.summary || {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
      {/* Four-Stage Decision Architecture Banner */}
      <div className="card" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
        <div className="card-header" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <ShieldCheck size={18} color="var(--accent-emerald)" />
            <div>
              <div className="card-title">Data Reliability Engine & 4-Stage Pricing Safety Gate</div>
              <div className="card-subtitle">
                Verifies freshness, blocks duplicates & impossible values, and holds price if critical competitor feeds go stale
              </div>
            </div>
          </div>
          <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
            <span className={`pill ${summary.stale_competitor_skus > 0 ? "pill-amber" : "pill-emerald"}`}>
              {summary.fresh_streams || 0}/{summary.total_streams || 5} STREAMS FRESH
            </span>
            <button className="btn" onClick={loadReliability}>
              <RefreshCw size={13} /> Refresh
            </button>
          </div>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: "10px" }}>
          {[
            { step: "1. Live Streams", desc: "Sales webhooks, competitor APIs, inventory, storefront events & weather" },
            { step: "2. Reliability Gate", desc: "Idempotency check, schema/price bounds, freshness TTL (<30m)" },
            { step: "3. Business Constraints", desc: "MRP cap, GST-inclusive margin floor, daily cooldown & stock limits" },
            { step: "4. Human Approval", desc: "Approve/Reject queue + Kill Switch + audit trail & realized feedback" },
          ].map((s) => (
            <div key={s.step} className="explain-box">
              <div style={{ fontWeight: 700, fontSize: "12px", color: "var(--accent-cyan)", marginBottom: "4px" }}>{s.step}</div>
              <div style={{ fontSize: "11.5px", color: "var(--text-secondary)", lineHeight: 1.4 }}>{s.desc}</div>
            </div>
          ))}
        </div>
      </div>

      {/* 5 Real-Time System Performance Metrics */}
      {sysPerf && (
        <div className="kpi-grid">
          <div className="kpi-card">
            <div className="kpi-label">1. Data Freshness</div>
            <div className="kpi-value mono">{sysPerf.data_freshness.fresh_streams_pct}%</div>
            <div className="kpi-sub">
              Trusted competitors: <strong>{sysPerf.data_freshness.trusted_competitor_skus_pct}%</strong> • Stale SKUs:{" "}
              <strong>{sysPerf.data_freshness.stale_competitor_skus}</strong>
            </div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">2. Event Processing Latency</div>
            <div className="kpi-value mono">{sysPerf.event_processing_latency.avg_ms} ms</div>
            <div className="kpi-sub">
              p95: <strong>{sysPerf.event_processing_latency.p95_ms} ms</strong> • Dedup:{" "}
              <strong>{sysPerf.event_processing_latency.duplicates_prevented}</strong> • Rejected:{" "}
              <strong>{sysPerf.event_processing_latency.rejected_events}</strong>
            </div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">3. Prediction Error (Walk-Forward)</div>
            <div className="kpi-value mono">MAE {sysPerf.prediction_error.mae ?? "—"}</div>
            <div className="kpi-sub">
              RMSE {sysPerf.prediction_error.rmse ?? "—"} • R² {sysPerf.prediction_error.r2 ?? "—"}
            </div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">4. Recommendation Stability</div>
            <div className="kpi-value mono">±{sysPerf.recommendation_stability.mean_price_step_pct}%</div>
            <div className="kpi-sub">
              <StatusBadge status={sysPerf.recommendation_stability.status} /> • 24h changes:{" "}
              {sysPerf.recommendation_stability.approved_changes_24h}
            </div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">5. Constraint Violation Rate</div>
            <div className="kpi-value mono" style={{ color: "var(--accent-emerald)" }}>
              {sysPerf.constraint_violation_rate.violation_rate_pct}%
            </div>
            <div className="kpi-sub">
              {sysPerf.constraint_violation_rate.violations_detected} violations across{" "}
              {sysPerf.constraint_violation_rate.checked_recommendations} recs
            </div>
          </div>
        </div>
      )}

      {/* Interactive Data Reliability Lab */}
      <div className="card" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
        <div className="card-header" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <Sparkles size={17} color="var(--accent-cyan)" />
            <div>
              <div className="card-title">Interactive Reliability & Webhook Defense Lab</div>
              <div className="card-subtitle">
                Test stale-feed safety holds, idempotent duplicate blocking, impossible-price rejection, and storefront funnel events
              </div>
            </div>
          </div>
          <select className="select-input" value={selectedId} onChange={(e) => onSelectProduct(e.target.value)}>
            {products.map((p) => (
              <option key={p.product_id} value={p.product_id}>
                {p.product_id} — {p.name}
              </option>
            ))}
          </select>
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: "10px" }}>
          <button className="btn btn-amber" onClick={() => runShowcaseTest("stale_competitor")} disabled={busyTest !== null}>
            <Clock size={14} /> {busyTest === "stale_competitor" ? "Testing..." : "Simulate Stale Competitor (3h old)"}
          </button>
          <button className="btn btn-emerald" onClick={() => runShowcaseTest("refresh_competitor")} disabled={busyTest !== null}>
            <CheckCircle2 size={14} /> {busyTest === "refresh_competitor" ? "Refreshing..." : "Restore Fresh Competitor Feed"}
          </button>
          <button className="btn btn-primary" onClick={() => runShowcaseTest("duplicate_event")} disabled={busyTest !== null}>
            <ShieldAlert size={14} /> {busyTest === "duplicate_event" ? "Sending..." : "Test Duplicate Event (Idempotency)"}
          </button>
          <button className="btn btn-rose" onClick={() => runShowcaseTest("invalid_price")} disabled={busyTest !== null}>
            <XCircle size={14} /> {busyTest === "invalid_price" ? "Validating..." : "Test Impossible Price (-₹50)"}
          </button>
          <button className="btn" onClick={() => runShowcaseTest("customer_burst")} disabled={busyTest !== null}>
            <ShoppingCart size={14} /> {busyTest === "customer_burst" ? "Sending..." : "Emit Storefront Funnel Burst"}
          </button>
        </div>

        {lastResult && (
          <div className="explain-box" style={{ borderColor: "var(--accent-cyan)", fontSize: "12.5px" }}>
            <strong>Latest Test Result:</strong> {lastResult.message || JSON.stringify(lastResult)}
          </div>
        )}
      </div>

      {/* 5-Stream Reliability Matrix + Competitor Trust Table */}
      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <Activity size={17} color="var(--accent-cyan)" />
              <div>
                <div className="card-title">5 Independent Data Streams</div>
                <div className="card-subtitle">Freshness targets, source provenance & validation status</div>
              </div>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Stream</th>
                  <th>Source</th>
                  <th>Age</th>
                  <th>Validation</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {streams.map((st) => (
                  <tr key={st.stream}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{st.stream}</div>
                      <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>{st.signals}</div>
                    </td>
                    <td className="mono" style={{ fontSize: "11.5px" }}>{st.source}</td>
                    <td className="mono">{formatAge(st.age_seconds)}</td>
                    <td><StatusBadge status={st.validation_status} /></td>
                    <td><StatusBadge status={st.data_status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <AlertTriangle size={17} color="var(--accent-amber)" />
              <div>
                <div className="card-title">Competitor Feed Trust & Storefront Funnel</div>
                <div className="card-subtitle">Stale or out-of-stock feeds are excluded & trigger Safety Hold</div>
              </div>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>SKU</th>
                  <th>Competitor</th>
                  <th>Age / Source</th>
                  <th>5m Funnel</th>
                  <th>Trust</th>
                </tr>
              </thead>
              <tbody>
                {compTrust.map((c) => (
                  <tr key={c.product_id}>
                    <td>
                      <div className="mono" style={{ fontWeight: 600 }}>{c.product_id}</div>
                      <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>{c.product_name}</div>
                    </td>
                    <td className="mono">
                      {c.raw_price ? formatINR(c.raw_price) : "—"}
                      <div style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>{c.competitor_name}</div>
                    </td>
                    <td style={{ fontSize: "11px" }}>
                      <div className="mono">{formatAge(c.age_seconds)}</div>
                      <div className="mono" style={{ color: "var(--text-muted)" }}>{c.source}</div>
                    </td>
                    <td className="mono" style={{ fontSize: "11px" }}>
                      {c.customer_funnel?.views_5m || 0}v / {c.customer_funnel?.cart_adds_5m || 0}c / {c.customer_funnel?.purchases_5m || 0}p
                      <div style={{ color: "var(--text-muted)" }}>CVR {formatNumber(c.customer_funnel?.conversion_rate_pct || 0, 1)}%</div>
                    </td>
                    <td>
                      <StatusBadge status={c.data_status} />
                      <div style={{ fontSize: "10.5px", color: c.trusted ? "var(--accent-emerald)" : "var(--accent-rose)", marginTop: "3px" }}>
                        {c.trusted ? "Trusted" : "Excluded"}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* Idempotent Event Audit Ledger */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">Standardized Event Audit Ledger (`ingested_events`)</div>
            <div className="card-subtitle">Every inbound webhook & event stamped with event_id, source, processing latency & validation result</div>
          </div>
          <span className="pill mono">{recentEvents.length} recent</span>
        </div>
        <div className="table-wrap" style={{ maxHeight: "290px", overflowY: "auto" }}>
          <table>
            <thead>
              <tr>
                <th>Event ID</th>
                <th>Type</th>
                <th>SKU</th>
                <th>Source</th>
                <th>Latency</th>
                <th>Validation</th>
                <th>Data Status</th>
                <th>Notes</th>
              </tr>
            </thead>
            <tbody>
              {recentEvents.length === 0 ? (
                <tr>
                  <td colSpan={8} style={{ textAlign: "center", color: "var(--text-muted)" }}>
                    No webhook or storefront events recorded yet — click a test button above or POST to `/events/*` or `/webhooks/shopify`.
                  </td>
                </tr>
              ) : (
                recentEvents.map((ev) => (
                  <tr key={ev.event_id}>
                    <td className="mono" style={{ fontSize: "11.5px" }}>{ev.event_id}</td>
                    <td className="mono">{ev.event_type}</td>
                    <td className="mono">{ev.product_id}</td>
                    <td className="mono" style={{ fontSize: "11.5px" }}>{ev.source}</td>
                    <td className="mono">{ev.processing_ms} ms</td>
                    <td><StatusBadge status={ev.validation_status} /></td>
                    <td><StatusBadge status={ev.data_status} /></td>
                    <td style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>{ev.rejection_reason || "Validated"}</td>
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
