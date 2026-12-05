const API_BASE = "";
const ADMIN_TOKEN_KEY = "pricepulse_admin_token";

let activeRole = "admin";
let adminToken = typeof window !== "undefined" ? window.sessionStorage.getItem(ADMIN_TOKEN_KEY) || "" : "";

export function setApiRole(role) {
  activeRole = role;
}

export function getAdminToken() {
  return adminToken;
}

export function setAdminToken(token) {
  adminToken = token || "";
  if (typeof window !== "undefined") {
    if (adminToken) {
      window.sessionStorage.setItem(ADMIN_TOKEN_KEY, adminToken);
    } else {
      window.sessionStorage.removeItem(ADMIN_TOKEN_KEY);
    }
  }
}

export async function fetchJson(path, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    "X-Role": activeRole,
    ...(options.headers || {}),
  };
  if (adminToken && !headers.Authorization) {
    headers.Authorization = `Bearer ${adminToken}`;
  }
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const errJson = await res.json();
      msg = errJson.detail || JSON.stringify(errJson);
    } catch {
      const text = await res.text();
      if (text) msg = text;
    }
    throw new Error(msg);
  }
  return res.json();
}

export function formatINR(value, compact = false) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "₹0";
  const num = Number(value);
  if (compact) {
    const abs = Math.abs(num);
    const sign = num < 0 ? "-" : "";
    if (abs >= 1e7) return `${sign}₹${(abs / 1e7).toFixed(2)} Cr`;
    if (abs >= 1e5) return `${sign}₹${(abs / 1e5).toFixed(2)} L`;
  }
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(num);
}

export function formatNumber(value, decimals = 1) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "0";
  return Number(value).toLocaleString("en-IN", {
    maximumFractionDigits: decimals,
  });
}

export function exportRowsToCsv(filename, rows) {
  if (!rows || rows.length === 0) return;
  const headers = Object.keys(rows[0]);
  const escapeCell = (val) => {
    const str = val === null || val === undefined ? "" : String(val);
    return `"${str.replace(/"/g, '""')}"`;
  };
  const csv = [
    headers.join(","),
    ...rows.map((r) => headers.map((h) => escapeCell(r[h])).join(",")),
  ].join("\n");
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.setAttribute("download", filename);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export function createLiveSocket(onMessage, onStatus) {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const wsUrl = `${protocol}//${window.location.host}/ws/updates`;
  const ws = new WebSocket(wsUrl);

  ws.onopen = () => onStatus?.("connected");
  ws.onclose = () => onStatus?.("disconnected");
  ws.onerror = () => onStatus?.("error");
  ws.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      onMessage(data);
    } catch {
      // ignore malformed frames
    }
  };
  return ws;
}
