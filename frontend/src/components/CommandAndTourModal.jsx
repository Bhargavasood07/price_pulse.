import React, { useMemo, useState } from "react";
import {
  Check,
  Compass,
  Copy,
  FileText,
  Flame,
  PlusCircle,
  Printer,
  Search,
  Sparkles,
  TrendingDown,
  X,
} from "lucide-react";
import { fetchJson, formatINR } from "../api";

export function CommandPaletteModal({
  open,
  onClose,
  navTabs,
  products,
  onSelectTab,
  onOpenProduct,
  onRunShock,
  onToggleTheme,
  onOpenExecBrief,
  onOpenAddSku,
}) {
  const [query, setQuery] = useState("");

  const items = useMemo(() => {
    const base = [
      ...navTabs.map((t) => ({
        id: `nav-${t.id}`,
        group: "Views",
        label: `Go to ${t.label}`,
        hint: "Page",
        action: () => onSelectTab(t.id),
      })),
      {
        id: "act-add",
        group: "Actions",
        label: "Add New Product (SKU) to Catalog",
        hint: "Catalog",
        action: onOpenAddSku,
      },
      {
        id: "act-brief",
        group: "Actions",
        label: "Open Executive Weekly Brief",
        hint: "Report",
        action: onOpenExecBrief,
      },
      {
        id: "act-fest",
        group: "Simulate",
        label: "Simulate Festival Surge (Diwali)",
        hint: "Scenario",
        action: () => onRunShock("demand_spike"),
      },
      {
        id: "act-comp",
        group: "Simulate",
        label: "Simulate Competitor Price Drop (-16%)",
        hint: "Scenario",
        action: () => onRunShock("competitor_drop"),
      },
      {
        id: "act-theme",
        group: "Preferences",
        label: "Toggle Light / Dark Theme",
        hint: "UI",
        action: onToggleTheme,
      },
      ...products.map((p) => ({
        id: `sku-${p.product_id}`,
        group: "Products",
        label: `${p.product_id} — ${p.name} (${formatINR(p.current_price)} → ${formatINR(p.recommended_price)})`,
        hint: p.category,
        action: () => onOpenProduct(p.product_id),
      })),
    ];
    const q = query.trim().toLowerCase();
    return q ? base.filter((i) => i.label.toLowerCase().includes(q) || i.group.toLowerCase().includes(q)) : base;
  }, [query, navTabs, products]);

  if (!open) return null;

  return (
    <div className="drawer-backdrop" style={{ justifyContent: "center", alignItems: "flex-start", paddingTop: "80px" }} onClick={onClose}>
      <div
        className="card"
        style={{ width: "min(580px, 92vw)", padding: "16px", display: "flex", flexDirection: "column", gap: "12px" }}
        onClick={(e) => e.stopPropagation()}
      >
        <div style={{ display: "flex", alignItems: "center", gap: "10px", borderBottom: "1px solid var(--border)", paddingBottom: "10px" }}>
          <Search size={16} color="var(--accent-cyan)" />
          <input
            autoFocus
            className="search-input"
            style={{ flex: 1, border: "none", background: "transparent", fontSize: "14px" }}
            placeholder="Type a view, SKU (e.g. P101), or action..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button className="btn" style={{ padding: "4px 8px" }} onClick={onClose}><X size={14} /></button>
        </div>
        <div style={{ maxHeight: "340px", overflowY: "auto", display: "flex", flexDirection: "column", gap: "6px" }}>
          {items.slice(0, 14).map((item) => (
            <button
              key={item.id}
              className="explain-box"
              onClick={() => {
                item.action();
                onClose();
              }}
              style={{
                cursor: "pointer",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                textAlign: "left",
                padding: "9px 12px",
              }}
            >
              <span style={{ color: "var(--text-primary)", fontWeight: 500 }}>{item.label}</span>
              <span className="pill pill-cyan">{item.group}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

export function GuidedTourModal({ open, onClose, onSelectTab, onRunShock, onOpenShapFirst }) {
  if (!open) return null;

  const steps = [
    {
      num: "1",
      title: "Understand Why AI Recommends a Price",
      desc: "Click any product row in Overview to open the TreeSHAP Explainability Drawer and verify legal MRP, margin floor, and ±15% guardrails.",
      cta: "Open SHAP Drawer",
      onClick: () => {
        onSelectTab("overview");
        onOpenShapFirst();
        onClose();
      },
    },
    {
      num: "2",
      title: "Test a Real-Market Shock Live",
      desc: "Simulate a Diwali Festival Surge or Competitor Price Drop and watch Days of Cover, Stockout Risk, and Alerts Inbox update in real time.",
      cta: "Run Festival Surge",
      onClick: () => {
        onRunShock("demand_spike");
        onSelectTab("alerts");
        onClose();
      },
    },
    {
      num: "3",
      title: "Check Inventory Cover & Markdown Plans",
      desc: "See Days of Cover, ABC/XYZ classes, Safety Stock Reorder Dates, and generate a margin-preserving clearance schedule.",
      cta: "Open Inventory",
      onClick: () => {
        onSelectTab("inventory");
        onClose();
      },
    },
    {
      num: "4",
      title: "Interactive What-If & Causal Validation",
      desc: "Click any point on the Simulator profit curve, or inspect Cross-Fitted Double ML recovery vs Planted Truth in Experiments.",
      cta: "Open Simulator",
      onClick: () => {
        onSelectTab("simulator");
        onClose();
      },
    },
  ];

  return (
    <div className="drawer-backdrop" style={{ justifyContent: "center", alignItems: "center" }} onClick={onClose}>
      <div
        className="card"
        style={{ width: "min(680px, 94vw)", display: "flex", flexDirection: "column", gap: "14px" }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="card-header" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <Compass size={18} color="var(--accent-cyan)" />
            <div>
              <div className="card-title">Welcome to PricePulse AI — 30-Second Guided Tour</div>
              <div className="card-subtitle">Try each interactive capability with one click</div>
            </div>
          </div>
          <button className="btn" onClick={onClose}><X size={14} /></button>
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: "12px" }}>
          {steps.map((s) => (
            <div className="explain-box" key={s.num} style={{ display: "flex", flexDirection: "column", gap: "8px", justifyContent: "space-between" }}>
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "4px" }}>
                  <span className="pill pill-cyan mono">Step {s.num}</span>
                  <strong style={{ color: "var(--text-primary)" }}>{s.title}</strong>
                </div>
                <div style={{ fontSize: "12px" }}>{s.desc}</div>
              </div>
              <button className="btn btn-primary" style={{ alignSelf: "flex-start" }} onClick={s.onClick}>
                <Sparkles size={12} /> {s.cta}
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function AddProductModal({ open, onClose, onCreated, onToast }) {
  const [name, setName] = useState("");
  const [category, setCategory] = useState("Audio");
  const [costPrice, setCostPrice] = useState(1400);
  const [currentPrice, setCurrentPrice] = useState(2299);
  const [mrp, setMrp] = useState(2999);
  const [compPrice, setCompPrice] = useState(2199);
  const [stock, setStock] = useState(110);
  const [saving, setSaving] = useState(false);

  if (!open) return null;

  const submit = async (e) => {
    e.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    try {
      const res = await fetchJson("/products", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          category,
          cost_price: Number(costPrice),
          current_price: Number(currentPrice),
          mrp: Number(mrp),
          competitor_price: Number(compPrice),
          initial_inventory: Number(stock),
        }),
      });
      onCreated(res);
      onToast(`Added ${res.product_id} — ${name.trim()} with live AI recommendation!`);
      setName("");
      onClose();
    } catch (err) {
      onToast(`Cannot add SKU: ${err.message}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="drawer-backdrop" style={{ justifyContent: "center", alignItems: "center" }} onClick={onClose}>
      <div className="card" style={{ width: "min(540px, 94vw)" }} onClick={(e) => e.stopPropagation()}>
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <PlusCircle size={17} color="var(--accent-cyan)" />
            <div>
              <div className="card-title">Add Your Own Product (SKU)</div>
              <div className="card-subtitle">Immediately runs monotonic demand sweep, stock cover & guardrails</div>
            </div>
          </div>
          <button className="btn" onClick={onClose}><X size={14} /></button>
        </div>

        <form onSubmit={submit} style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "12px" }}>
          <div className="explain-box" style={{ gridColumn: "1 / -1" }}>
            <label style={{ fontSize: "11px", display: "block", marginBottom: "4px" }}>Product Name</label>
            <input required className="search-input" style={{ width: "100%" }} placeholder="e.g. Noise-Cancelling Earbuds Pro" value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="explain-box">
            <label style={{ fontSize: "11px", display: "block", marginBottom: "4px" }}>Category</label>
            <select className="select-input" style={{ width: "100%" }} value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="Audio">Audio</option>
              <option value="Wearables">Wearables</option>
              <option value="Peripherals">Peripherals</option>
              <option value="Accessories">Accessories</option>
            </select>
          </div>
          <div className="explain-box">
            <label style={{ fontSize: "11px", display: "block", marginBottom: "4px" }}>Initial Stock (Units)</label>
            <input className="number-input mono" style={{ width: "100%" }} type="number" min={1} value={stock} onChange={(e) => setStock(e.target.value)} />
          </div>
          <div className="explain-box">
            <label style={{ fontSize: "11px", display: "block", marginBottom: "4px" }}>Unit Cost (₹)</label>
            <input className="number-input mono" style={{ width: "100%" }} type="number" min={1} value={costPrice} onChange={(e) => setCostPrice(e.target.value)} />
          </div>
          <div className="explain-box">
            <label style={{ fontSize: "11px", display: "block", marginBottom: "4px" }}>Current Selling Price (₹)</label>
            <input className="number-input mono" style={{ width: "100%" }} type="number" min={1} value={currentPrice} onChange={(e) => setCurrentPrice(e.target.value)} />
          </div>
          <div className="explain-box">
            <label style={{ fontSize: "11px", display: "block", marginBottom: "4px" }}>Legal MRP Ceiling (₹)</label>
            <input className="number-input mono" style={{ width: "100%" }} type="number" min={1} value={mrp} onChange={(e) => setMrp(e.target.value)} />
          </div>
          <div className="explain-box">
            <label style={{ fontSize: "11px", display: "block", marginBottom: "4px" }}>Competitor Price (₹)</label>
            <input className="number-input mono" style={{ width: "100%" }} type="number" min={1} value={compPrice} onChange={(e) => setCompPrice(e.target.value)} />
          </div>
          <div style={{ gridColumn: "1 / -1", display: "flex", justifyContent: "flex-end", gap: "8px" }}>
            <button type="button" className="btn" onClick={onClose}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              <PlusCircle size={14} /> {saving ? "Adding..." : "Add & Optimize SKU"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export function ExecBriefModal({ open, onClose, overview, products, alerts, inventorySummary }) {
  const [copied, setCopied] = useState(false);

  if (!open) return null;

  const bKpis = overview?.business_kpis || {};
  const topLift = [...products].sort((a, b) => (b.expected_profit || 0) - (a.expected_profit || 0))[0];
  const criticalAlerts = alerts.filter((a) => a.severity === "critical");
  const lowestCover = inventorySummary.length
    ? [...inventorySummary].sort((a, b) => a.days_of_cover - b.days_of_cover)[0]
    : null;

  const plainSummary = [
    `PricePulse AI — Executive Weekly Pricing & Inventory Brief`,
    `• Revenue: ${formatINR(overview?.total_revenue, true)} (${formatINR(overview?.total_revenue)}) | Net Profit: ${formatINR(overview?.total_profit, true)}`,
    `• Gross Margin: ${bKpis.gross_margin_pct ?? 0}% | Sell-Through: ${bKpis.sell_through_rate_pct ?? 0}% | Stockout Rate: ${bKpis.stockout_rate_pct ?? 0}%`,
    `• Active SKUs: ${products.length} | Pending Price Approvals: ${overview?.pending_reviews ?? 0} | Critical Alerts: ${criticalAlerts.length}`,
    topLift
      ? `• Top Profit Opportunity: ${topLift.name} (${topLift.product_id}) — Current ${formatINR(topLift.current_price)} → AI Recommended ${formatINR(topLift.recommended_price)} (${topLift.confidence_level} confidence)`
      : "",
    lowestCover
      ? `• Most Urgent Stock Action: ${lowestCover.name} (${lowestCover.days_of_cover}d cover) — Reorder ${lowestCover.reorder_qty} units by ${lowestCover.reorder_by_date}`
      : "",
    `• Governance: Human-in-the-loop approval active • Legal MRP ceilings & margin floors enforced • Data source: Synthetic market simulation + Open-Meteo weather`,
  ]
    .filter(Boolean)
    .join("\n");

  const copySummary = () => {
    navigator.clipboard?.writeText(plainSummary);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="drawer-backdrop" style={{ justifyContent: "center", alignItems: "center" }} onClick={onClose}>
      <div className="card" style={{ width: "min(640px, 94vw)", display: "flex", flexDirection: "column", gap: "14px" }} onClick={(e) => e.stopPropagation()}>
        <div className="card-header" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <FileText size={17} color="var(--accent-cyan)" />
            <div>
              <div className="card-title">Executive Weekly Pricing & Inventory Brief</div>
              <div className="card-subtitle">Plain-English summary for store owners, managers & stakeholders</div>
            </div>
          </div>
          <button className="btn" onClick={onClose}><X size={14} /></button>
        </div>

        <div className="explain-box" style={{ whiteSpace: "pre-line", lineHeight: 1.7, color: "var(--text-primary)" }}>
          {plainSummary}
        </div>

        <div style={{ display: "flex", justifyContent: "flex-end", gap: "8px" }}>
          <button className="btn" onClick={copySummary}>
            {copied ? <Check size={13} color="var(--accent-emerald)" /> : <Copy size={13} />}
            {copied ? "Copied!" : "Copy Summary"}
          </button>
          <button className="btn btn-primary" onClick={() => window.print()}>
            <Printer size={13} /> Print / Save PDF
          </button>
        </div>
      </div>
    </div>
  );
}
