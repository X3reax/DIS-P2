import { api, clearSession, getStoredUser, getToken, setSession } from "./api.js";
import { renderLoginView } from "./views/login.js";
import { renderDashboardView } from "./views/dashboard.js";
import { renderDevicesView } from "./views/devices.js";
import { renderSummaryView } from "./views/summary.js";
import { renderAdminView } from "./views/admin.js";

const appRoot = document.getElementById("app");
const modalRoot = document.getElementById("modal-root");
const toastContainer = document.getElementById("toast-container");



let state = {
  user: getStoredUser(),
  route: localStorage.getItem("current-page"),
  refreshTimer: null,
};

export function showToast(message, type = "success") {
  const el = document.createElement("div");
  el.className = `toast toast-${type}`;
  el.textContent = message;
  toastContainer.appendChild(el);
  setTimeout(() => el.remove(), 4000);
}

export function showModal({ title, bodyHtml, onMount }) {
  modalRoot.innerHTML = `
    <div class="modal-backdrop">
      <div class="modal-card">
        <div class="modal-header">
          <h3 class="card-title" style="font-size:1.1rem;">${title}</h3>
          <button type="button" class="btn btn-secondary btn-sm" data-close-modal>✕</button>
        </div>
        <div class="modal-body">${bodyHtml}</div>
      </div>
    </div>
  `;
  const close = () => { modalRoot.innerHTML = ""; };
  modalRoot.querySelectorAll("[data-close-modal]").forEach((b) => b.addEventListener("click", close));
  modalRoot.querySelector(".modal-backdrop").addEventListener("click", (e) => {
    if (e.target.classList.contains("modal-backdrop")) close();
  });
  if (onMount) onMount(modalRoot, close);
}

function initials(name) {
  return (name || "U").split(" ").filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
}

function defaultRouteFor(user) {
  return user.role === "ADMINISTRATOR" ? "control-center" : "dashboard";
}

function navItemsFor(user) {
  if (user.role === "ADMINISTRATOR") {
    return [
      { id: "control-center", label: "Control Center", icon: "⌂", title: "Admin Control Center", subtitle: "Monitor the energy marketplace in real time across all regions." },
      { id: "users", label: "User Management", icon: "👥", title: "User Management", subtitle: "Manage Market Participants, Administrators, and trading flags." },
      { id: "trades", label: "Trade Management", icon: "⇄", title: "Trade Management", subtitle: "Supervise orders and executed trades across regions." },
      { id: "analysis", label: "Analysis", icon: "📊", title: "Market Analysis", subtitle: "Read-only historical & cross-region OLAP analytics." },
      { id: "audit", label: "Audit Logs", icon: "📄", title: "Audit Logs", subtitle: "Immutable ACTION_PERFORMED log and privilege catalog." },
    ];
  }
  return [
    { id: "dashboard", label: "Dashboard", icon: "⊞", title: "Dashboard", subtitle: "Latest readings, updated every 15 minutes." },
    { id: "devices", label: "Devices", icon: "🖥", title: "Devices", subtitle: "Register and manage your energy devices in LumiGrid." },
    { id: "summary", label: "Summary", icon: "▤", title: "Summary", subtitle: "Your activity and your region's market for the period you choose." },
  ];
}

function openProfileModal(user) {
  showModal({
    title: "Account & Privacy Settings",
    bodyHtml: `
      <form id="profile-form">
        <div class="form-group">
          <label class="form-label">Full Name</label>
          <input name="legal_full_name" class="form-control" value="${user.legal_full_name}" required />
        </div>
        <div class="form-group">
          <label class="form-label">Email</label>
          <input name="email" type="email" class="form-control" value="${user.email}" required />
        </div>
        <div class="form-group">
          <label class="form-label">New Password <span class="muted">(optional)</span></label>
          <input name="password" type="password" class="form-control" minlength="4" placeholder="Leave blank to keep current" />
        </div>
        <div class="modal-footer" style="justify-content:space-between;">
          <button type="button" id="gdpr-delete-btn" class="btn btn-danger btn-sm">Delete / Anonymize Account</button>
          <button type="button" id="logout-btn" class="btn btn-primary">Sign out</button>
          <div style="display:flex;gap:0.5rem;">
            <button type="button" class="btn btn-secondary" data-close-modal>Cancel</button>
            <button type="submit" class="btn btn-primary">Save</button>
          </div>
        </div>
      </form>
    `,
    onMount: (modal, close) => {
      modal.querySelector("#profile-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const body = {
          legal_full_name: fd.get("legal_full_name"),
          email: fd.get("email"),
          version: user.version,
        };
        if (fd.get("password")) body.password = fd.get("password");
        try {
          const updated = await api.updateMe(body);
          state.user = updated;
          setSession(getToken(), updated);
          close();
          showToast("Profile updated", "success");
          renderApp();
        } catch (err) {
          showToast(err.detail || "Profile update failed", "error");
        }
      });

      modal.querySelector("#gdpr-delete-btn").addEventListener("click", async () => {
        if (!window.confirm("Delete your account and anonymize personal data (GDPR)?")) return;
        try {
          await api.deleteMe();
          close();
          clearSession();
          state.user = null;
          showToast("Account deleted/anonymized", "success");
          renderApp();
        } catch (err) {
          showToast(err.detail || "Failed to delete account", "error");
        }
      });
      modal.querySelector("#logout-btn").addEventListener("click", () => {
        clearSession();
        state.user = null;
        state.route = null;
        close();
        renderApp();
      });
    },
  });
}

async function renderApp() {
  if (state.refreshTimer) {
    clearInterval(state.refreshTimer);
    state.refreshTimer = null;
  }

  if (!state.user || !getToken()) {
    renderLoginView(appRoot, (user) => {
      state.user = user;
      state.route = defaultRouteFor(user);
      renderApp();
    });
    return;
  }

  const user = state.user;
  const nav = navItemsFor(user);
  if (!state.route || !nav.some((n) => n.id === state.route)) {
    state.route = defaultRouteFor(user);
  }
  const activeNav = nav.find((n) => n.id === state.route);
  const isAdmin = user.role === "ADMINISTRATOR";

  appRoot.innerHTML = `
    <div class="app-shell">
      <aside class="sidebar">
        <div>
          <div class="sidebar-logo">
            <svg width="30" height="30" viewBox="0 0 36 36" aria-hidden="true">
              <polygon points="18,2 32,10 32,26 18,34 4,26 4,10" fill="#1db98a"/>
              <path d="M19,9 L12,19 L17,19 L16,27 L24,16 L19,16 Z" fill="#ffffff"/>
            </svg>
            <div>
              <div class="brand-name">Lumi<span>Grid</span></div>
              <div class="brand-sub">PEOPLE · POWER · TOGETHER</div>
            </div>
          </div>

          <nav class="nav-list">
            ${nav.map((item) => `
              <button class="nav-item ${item.id === state.route ? "active" : ""}" data-nav="${item.id}">
                <span>${item.icon}</span>
                <span>${item.label}</span>
              </button>
            `).join("")}
          </nav>
        </div>

        <div class="sidebar-footer">
          <div class="sidebar-tagline">Open energy data for a cleaner, more resilient grid — together.</div>
        </div>
      </aside>

      <main class="main-area">
        <header class="topbar">
          <div class="page-heading">
            <div class="page-icon">${activeNav.icon}</div>
            <div>
              <h1 class="page-title">${activeNav.title}</h1>
              <div class="page-subtitle">${activeNav.subtitle}</div>
            </div>
          </div>

          <div class="topbar-right">
            ${isAdmin ? `
              <div class="search-wrap">
                <input id="admin-global-search" class="form-control" style="padding:0.46rem 0.85rem;" placeholder="🔍 Search users, trades, or IDs" />
                <div id="admin-search-dropdown" class="search-results-dropdown" style="display:none;"></div>
              </div>
            ` : `
              <span id="header-last-update" class="status-pill pill-green">● Live</span>
            `}

            <div class="user-badge" id="profile-trigger" title="Account settings">
              <div class="avatar">${initials(user.legal_full_name)}</div>
              <div>
                <div class="user-meta-name">${user.legal_full_name}</div>
                <div class="user-meta-role">${isAdmin ? `Administrator (L${user.admin_level})` : "Market Participant"}</div>
              </div>
            </div>
          </div>
        </header>

        <section id="view-container"></section>
      </main>
    </div>
  `;

  appRoot.querySelectorAll("[data-nav]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.route = btn.dataset.nav;
      localStorage.setItem("current-page", state.route);
      renderApp();
    });
  });

  appRoot.querySelector("#profile-trigger").addEventListener("click", () => openProfileModal(user));

  if (isAdmin) {
    const searchInput = appRoot.querySelector("#admin-global-search");
    const dropdown = appRoot.querySelector("#admin-search-dropdown");
    let debounce = null;
    searchInput.addEventListener("input", () => {
      clearTimeout(debounce);
      const q = searchInput.value.trim();
      if (!q) { dropdown.style.display = "none"; return; }
      debounce = setTimeout(async () => {
        try {
          const res = await api.adminSearch(q);
          const rows = [
            ...res.users.map((u) => `<div class="search-result-row" data-jump="users">👤 <strong>${u.legal_full_name}</strong> · ${u.email}</div>`),
            ...res.trades.map((t) => `<div class="search-result-row" data-jump="trades">⇄ ${t.seller_name || "Seller"} → ${t.buyer_name || "Buyer"} (${Number(t.kwh).toFixed(2)} kWh)</div>`),
          ];
          dropdown.innerHTML = rows.length ? rows.join("") : `<div class="search-result-row text-muted">No matches</div>`;
          dropdown.style.display = "block";
          dropdown.querySelectorAll("[data-jump]").forEach((r) => {
            r.addEventListener("click", () => {
              dropdown.style.display = "none";
              state.route = r.dataset.jump;
              renderApp();
            });
          });
        } catch {
          dropdown.style.display = "none";
        }
      }, 250);
    });
  }

  const viewContainer = appRoot.querySelector("#view-container");
  if (isAdmin) {
    await renderAdminView(viewContainer, state.route, user);
  } else if (state.route === "dashboard") {
    await renderDashboardView(viewContainer);
    state.refreshTimer = setInterval(() => {
      if (state.route === "dashboard" && state.user && !document.hidden) renderDashboardView(viewContainer);
    }, 2000);
  } else if (state.route === "devices") {
    await renderDevicesView(viewContainer);
  } else if (state.route === "summary") {
    await renderSummaryView(viewContainer);
  }
}

window.addEventListener("lumigrid:unauthorized", () => {
  state.user = null;
  state.route = null;
  renderApp();
});

(async function bootstrap() {
  if (getToken()) {
    try {
      const me = await api.getMe();
      state.user = me;
      setSession(getToken(), me);
    } catch {
      clearSession();
      state.user = null;
    }
  }
  renderApp();
})();
