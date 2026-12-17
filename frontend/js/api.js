/**
 * LumiGrid API Client (communicates strictly with the Global Entry Layer API).
 */

const TOKEN_KEY = "lumigrid_jwt_token";
const USER_KEY = "lumigrid_user_profile";

export function getToken() {
  return localStorage.getItem(TOKEN_KEY);
}

export function getStoredUser() {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function setSession(token, user) {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail || `HTTP ${status}`);
    this.status = status;
    this.detail = detail;
  }
}

async function request(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const token = getToken();
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  if (options.body && !(options.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }

  let resp;
  try {
    resp = await fetch(path, {
      ...options,
      headers,
      body: options.body && typeof options.body !== "string" ? JSON.stringify(options.body) : options.body,
    });
  } catch (err) {
    throw new ApiError(0, "Global API not reachable. Check that the service is running and try again.");
  }

  if (resp.status === 401 && !path.includes("/auth/login")) {
    clearSession();
    window.dispatchEvent(new CustomEvent("lumigrid:unauthorized"));
  }

  let data = null;
  const text = await resp.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text };
    }
  }

  if (!resp.ok) {
    const detail = (data && data.detail) || resp.statusText;
    if (Array.isArray(detail)) {
      const messages = detail.map((item) => {
        if (typeof item === "string") return item;
        const location = Array.isArray(item.loc) ? item.loc.slice(1).join(".") : "";
        return location ? `${location}: ${item.msg || "Invalid value"}` : (item.msg || "Invalid value");
      });
      throw new ApiError(resp.status, messages.join("; "));
    }
    throw new ApiError(resp.status, detail);
  }
  return data;
}

export const api = {
  // Auth & Self-Service
  login: (email, password) => request("/api/v1/auth/login", { method: "POST", body: { email, password } }),
  register: (payload) => request("/api/v1/auth/register", { method: "POST", body: payload }),
  getMe: () => request("/api/v1/auth/me"),
  updateMe: (payload) => request("/api/v1/auth/me", { method: "PATCH", body: payload }),
  deleteMe: () => request("/api/v1/auth/me", { method: "DELETE" }),

  // Market Participant
  getDashboard: () => request("/api/v1/participant/dashboard"),
  getSummary: (period = "24h") => request(`/api/v1/participant/summary?period=${encodeURIComponent(period)}`),
  getDevices: () => request("/api/v1/participant/devices"),
  createDevice: (payload) => request("/api/v1/participant/devices", { method: "POST", body: payload }),
  updateDevice: (id, payload) => request(`/api/v1/participant/devices/${id}`, { method: "PATCH", body: payload }),
  deleteDevice: (id) => request(`/api/v1/participant/devices/${id}`, { method: "DELETE" }),
  getParticipantTrades: (limit = 30) => request(`/api/v1/participant/trades?limit=${limit}`),
  getParticipantOrders: () => request("/api/v1/participant/orders"),

  // Administrator
  getAdminOverview: () => request("/api/v1/admin/overview"),
  getAdminUsers: (params = {}) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
    return request(`/api/v1/admin/users${qs ? `?${qs}` : ""}`);
  },
  createAdministrator: (payload) => request("/api/v1/admin/administrators", { method: "POST", body: payload }),
  updateParticipantPermissions: (id, payload) =>
    request(`/api/v1/admin/participants/${id}/permissions`, { method: "PATCH", body: payload }),
  deleteAdminUser: (id, reason) =>
    request(`/api/v1/admin/users/${id}?reason=${encodeURIComponent(reason)}`, { method: "DELETE" }),
  updateAdminLevel: (id, payload) =>
    request(`/api/v1/admin/administrators/${id}/level`, { method: "PATCH", body: payload }),
  getAdminTrades: (params = {}) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
    return request(`/api/v1/admin/trades${qs ? `?${qs}` : ""}`);
  },
  getAdminOrders: (params = {}) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
    return request(`/api/v1/admin/orders${qs ? `?${qs}` : ""}`);
  },
  getAdminAnalysis: (period = "24h") => request(`/api/v1/admin/analysis?period=${encodeURIComponent(period)}`),
  getAdminActions: () => request("/api/v1/admin/actions"),
  createAdminAction: (payload) => request("/api/v1/admin/actions", { method: "POST", body: payload }),
  updateAdminAction: (id, payload) => request(`/api/v1/admin/actions/${id}`, { method: "PATCH", body: payload }),
  getAuditLogs: (limit = 100) => request(`/api/v1/admin/audit-logs?limit=${limit}`),
  adminSearch: (q) => request(`/api/v1/admin/search?q=${encodeURIComponent(q)}`),
};
