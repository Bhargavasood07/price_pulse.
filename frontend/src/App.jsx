import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertOctagon,
  Bell,
  Boxes,
  CheckCircle2,
  ClipboardCheck,
  CloudSun,
  Compass,
  FileText,
  Flame,
  FlaskConical,
  LayoutDashboard,
  Lock,
  Moon,
  Package,
  PackageX,
  Pause,
  Play,
  PlusCircle,
  Radio,
  RefreshCw,
  Search,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Sun,
  TrendingDown,
  Truck,
  X,
  Zap,
} from "lucide-react";
import { createLiveSocket, fetchJson, formatINR, setAdminToken, setApiRole } from "./api";
import OverviewView from "./components/OverviewView";
import ProductDetailView from "./components/ProductDetailView";
import InventoryView from "./components/InventoryView";
import AlertsView from "./components/AlertsView";
import ApprovalsView from "./components/ApprovalsView";
import SimulatorView from "./components/SimulatorView";
import ExperimentsView from "./components/ExperimentsView";
import SettingsView from "./components/SettingsView";
import AdminView from "./components/AdminView";
import ReliabilityView from "./components/ReliabilityView";
import ShapDrawer from "./components/ShapDrawer";
import {
  AddProductModal,
  CommandPaletteModal,
  ExecBriefModal,
  GuidedTourModal,
} from "./components/CommandAndTourModal";

const NAV_TABS = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "inventory", label: "Inventory", icon: Boxes },
  { id: "alerts", label: "Alerts Inbox", icon: Bell },
  { id: "product", label: "Product Detail", icon: Package },
  { id: "approvals", label: "Approvals", icon: ClipboardCheck },
  { id: "simulator", label: "Simulator", icon: Sliders },
  { id: "experiments", label: "Experiments", icon: FlaskConical },
  { id: "reliability", label: "Data Reliability", icon: ShieldCheck },
  { id: "settings", label: "Settings", icon: Settings },
  { id: "admin", label: "Admin Console", icon: ShieldAlert },
];

export default function App() {
  const [activeTab, setActiveTab] = useState("overview");
  const [theme, setTheme] = useState("dark");
  const [role, setRole] = useState("admin");
  const [adminAuth, setAdminAuth] = useState({ authenticated: false, admin_user: null, expires_at: null });
  const [overview, setOverview] = useState(null);
  const [products, setProducts] = useState([]);
  const [selectedId, setSelectedId] = useState("P101");
  const [productDetail, setProductDetail] = useState(null);
  const [modelMetrics, setModelMetrics] = useState(null);
  const [monitoring, setMonitoring] = useState(null);
  const [inventorySummary, setInventorySummary] = useState([]);
  const [alerts, setAlerts] = useState([]);
  const [cohorts, setCohorts] = useState(null);
  const [history, setHistory] = useState([]);
  const [eventFeed, setEventFeed] = useState([]);
  const [wsStatus, setWsStatus] = useState("connecting");
  const [loadingInit, setLoadingInit] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [busyAction, setBusyAction] = useState(false);
  const [activeToolbarBtn, setActiveToolbarBtn] = useState(null);
  const [shapRecId, setShapRecId] = useState(null);
  const [toast, setToast] = useState(null);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [tourOpen, setTourOpen] = useState(false);
  const [addSkuOpen, setAddSkuOpen] = useState(false);
  const [execBriefOpen, setExecBriefOpen] = useState(false);
  const [showWelcomeStrip, setShowWelcomeStrip] = useState(true);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    const onKeyDown = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const inventoryMap = useMemo(() => {
    const map = {};
    for (const item of inventorySummary) {
      map[item.product_id] = item;
    }
    return map;
  }, [inventorySummary]);

  const handleChangeRole = (nextRole) => {
    setRole(nextRole);
    setApiRole(nextRole);
    showToast(`Switched active role to ${nextRole.toUpperCase()}`);
  };

  const showToast = (msg) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3600);
  };

  const loadInventoryAndAlerts = useCallback(async (leadDays = 2) => {
    try {
      const [invRes, alRes] = await Promise.all([
        fetchJson(`/inventory/summary?lead_time_days=${leadDays}`),
        fetchJson("/alerts"),
      ]);
      setInventorySummary(invRes.items || []);
      setAlerts(alRes.alerts || []);
    } catch {
      // non-fatal background analytics refresh
    }
  }, []);

  const loadExperimentsAnalytics = useCallback(async () => {
    try {
      const [models, mon, cohRes] = await Promise.all([
        fetchJson("/api/forecasting/models"),
        fetchJson("/api/monitoring"),
        fetchJson("/analytics/cohorts-and-categories"),
      ]);
      setModelMetrics(models);
      setMonitoring(mon);
      setCohorts(cohRes);
    } catch {
      // non-fatal
    }
  }, []);

  const loadStaticAnalytics = useCallback(async (pid) => {
    try {
      const [detail, hist] = await Promise.all([
        fetchJson(`/api/products/${pid}/detail`),
        fetchJson("/api/pricing-history"),
      ]);
      setProductDetail(detail);
      setHistory(hist.history || []);
      loadInventoryAndAlerts();
    } catch (err) {
      setLoadError(err.message);
    }
  }, [loadInventoryAndAlerts]);

  const loadSnapshot = useCallback(async () => {
    try {
      const [over, prods] = await Promise.all([
        fetchJson("/api/overview"),
        fetchJson("/api/products"),
      ]);
      setOverview(over);
      setProducts(prods.products || []);
      if (prods.event_feed?.length) {
        setEventFeed(prods.event_feed);
      }
      setLoadError(null);
    } catch (err) {
      setLoadError(err.message);
    } finally {
      setLoadingInit(false);
    }
  }, []);

  useEffect(() => {
    loadSnapshot();
    loadExperimentsAnalytics();
    fetchJson("/admin/auth/status")
      .then((status) => {
        setAdminAuth(status);
        if (!status.authenticated) {
          setAdminToken("");
        }
      })
      .catch(() => {});
    const ws = createLiveSocket(
      (msg) => {
        if (msg.overview) setOverview(msg.overview);
        if (msg.products) setProducts(msg.products);
        if (msg.event_feed?.length) setEventFeed(msg.event_feed);
      },
      setWsStatus
    );
    return () => ws.close();
  }, [loadSnapshot, loadExperimentsAnalytics]);

  useEffect(() => {
    loadStaticAnalytics(selectedId);
  }, [selectedId, overview?.stream?.tick_count, loadStaticAnalytics]);

  const handleToggleStream = async () => {
    setActiveToolbarBtn("stream");
    try {
      const res = await fetchJson("/api/stream/toggle", { method: "POST" });
      await loadSnapshot();
      showToast(res.running ? "Live event stream resumed" : "Live event stream paused");
    } catch (err) {
      showToast(`Error: ${err.message}`);
    } finally {
      setActiveToolbarBtn(null);
    }
  };

  const handleToggleKillSwitch = async () => {
    if (!adminAuth?.authenticated) {
      setActiveTab("admin");
      showToast("Admin authentication required — unlock Admin Console first");
      return;
    }
    setActiveToolbarBtn("kill");
    try {
      const res = await fetchJson("/admin/kill-switch", { method: "POST" });
      if (res.overview) setOverview(res.overview);
      if (res.products) setProducts(res.products);
      showToast(
        res.kill_switch_active
          ? "KILL SWITCH ENGAGED — All pricing updates frozen"
          : "Kill Switch released — Recommendations active"
      );
    } catch (err) {
      if (String(err.message).toLowerCase().includes("admin") || String(err.message).includes("401")) {
        setAdminToken("");
        setAdminAuth({ authenticated: false, admin_user: null, expires_at: null });
        setActiveTab("admin");
      }
      showToast(`Action blocked: ${err.message}`);
    } finally {
      setActiveToolbarBtn(null);
    }
  };

  const handleShock = async (shockType) => {
    setActiveToolbarBtn(shockType);
    try {
      const res = await fetchJson("/simulator/scenarios", {
        method: "POST",
        body: JSON.stringify({ shock_type: shockType, product_id: selectedId }),
      });
      if (res.overview) setOverview(res.overview);
      if (res.products) setProducts(res.products);
      if (res.event_feed?.length) setEventFeed(res.event_feed);
      const labels = {
        demand_spike: `Festival spike simulated on ${selectedId}`,
        competitor_drop: `Competitor drop (-16%) simulated on ${selectedId}`,
        sudden_stockout: `Sudden stockout simulated on ${selectedId}`,
        supply_delay: `Supply delay (72h ETA) simulated on ${selectedId}`,
        normal_tick: "Emitted event-driven market interval",
      };
      showToast(labels[shockType] || "Market event emitted");
    } catch (err) {
      showToast(`Error: ${err.message}`);
    } finally {
      setActiveToolbarBtn(null);
    }
  };

  const handleRetrain = async () => {
    setActiveToolbarBtn("retrain");
    try {
      const res = await fetchJson("/api/models/retrain", { method: "POST" });
      await loadSnapshot();
      loadExperimentsAnalytics();
      loadStaticAnalytics(selectedId);
      showToast(`Retrained models — Winner: ${res.best_model}`);
    } catch (err) {
      showToast(`Action blocked: ${err.message}`);
    } finally {
      setActiveToolbarBtn(null);
    }
  };

  const handleApprove = async (recOrProd, customPrice = null) => {
    setBusyAction(true);
    try {
      const recId = recOrProd.recommendation_id || recOrProd.id;
      const applied = customPrice ?? recOrProd.recommended_price;
      const name = recOrProd.name || recOrProd.product_name || recOrProd.product_id;
      const res = await fetchJson(`/recommendations/${recId}/approve`, {
        method: "POST",
        body: JSON.stringify({
          reviewer: `Pricing ${role}`,
          ...(customPrice !== null ? { applied_price: customPrice, notes: "Manual override applied" } : {}),
        }),
      });
      if (res.overview) setOverview(res.overview);
      if (res.products) setProducts(res.products);
      loadStaticAnalytics(selectedId);
      showToast(`Applied ${formatINR(applied)} for ${name}`);
    } catch (err) {
      showToast(`Blocked: ${err.message}`);
    } finally {
      setBusyAction(false);
    }
  };

  const handleReject = async (recOrProd) => {
    setBusyAction(true);
    try {
      const recId = recOrProd.recommendation_id || recOrProd.id;
      const name = recOrProd.name || recOrProd.product_name || recOrProd.product_id;
      const res = await fetchJson(`/recommendations/${recId}/reject`, {
        method: "POST",
        body: JSON.stringify({ reviewer: `Pricing ${role}`, reason: "Held at current price" }),
      });
      if (res.overview) setOverview(res.overview);
      if (res.products) setProducts(res.products);
      loadStaticAnalytics(selectedId);
      showToast(`Rejected recommendation for ${name}`);
    } catch (err) {
      showToast(`Blocked: ${err.message}`);
    } finally {
      setBusyAction(false);
    }
  };

  const openProductDetail = (pid) => {
    setSelectedId(pid);
    setActiveTab("product");
  };

  const streamRunning = overview?.stream?.running ?? true;
  const killSwitch = overview?.kill_switch_active ?? false;
  const weather = overview?.weather;
  const canApprove = role === "manager" || role === "admin";
  const activeModel = products[0]?.model_name || modelMetrics?.best_model || "LightGBM (Monotonic)";

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">
            <Zap size={19} />
          </div>
          <div>
            <h1>PricePulse AI</h1>
            <p>Pricing & Inventory Center</p>
          </div>
        </div>

        <div>
          <div className="nav-section-label">Navigation</div>
          <nav className="nav-list">
            {NAV_TABS.map((tab) => {
              const Icon = tab.icon;
              return (
                <button
                  key={tab.id}
                  className={`nav-item ${activeTab === tab.id ? "active" : ""}`}
                  onClick={() => setActiveTab(tab.id)}
                >
                  <span className="nav-item-left">
                    <Icon size={16} />
                    <span>{tab.label}</span>
                  </span>
                  {tab.id === "approvals" && overview?.pending_reviews > 0 && (
                    <span className="pill pill-cyan">{overview.pending_reviews}</span>
                  )}
                  {tab.id === "alerts" && alerts.length > 0 && (
                    <span className="pill pill-rose">{alerts.length}</span>
                  )}
                  {tab.id === "admin" && (
                    <span className={`pill ${adminAuth?.authenticated ? "pill-emerald" : "pill-amber"}`}>
                      {adminAuth?.authenticated ? "ON" : "LOCK"}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        <div className="sidebar-footer">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
            <span style={{ display: "flex", alignItems: "center", gap: "7px", fontWeight: 600 }}>
              <span className={`live-dot ${streamRunning ? "" : "paused"}`} />
              {streamRunning ? "Events Active" : "Events Paused"}
            </span>
            <span className="mono pill pill-cyan">#{overview?.stream?.tick_count ?? 0}</span>
          </div>
          <div style={{ color: "var(--text-muted)", display: "flex", alignItems: "center", gap: "6px" }}>
            <Radio size={12} color={wsStatus === "connected" ? "var(--accent-emerald)" : "var(--accent-amber)"} />
            WS: <strong style={{ color: "var(--text-primary)" }}>{wsStatus}</strong> • Role:{" "}
            <strong style={{ color: "var(--accent-cyan)" }}>{role}</strong>
          </div>
          {weather && (
            <div style={{ display: "flex", alignItems: "center", gap: "8px", paddingTop: "6px", borderTop: "1px solid var(--border)" }}>
              <CloudSun size={15} color="var(--accent-cyan)" />
              <div>
                <div style={{ fontWeight: 600 }}>
                  {weather.city}: {weather.temperature_c}°C
                </div>
                <div style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
                  {weather.source === "open_meteo_live" ? "Open-Meteo Live API" : "Offline Fallback"}
                </div>
              </div>
            </div>
          )}
          <div style={{ fontSize: "10.5px", color: "var(--text-muted)", lineHeight: 1.35 }}>
            Backbone: {overview?.data_backbone?.backbone || "Planted-Truth Simulator"}
          </div>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="topbar-title">
            <h2>Inventory-Aware Dynamic Pricing & Demand Intelligence</h2>
            <p>
              {activeModel} • Split-Conformal p10/p50/p90 • Days of Cover • Cross-Fitted DML
            </p>
          </div>
          <div className="toolbar">
            <button className="btn" onClick={() => setCmdOpen(true)} title="Quick Search & Commands (Ctrl+K)">
              <Search size={13} /> Search <kbd className="mono" style={{ fontSize: "10px", opacity: 0.7 }}>Ctrl+K</kbd>
            </button>
            <button className="btn btn-primary" onClick={() => setTourOpen(true)} title="30-Second Guided Interactive Demo">
              <Compass size={14} /> Tour
            </button>
            <button className="btn" onClick={() => setAddSkuOpen(true)} disabled={!canApprove} title="Add a New Product SKU">
              <PlusCircle size={14} /> Add SKU
            </button>
            <button className="btn" onClick={() => setExecBriefOpen(true)} title="Executive Weekly Summary">
              <FileText size={14} /> Brief
            </button>
            <button className="btn" onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))} title="Toggle Light / Dark Theme">
              {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
            </button>
            <button
              className={`btn ${killSwitch ? "btn-rose" : ""}`}
              onClick={handleToggleKillSwitch}
              disabled={activeToolbarBtn === "kill"}
              title={adminAuth?.authenticated ? "Toggle Global Kill Switch" : "Requires Admin Console Sign-In"}
            >
              {!adminAuth?.authenticated ? <Lock size={13} /> : <AlertOctagon size={14} />}
              {activeToolbarBtn === "kill" ? "Updating..." : killSwitch ? "Kill Switch: ON" : "Kill Switch"}
            </button>
            <button className="btn" onClick={handleToggleStream} disabled={activeToolbarBtn === "stream"}>
              {streamRunning ? <Pause size={14} /> : <Play size={14} />}
              {streamRunning ? "Pause" : "Resume"}
            </button>
            <button className="btn btn-amber" onClick={() => handleShock("demand_spike")} disabled={activeToolbarBtn === "demand_spike"}>
              <Flame size={14} /> {activeToolbarBtn === "demand_spike" ? "Simulating..." : "Festival"}
            </button>
            <button className="btn btn-rose" onClick={() => handleShock("competitor_drop")} disabled={activeToolbarBtn === "competitor_drop"}>
              <TrendingDown size={14} /> {activeToolbarBtn === "competitor_drop" ? "Simulating..." : "Comp Drop"}
            </button>
            <button className="btn" onClick={() => handleShock("sudden_stockout")} disabled={activeToolbarBtn === "sudden_stockout"}>
              <PackageX size={14} /> {activeToolbarBtn === "sudden_stockout" ? "Simulating..." : "Stockout"}
            </button>
            <button className="btn" onClick={() => handleShock("supply_delay")} disabled={activeToolbarBtn === "supply_delay"}>
              <Truck size={14} /> {activeToolbarBtn === "supply_delay" ? "Simulating..." : "Delay"}
            </button>
            <button className="btn btn-primary" onClick={() => handleShock("normal_tick")} disabled={activeToolbarBtn === "normal_tick"}>
              <Activity size={14} /> {activeToolbarBtn === "normal_tick" ? "Emitting..." : "Emit Tick"}
            </button>
            <button className="btn" onClick={handleRetrain} disabled={activeToolbarBtn === "retrain" || !canApprove}>
              <RefreshCw size={14} /> {activeToolbarBtn === "retrain" ? "Training..." : "Retrain"}
            </button>
          </div>
        </header>

        {showWelcomeStrip && activeTab === "overview" && (
          <div className="synthetic-banner">
            <span>
              <strong>New to PricePulse AI?</strong> Take a 30-second interactive tour, add your own product SKU, or press <kbd className="mono">Ctrl+K</kbd> to jump anywhere.
            </span>
            <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
              <button className="btn btn-primary" style={{ padding: "5px 10px" }} onClick={() => setTourOpen(true)}>
                <Compass size={12} /> Start Tour
              </button>
              <button className="btn" style={{ padding: "5px 10px" }} onClick={() => setAddSkuOpen(true)} disabled={!canApprove}>
                <PlusCircle size={12} /> + Add SKU
              </button>
              <button className="btn" style={{ padding: "4px 7px" }} onClick={() => setShowWelcomeStrip(false)} aria-label="Dismiss welcome">
                <X size={13} />
              </button>
            </div>
          </div>
        )}

        {loadError && (
          <div className="alert-banner">
            <span>API connection notice: {loadError}</span>
            <button className="btn" onClick={loadSnapshot}>Retry</button>
          </div>
        )}

        {killSwitch && (
          <div className="alert-banner" style={{ borderColor: "rgba(244,63,94,0.6)", background: "rgba(244,63,94,0.12)" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <ShieldAlert size={16} color="var(--accent-rose)" />
              <strong>GLOBAL KILL SWITCH ACTIVE:</strong> Automated pricing is frozen and approvals are locked.
            </div>
            {role === "admin" && (
              <button className="btn btn-rose" onClick={handleToggleKillSwitch}>Release Kill Switch</button>
            )}
          </div>
        )}

        {products.length > 0 && (
          <div className="ticker-strip">
            <span className="pill pill-emerald">EVENT FEED</span>
            {products.map((p) => {
              const delta = p.recommended_price - p.current_price;
              const cover = inventoryMap[p.product_id]?.days_of_cover;
              return (
                <button
                  key={p.product_id}
                  className="ticker-chip"
                  onClick={() => openProductDetail(p.product_id)}
                  style={{ borderColor: p.product_id === selectedId ? "var(--border-bright)" : undefined }}
                >
                  <span className="mono" style={{ color: "var(--accent-cyan)", fontWeight: 700 }}>{p.product_id}</span>
                  <span>{formatINR(p.current_price)}</span>
                  <span className="mono" style={{ color: delta >= 0 ? "var(--accent-emerald)" : "var(--accent-amber)", fontWeight: 600 }}>
                    → {formatINR(p.recommended_price)}
                  </span>
                  {cover !== undefined && (
                    <span className="mono" style={{ fontSize: "10.5px", color: cover < 1 ? "var(--accent-rose)" : "var(--text-muted)" }}>
                      ({cover}d)
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        )}

        {loadingInit ? (
          <div style={{ display: "grid", gap: "14px" }}>
            <div className="kpi-grid">
              {[1, 2, 3, 4, 5, 6].map((i) => (
                <div key={i} className="skeleton-pulse" />
              ))}
            </div>
            <div className="skeleton-pulse" style={{ height: "280px" }} />
          </div>
        ) : (
          <>
            {activeTab === "overview" && (
              <OverviewView
                overview={overview}
                products={products}
                inventoryMap={inventoryMap}
                selectedId={selectedId}
                onSelectProduct={setSelectedId}
                onOpenDetail={openProductDetail}
                onOpenShap={setShapRecId}
                onApprove={handleApprove}
                onReject={handleReject}
                eventFeed={eventFeed}
                busyAction={busyAction}
                canApprove={canApprove}
              />
            )}

            {activeTab === "inventory" && (
              <InventoryView
                products={products}
                inventorySummary={inventorySummary}
                selectedId={selectedId}
                onSelectProduct={setSelectedId}
                onOpenDetail={openProductDetail}
                onRefreshInventory={loadInventoryAndAlerts}
              />
            )}

            {activeTab === "alerts" && (
              <AlertsView alerts={alerts} onOpenDetail={openProductDetail} />
            )}

            {activeTab === "product" && (
              <ProductDetailView
                products={products}
                productDetail={productDetail}
                selectedId={selectedId}
                onSelectProduct={setSelectedId}
                onBackOverview={() => setActiveTab("overview")}
                onRefresh={async () => {
                  await loadSnapshot();
                  await loadStaticAnalytics(selectedId);
                }}
                onToast={showToast}
              />
            )}

            {activeTab === "approvals" && (
              <ApprovalsView
                history={history}
                onApproveId={handleApprove}
                onRejectId={handleReject}
                onOpenShap={setShapRecId}
                busyAction={busyAction}
                canApprove={canApprove}
                killSwitchActive={killSwitch}
              />
            )}

            {activeTab === "simulator" && (
              <SimulatorView products={products} selectedId={selectedId} onSelectProduct={setSelectedId} />
            )}

            {activeTab === "experiments" && (
              <ExperimentsView
                products={products}
                modelMetrics={modelMetrics}
                monitoring={monitoring}
                cohorts={cohorts}
                selectedId={selectedId}
                onSelectProduct={setSelectedId}
              />
            )}

            {activeTab === "settings" && (
              <SettingsView
                products={products}
                selectedId={selectedId}
                onSelectProduct={setSelectedId}
                role={role}
                onChangeRole={handleChangeRole}
                isAdminAuthed={Boolean(adminAuth?.authenticated)}
                onOpenAdminLogin={() => setActiveTab("admin")}
                killSwitchActive={killSwitch}
                onToggleKillSwitch={handleToggleKillSwitch}
                onSaved={async () => {
                  await loadSnapshot();
                  await loadStaticAnalytics(selectedId);
                }}
                onToast={showToast}
              />
            )}

            {activeTab === "admin" && (
              <AdminView
                adminAuth={adminAuth}
                onAuthChange={setAdminAuth}
                killSwitchActive={killSwitch}
                onToggleKillSwitch={handleToggleKillSwitch}
                onRetrain={handleRetrain}
                onSystemReset={async (res) => {
                  if (res?.overview) setOverview(res.overview);
                  if (res?.products) setProducts(res.products);
                  await loadSnapshot();
                  await loadStaticAnalytics(selectedId);
                  await loadExperimentsAnalytics();
                }}
                onToast={showToast}
              />
            )}

            {activeTab === "reliability" && (
              <ReliabilityView
                products={products}
                selectedId={selectedId}
                onSelectProduct={setSelectedId}
                onRefreshGlobal={async () => {
                  await loadSnapshot();
                  await loadStaticAnalytics(selectedId);
                }}
                onToast={showToast}
              />
            )}
          </>
        )}
      </main>

      <ShapDrawer recommendationId={shapRecId} onClose={() => setShapRecId(null)} />

      <CommandPaletteModal
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        navTabs={NAV_TABS}
        products={products}
        onSelectTab={setActiveTab}
        onOpenProduct={openProductDetail}
        onRunShock={handleShock}
        onToggleTheme={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
        onOpenExecBrief={() => setExecBriefOpen(true)}
        onOpenAddSku={() => setAddSkuOpen(true)}
      />

      <GuidedTourModal
        open={tourOpen}
        onClose={() => setTourOpen(false)}
        onSelectTab={setActiveTab}
        onRunShock={handleShock}
        onOpenShapFirst={() => {
          const first = products[0];
          if (first?.recommendation_id) setShapRecId(first.recommendation_id);
        }}
      />

      <AddProductModal
        open={addSkuOpen}
        onClose={() => setAddSkuOpen(false)}
        onCreated={(res) => {
          if (res.overview) setOverview(res.overview);
          if (res.products) setProducts(res.products);
          if (res.product_id) setSelectedId(res.product_id);
          loadInventoryAndAlerts();
        }}
        onToast={showToast}
      />

      <ExecBriefModal
        open={execBriefOpen}
        onClose={() => setExecBriefOpen(false)}
        overview={overview}
        products={products}
        alerts={alerts}
        inventorySummary={inventorySummary}
      />

      {toast && (
        <div className="toast-floating">
          <CheckCircle2 size={16} color="var(--accent-cyan)" />
          <span>{toast}</span>
        </div>
      )}
    </div>
  );
}
