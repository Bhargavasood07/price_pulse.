import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertOctagon,
  Database,
  Download,
  KeyRound,
  Lock,
  LogOut,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Terminal,
  Unlock,
} from "lucide-react";
import { exportRowsToCsv, fetchJson, setAdminToken } from "../api";

export default function AdminView({
  adminAuth,
  onAuthChange,
  killSwitchActive,
  onToggleKillSwitch,
  onRetrain,
  onSystemReset,
  onToast,
}) {
  const [username, setUsername] = useState("admin");
  const [pin, setPin] = useState("");
  const [loginError, setLoginError] = useState(null);
  const [loggingIn, setLoggingIn] = useState(false);

  const [adminOverview, setAdminOverview] = useState(null);
  const [eventsLog, setEventsLog] = useState([]);
  const [loadingAdmin, setLoadingAdmin] = useState(false);
  const [confirmReseed, setConfirmReseed] = useState(false);
  const [busyOp, setBusyOp] = useState(null);

  const isAuthed = Boolean(adminAuth?.authenticated);

  const loadAdminData = useCallback(async () => {
    if (!isAuthed) return;
    setLoadingAdmin(true);
    try {
      const [ov, ev] = await Promise.all([
        fetchJson("/admin/overview"),
        fetchJson("/admin/events-log?limit=25"),
      ]);
      setAdminOverview(ov);
      setEventsLog(ev.events || []);
    } catch (err) {
      if (String(err.message).toLowerCase().includes("admin") || String(err.message).includes("401") || String(err.message).includes("403")) {
        setAdminToken("");
        onAuthChange({ authenticated: false, admin_user: null, expires_at: null });
      }
      onToast(`Admin fetch error: ${err.message}`);
    } finally {
      setLoadingAdmin(false);
    }
  }, [isAuthed, onAuthChange, onToast]);

  useEffect(() => {
    loadAdminData();
  }, [loadAdminData, killSwitchActive]);

  const handleLogin = async (e) => {
    e.preventDefault();
    setLoginError(null);
    setLoggingIn(true);
    try {
      const res = await fetchJson("/admin/auth/login", {
        method: "POST",
        body: JSON.stringify({ username: username.trim(), pin }),
      });
      setAdminToken(res.access_token);
      setPin("");
      onAuthChange({
        authenticated: true,
        admin_user: res.admin_user,
        expires_at: Math.floor(Date.now() / 1000) + (res.expires_in || 43200),
      });
      onToast(`Admin session unlocked (${res.admin_user})`);
    } catch (err) {
      setLoginError(err.message || "Authentication failed");
    } finally {
      setLoggingIn(false);
    }
  };

  const handleLogout = async () => {
    setBusyOp("logout");
    try {
      await fetchJson("/admin/auth/logout", { method: "POST" });
    } catch {
      // clear local token regardless
    } finally {
      setAdminToken("");
      setAdminOverview(null);
      setEventsLog([]);
      setConfirmReseed(false);
      onAuthChange({ authenticated: false, admin_user: null, expires_at: null });
      onToast("Admin session locked & token revoked");
      setBusyOp(null);
    }
  };

  const handleExportAudit = async (format) => {
    setBusyOp("export");
    try {
      const data = await fetchJson("/admin/audit-export");
      if (format === "csv") {
        exportRowsToCsv("pricepulse_admin_pricing_audit.csv", data.pricing_history || []);
        onToast(`Exported ${data.history_count} pricing audit rows as CSV`);
      } else {
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.setAttribute("download", "pricepulse_admin_governance_export.json");
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
        onToast(`Exported full governance snapshot (${data.recommendations_count} recs)`);
      }
    } catch (err) {
      onToast(`Export error: ${err.message}`);
    } finally {
      setBusyOp(null);
    }
  };

  const handleReseed = async () => {
    setBusyOp("reseed");
    try {
      const res = await fetchJson("/admin/system/reseed", { method: "POST" });
      setConfirmReseed(false);
      if (onSystemReset) await onSystemReset(res);
      await loadAdminData();
      onToast("Database reset & synthetic market reseeded cleanly");
    } catch (err) {
      onToast(`Reseed error: ${err.message}`);
    } finally {
      setBusyOp(null);
    }
  };

  if (!isAuthed) {
    return (
      <div style={{ display: "flex", justifyContent: "center", paddingTop: "24px" }}>
        <div className="card" style={{ maxWidth: "460px", width: "100%", display: "flex", flexDirection: "column", gap: "16px" }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
              <Lock size={20} color="var(--accent-rose)" />
              <div>
                <div className="card-title">Admin Console — Authentication Required</div>
                <div className="card-subtitle">
                  Protected by HMAC-SHA256 Bearer Token verification on FastAPI
                </div>
              </div>
            </div>
            <span className="pill pill-rose">LOCKED</span>
          </div>

          <div className="explain-box" style={{ fontSize: "12px", lineHeight: 1.5 }}>
            Only an authenticated Administrator can access database telemetry, kill switch governance,
            per-SKU guardrails, audit exports, raw JSONL event logs, or system reseed controls.
          </div>

          <form onSubmit={handleLogin} style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
            <div className="explain-box">
              <label htmlFor="admin-username" style={{ display: "block", fontSize: "11px", marginBottom: "6px" }}>
                Admin Username
              </label>
              <input
                id="admin-username"
                className="number-input mono"
                style={{ width: "100%", textAlign: "left" }}
                type="text"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                required
              />
            </div>

            <div className="explain-box">
              <label htmlFor="admin-pin" style={{ display: "block", fontSize: "11px", marginBottom: "6px" }}>
                Admin PIN / Passphrase
              </label>
              <input
                id="admin-pin"
                className="number-input mono"
                style={{ width: "100%", textAlign: "left" }}
                type="password"
                placeholder="Enter Admin PIN"
                value={pin}
                onChange={(e) => setPin(e.target.value)}
                autoComplete="current-password"
                required
              />
            </div>

            {loginError && (
              <div
                className="explain-box"
                style={{
                  borderColor: "var(--accent-rose)",
                  color: "var(--accent-rose)",
                  fontSize: "12px",
                }}
              >
                {loginError}
              </div>
            )}

            <button className="btn btn-primary" type="submit" disabled={loggingIn}>
              <KeyRound size={15} />
              {loggingIn ? "Verifying Credentials..." : "Unlock Admin Console"}
            </button>
          </form>

          <div style={{ fontSize: "11.5px", color: "var(--text-muted)", borderTop: "1px solid var(--border)", paddingTop: "10px" }}>
            Local demo credentials: <code className="mono">admin</code> / <code className="mono">admin2026</code> (override via{" "}
            <code className="mono">PRICEPULSE_ADMIN_PIN</code> env var).
          </div>
        </div>
      </div>
    );
  }

  const tables = adminOverview?.tables || {};
  const stream = adminOverview?.stream || {};
  const cache = adminOverview?.cache || {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
      {/* Authenticated Session Header */}
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "12px" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
          <Unlock size={18} color="var(--accent-emerald)" />
          <div>
            <div className="card-title" style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              Privileged Admin Control Center
              <span className="pill pill-emerald">AUTHENTICATED: {adminAuth.admin_user?.toUpperCase()}</span>
            </div>
            <div className="card-subtitle">
              HMAC-SHA256 bearer session active • Server-enforced privilege checks enabled
            </div>
          </div>
        </div>
        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
          <button className="btn" onClick={loadAdminData} disabled={loadingAdmin}>
            <RefreshCw size={14} /> {loadingAdmin ? "Refreshing..." : "Refresh Telemetry"}
          </button>
          <button className="btn btn-rose" onClick={handleLogout} disabled={busyOp === "logout"}>
            <LogOut size={14} /> Sign Out Admin
          </button>
        </div>
      </div>

      {/* Telemetry KPIs */}
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Database Records</div>
          <div className="kpi-value mono">{(tables.sales || 0).toLocaleString("en-IN")}</div>
          <div className="kpi-sub">
            {tables.products || 0} SKUs • {tables.recommendations || 0} Recs • {tables.pricing_history || 0} Audit rows
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Analytics Cache</div>
          <div className="kpi-value mono">v{cache.data_version ?? 0}</div>
          <div className="kpi-sub">
            Monitoring warm: <strong>{cache.monitoring_cached ? "YES" : "COLD"}</strong> • Sim runs: {tables.simulator_runs || 0}
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Live Engine & WebSockets</div>
          <div className="kpi-value mono">{stream.connected_ws_clients ?? 0} WS</div>
          <div className="kpi-sub">
            Stream: {stream.running ? "RUNNING" : "PAUSED"} • Tick #{stream.tick_count ?? 0} • {stream.events_jsonl_lines ?? 0} JSONL
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Governance Freeze</div>
          <div className="kpi-value mono" style={{ color: killSwitchActive ? "var(--accent-rose)" : "var(--accent-emerald)" }}>
            {killSwitchActive ? "FROZEN" : "ARMED"}
          </div>
          <div className="kpi-sub">Global Kill Switch & Price Guardrails</div>
        </div>
      </div>

      {/* Operations + Audit Export */}
      <div className="grid-2">
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <ShieldCheck size={17} color="var(--accent-cyan)" />
              <div>
                <div className="card-title">System Governance & Model Operations</div>
                <div className="card-subtitle">Admin-only actions protected by bearer verification</div>
              </div>
            </div>
          </div>

          <div style={{ display: "flex", flexWrap: "wrap", gap: "10px" }}>
            <button
              className={`btn ${killSwitchActive ? "btn-emerald" : "btn-rose"}`}
              onClick={onToggleKillSwitch}
            >
              <AlertOctagon size={14} />
              {killSwitchActive ? "Release Kill Switch" : "Engage Kill Switch"}
            </button>

            <button className="btn btn-primary" onClick={onRetrain}>
              <Activity size={14} />
              Force Retrain Models
            </button>
          </div>

          <div style={{ display: "flex", flexWrap: "wrap", gap: "10px", paddingTop: "6px", borderTop: "1px solid var(--border)" }}>
            <button className="btn" onClick={() => handleExportAudit("json")} disabled={busyOp === "export"}>
              <Download size={14} /> Export Governance JSON
            </button>
            <button className="btn" onClick={() => handleExportAudit("csv")} disabled={busyOp === "export"}>
              <Download size={14} /> Export Pricing Audit CSV
            </button>
          </div>
        </div>

        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <Database size={17} color="var(--accent-amber)" />
              <div>
                <div className="card-title">Database & Simulator Lifecycle</div>
                <div className="card-subtitle">Restore baseline synthetic catalog and clear approval/simulator tables</div>
              </div>
            </div>
            <span className="pill pill-amber">DESTRUCTIVE</span>
          </div>

          <div className="explain-box" style={{ fontSize: "12px" }}>
            Reseeding drops runtime edits, re-generates the 8-SKU catalog & 90-day chronological sales history, clears stale caches, and runs a fresh batch optimization pass.
          </div>

          {!confirmReseed ? (
            <button className="btn btn-amber" style={{ alignSelf: "flex-start" }} onClick={() => setConfirmReseed(true)}>
              <RotateCcw size={14} /> Reset & Reseed Database...
            </button>
          ) : (
            <div style={{ display: "flex", gap: "10px", alignItems: "center", flexWrap: "wrap" }}>
              <button className="btn btn-rose" onClick={handleReseed} disabled={busyOp === "reseed"}>
                <RotateCcw size={14} /> {busyOp === "reseed" ? "Reseeding..." : "Confirm Full Reset"}
              </button>
              <button className="btn" onClick={() => setConfirmReseed(false)} disabled={busyOp === "reseed"}>
                Cancel
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Live JSONL Stream Inspector */}
      <div className="card">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <Terminal size={17} color="var(--accent-cyan)" />
            <div>
              <div className="card-title">Raw System Event Log (`data/events.jsonl`)</div>
              <div className="card-subtitle">Latest 25 structured simulator & shock records persisted to disk</div>
            </div>
          </div>
          <span className="pill mono">{eventsLog.length} shown</span>
        </div>

        <div className="table-wrap" style={{ maxHeight: "320px", overflowY: "auto" }}>
          <table>
            <thead>
              <tr>
                <th>Tick</th>
                <th>Timestamp</th>
                <th>Type</th>
                <th>SKU</th>
                <th>Payload Summary</th>
              </tr>
            </thead>
            <tbody>
              {eventsLog.length === 0 ? (
                <tr>
                  <td colSpan={5} style={{ textAlign: "center", color: "var(--text-muted)" }}>
                    No JSONL event records captured yet.
                  </td>
                </tr>
              ) : (
                eventsLog.map((ev, idx) => (
                  <tr key={`${ev.tick || idx}-${ev.ts || idx}`}>
                    <td className="mono">#{ev.tick ?? "-"}</td>
                    <td className="mono" style={{ fontSize: "11.5px" }}>{ev.ts || "-"}</td>
                    <td>
                      <span className="pill">{ev.event_type || "tick"}</span>
                    </td>
                    <td className="mono">{ev.product_id || "ALL"}</td>
                    <td className="mono" style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
                      {JSON.stringify(ev).slice(0, 140)}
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
