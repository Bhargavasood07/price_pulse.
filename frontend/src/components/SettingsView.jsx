import React, { useEffect, useState } from "react";
import { AlertOctagon, Lock, Save, Shield, ShieldCheck } from "lucide-react";
import { fetchJson, formatINR } from "../api";

export default function SettingsView({
  products,
  selectedId,
  onSelectProduct,
  role,
  onChangeRole,
  isAdminAuthed,
  onOpenAdminLogin,
  killSwitchActive,
  onToggleKillSwitch,
  onSaved,
  onToast,
}) {
  const prod = products.find((p) => p.product_id === selectedId) || products[0];

  const [mrp, setMrp] = useState(2999);
  const [minPrice, setMinPrice] = useState(1440);
  const [maxPrice, setMaxPrice] = useState(2599);
  const [marginFloorPct, setMarginFloorPct] = useState(8);
  const [maxChangePct, setMaxChangePct] = useState(15);
  const [maxDailyChanges, setMaxDailyChanges] = useState(2);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!prod) return;
    setMrp(prod.mrp);
    setMinPrice(prod.min_price);
    setMaxPrice(prod.max_price);
    setMarginFloorPct(Math.round((prod.margin_floor_pct || 0.08) * 100));
    setMaxChangePct(Math.round((prod.max_change_pct || 0.15) * 100));
    setMaxDailyChanges(prod.max_daily_changes || 2);
  }, [prod?.product_id, prod?.mrp, prod?.max_price, prod?.min_price]);

  const handleSave = async (e) => {
    e.preventDefault();
    if (!prod) return;
    setSaving(true);
    try {
      await fetchJson(`/admin/guardrails/${prod.product_id}`, {
        method: "PUT",
        body: JSON.stringify({
          mrp: Number(mrp),
          min_price: Number(minPrice),
          max_price: Number(maxPrice),
          margin_floor_pct: Number(marginFloorPct) / 100.0,
          max_change_pct: Number(maxChangePct) / 100.0,
          max_daily_changes: Number(maxDailyChanges),
        }),
      });
      await onSaved();
      onToast(`Saved guardrails for ${prod.name}`);
    } catch (err) {
      onToast(`Guardrail error: ${err.message}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
      {/* RBAC Role Switcher & Global Kill Switch */}
      <div className="grid-2">
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <Shield size={16} color="var(--accent-cyan)" />
              <div>
                <div className="card-title">Access Role (RBAC Demo Switcher)</div>
                <div className="card-subtitle">Analyst (view) • Manager (approve) • Admin (guardrails & kill switch)</div>
              </div>
            </div>
          </div>
          <div className="filter-pills">
            {[
              { id: "analyst", label: "Analyst (Read-Only)" },
              { id: "manager", label: "Manager (Approve/Reject)" },
              { id: "admin", label: "Admin (Full Control)" },
            ].map((r) => (
              <button
                key={r.id}
                className={`filter-pill ${role === r.id ? "active" : ""}`}
                onClick={() => onChangeRole(r.id)}
              >
                {r.label}
              </button>
            ))}
          </div>
          <div className="explain-box">
            Active workspace role: <strong className="mono">{role.toUpperCase()}</strong> • Admin Bearer Session:{" "}
            <strong className="mono" style={{ color: isAdminAuthed ? "var(--accent-emerald)" : "var(--accent-rose)" }}>
              {isAdminAuthed ? "UNLOCKED" : "LOCKED"}
            </strong>
            . Privileged routes require both Admin sign-in and a valid bearer token.
          </div>
        </div>

        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <AlertOctagon size={16} color="var(--accent-rose)" />
              <div>
                <div className="card-title">Emergency Global Kill Switch</div>
                <div className="card-subtitle">Immediately freezes all automated recommendations & blocks live updates</div>
              </div>
            </div>
            <span className={`pill ${killSwitchActive ? "pill-rose" : "pill-emerald"}`}>
              {killSwitchActive ? "ACTIVE (FROZEN)" : "DISARMED"}
            </span>
          </div>
          <div style={{ display: "flex", gap: "10px", alignItems: "center", flexWrap: "wrap" }}>
            <button
              className={`btn ${killSwitchActive ? "btn-emerald" : "btn-rose"}`}
              disabled={!isAdminAuthed}
              onClick={onToggleKillSwitch}
            >
              <AlertOctagon size={14} />
              {killSwitchActive ? "Release Kill Switch" : "Engage Global Kill Switch"}
            </button>
            {!isAdminAuthed && onOpenAdminLogin && (
              <button className="btn btn-primary" type="button" onClick={onOpenAdminLogin}>
                <Lock size={14} /> Unlock Admin Console
              </button>
            )}
          </div>
          {!isAdminAuthed && (
            <div style={{ fontSize: "11.5px", color: "var(--accent-amber)" }}>
              Admin authentication required to toggle the Kill Switch or edit SKU guardrails.
            </div>
          )}
        </div>
      </div>

      {/* Per-SKU Guardrail Config Form */}
      <div className="card">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <ShieldCheck size={17} color="var(--accent-emerald)" />
            <div>
              <div className="card-title">SKU Pricing Guardrails (MRP, Margin Floor & Flip-Flop Limit)</div>
              <div className="card-subtitle">
                Saved directly to the database and versioned with every new recommendation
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

        {prod && (
          <form onSubmit={handleSave} style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: "14px" }}>
            <div className="explain-box">
              <label style={{ display: "block", fontSize: "11px", marginBottom: "6px" }}>Legal MRP Ceiling (₹)</label>
              <input className="number-input mono" style={{ width: "100%" }} type="number" value={mrp} onChange={(e) => setMrp(e.target.value)} />
            </div>
            <div className="explain-box">
              <label style={{ display: "block", fontSize: "11px", marginBottom: "6px" }}>Min Selling Price (₹)</label>
              <input className="number-input mono" style={{ width: "100%" }} type="number" value={minPrice} onChange={(e) => setMinPrice(e.target.value)} />
            </div>
            <div className="explain-box">
              <label style={{ display: "block", fontSize: "11px", marginBottom: "6px" }}>Max Selling Price (₹)</label>
              <input className="number-input mono" style={{ width: "100%" }} type="number" value={maxPrice} onChange={(e) => setMaxPrice(e.target.value)} />
            </div>
            <div className="explain-box">
              <label style={{ display: "block", fontSize: "11px", marginBottom: "6px" }}>Margin Floor (% over {formatINR(prod.cost_price)})</label>
              <input className="number-input mono" style={{ width: "100%" }} type="number" min={1} max={60} value={marginFloorPct} onChange={(e) => setMarginFloorPct(e.target.value)} />
            </div>
            <div className="explain-box">
              <label style={{ display: "block", fontSize: "11px", marginBottom: "6px" }}>Max Step Change (%)</label>
              <input className="number-input mono" style={{ width: "100%" }} type="number" min={2} max={50} value={maxChangePct} onChange={(e) => setMaxChangePct(e.target.value)} />
            </div>
            <div className="explain-box">
              <label style={{ display: "block", fontSize: "11px", marginBottom: "6px" }}>Max Price Changes / 24h</label>
              <input className="number-input mono" style={{ width: "100%" }} type="number" min={1} max={10} value={maxDailyChanges} onChange={(e) => setMaxDailyChanges(e.target.value)} />
            </div>
            <div style={{ gridColumn: "1 / -1", display: "flex", justifyContent: "flex-end", gap: "10px" }}>
              {!isAdminAuthed && onOpenAdminLogin && (
                <button className="btn" type="button" onClick={onOpenAdminLogin}>
                  <Lock size={14} /> Sign In as Admin to Edit
                </button>
              )}
              <button className="btn btn-primary" type="submit" disabled={saving || !isAdminAuthed}>
                <Save size={14} /> {saving ? "Saving..." : "Save Guardrails & Re-Optimize"}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
