import { api } from "../api.js";
import { showModal, showToast } from "../app.js";
import { renderDonutGauge, renderFinlandMap, renderSparkline } from "../charts.js";

export async function renderAdminView(container, section, currentUser) {
  if (section === "control-center") {
    await renderControlCenter(container);
  } else if (section === "users") {
    await renderUserManagement(container, currentUser);
  } else if (section === "trades") {
    await renderTradeManagement(container);
  } else if (section === "analysis") {
    await renderAnalysisView(container);
  } else if (section === "audit") {
    await renderAuditLogsView(container, currentUser);
  }
}

async function renderControlCenter(container) {
  let mapZoom = 1;
  container.innerHTML = `<div class="card text-muted">Loading cross-region telemetry...</div>`;
  try {
    const ov = await api.getAdminOverview();
    const pctOnline = ov.total_systems > 0 ? Math.round((ov.systems_online / ov.total_systems) * 100) : 0;

    function draw() {
      container.innerHTML = `
        <div class="grid-3">
          <div class="card kpi-card">
            <div>
              <div class="card-title-wrap">
                <span class="card-icon" style="background:#eaf1ff;color:#2f6fed;">☷</span>
                <span class="card-subtitle" style="font-weight:600;color:var(--text-900);">Systems Online</span>
              </div>
              <div class="kpi-value">${ov.systems_online} <span class="text-muted" style="font-size:1.1rem;font-weight:500;">/ ${ov.total_systems}</span></div>
            </div>
            <div style="width:78px;height:78px;flex-shrink:0;">
              ${renderDonutGauge(pctOnline, `${pctOnline}%`, "", "#2f6fed", 78)}
            </div>
          </div>

          <div class="card kpi-card">
            <div>
              <div class="card-title-wrap">
                <span class="card-icon" style="background:#fef3e2;color:#d9822b;">⌂</span>
                <span class="card-subtitle" style="font-weight:600;color:var(--text-900);">Total Consumption</span>
              </div>
              <div class="kpi-value">${Number(ov.total_consumption_kw).toFixed(1)}<span class="kpi-unit">kW</span></div>
            </div>
            ${renderSparkline(ov.sparkline_consumption_kw, "#d9822b", "rgba(217,130,43,0.14)")}
          </div>

          <div class="card kpi-card">
            <div>
              <div class="card-title-wrap">
                <span class="card-icon" style="background:#e3f5ec;color:#16794f;">☀</span>
                <span class="card-subtitle" style="font-weight:600;color:var(--text-900);">Total Production</span>
              </div>
              <div class="kpi-value">${Number(ov.total_production_kw).toFixed(1)}<span class="kpi-unit">kW</span></div>
            </div>
            ${renderSparkline(ov.sparkline_production_kw, "#16794f", "rgba(22,121,79,0.14)")}
          </div>
        </div>

        <div class="card">
          <div class="card-header">
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#eaf1ff;color:#2f6fed;">☍</span>
              <div>
                <div class="card-title">Regional Overview</div>
                <div class="card-subtitle">Live consumption and production by region.</div>
              </div>
            </div>
            <div style="display:flex;gap:0.45rem;flex-wrap:wrap;">
              ${ov.regions.map((r) => `
                <span class="status-pill ${r.online ? "pill-green" : "pill-red"}">
                  ${r.region_id.replace("_FINLAND", "").replace("_", "-")}: ${r.online ? "Online" : "Offline"}
                </span>
              `).join("")}
            </div>
          </div>
          ${renderFinlandMap(ov.regions, mapZoom)}
        </div>
      `;

      container.querySelectorAll("[data-map-zoom]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const act = btn.dataset.mapZoom;
          if (act === "in") mapZoom = Math.min(1.6, mapZoom + 0.15);
          else if (act === "out") mapZoom = Math.max(0.75, mapZoom - 0.15);
          else mapZoom = 1;
          draw();
        });
      });
    }

    draw();
  } catch (err) {
    container.innerHTML = `<div class="card text-amber">Failed to load admin overview: ${err.detail || err.message}</div>`;
  }
}

async function renderUserManagement(container, currentUser) {
  let filterRegion = "";
  let filterRole = "";
  let searchQ = "";

  async function load() {
    container.innerHTML = `<div class="card text-muted">Loading users across regions...</div>`;
    try {
      const users = await api.getAdminUsers({ region_id: filterRegion, role: filterRole, q: searchQ });
      container.innerHTML = `
        <div class="card">
          <div class="card-header" style="flex-wrap:wrap;">
            <div>
              <div class="card-title">User &amp; Permission Management</div>
              <div class="card-subtitle">Your Admin Level: <strong>L${currentUser.admin_level}</strong> · Market changes require L2+, User creation L3+, Deletion/Promotion L4+</div>
            </div>
            <div style="display:flex;gap:0.55rem;flex-wrap:wrap;align-items:center;">
              <input id="um-search" class="form-control" style="width:190px;padding:0.42rem 0.7rem;" placeholder="Filter name or email..." value="${searchQ}" />
              <select id="um-region" class="form-control" style="width:auto;padding:0.42rem 0.7rem;">
                <option value="">All Regions</option>
                <option value="SOUTH_WEST_FINLAND" ${filterRegion === "SOUTH_WEST_FINLAND" ? "selected" : ""}>South-West</option>
                <option value="NORTH_FINLAND" ${filterRegion === "NORTH_FINLAND" ? "selected" : ""}>North</option>
                <option value="SOUTH_EAST_FINLAND" ${filterRegion === "SOUTH_EAST_FINLAND" ? "selected" : ""}>South-East</option>
              </select>
              <select id="um-role" class="form-control" style="width:auto;padding:0.42rem 0.7rem;">
                <option value="">All Roles</option>
                <option value="MARKET_PARTICIPANT" ${filterRole === "MARKET_PARTICIPANT" ? "selected" : ""}>Participants</option>
                <option value="ADMINISTRATOR" ${filterRole === "ADMINISTRATOR" ? "selected" : ""}>Administrators</option>
              </select>
              <button type="button" id="um-create-btn" class="btn btn-primary btn-sm">+ Create User</button>
            </div>
          </div>

          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name / Email</th>
                  <th>Role</th>
                  <th>Region / Level</th>
                  <th>Devices</th>
                  <th>Trading Flags</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                ${users.map((u) => `
                  <tr>
                    <td>
                      <div style="font-weight:700;">${u.legal_full_name}</div>
                      <div class="card-subtitle">${u.email}</div>
                    </td>
                    <td><span class="status-pill ${u.role === "ADMINISTRATOR" ? "pill-blue" : "pill-gray"}">${u.role === "ADMINISTRATOR" ? "Admin" : "Participant"}</span></td>
                    <td>${u.role === "ADMINISTRATOR" ? `<strong>Level ${u.admin_level}</strong>` : (u.region_id || "—")}</td>
                    <td>${u.role === "MARKET_PARTICIPANT" ? u.device_count : "—"}</td>
                    <td>
                      ${u.role === "MARKET_PARTICIPANT" ? `
                        <button class="btn btn-sm ${u.buy_enabled ? "btn-secondary" : "btn-danger"}" data-toggle-flag="buy" data-uid="${u.id}">
                          Buy: ${u.buy_enabled ? "ON" : "OFF"}
                        </button>
                        <button class="btn btn-sm ${u.sell_enabled ? "btn-secondary" : "btn-danger"}" data-toggle-flag="sell" data-uid="${u.id}">
                          Sell: ${u.sell_enabled ? "ON" : "OFF"}
                        </button>
                      ` : "—"}
                    </td>
                    <td>
                      ${u.role === "ADMINISTRATOR"
                        ? `<button class="btn btn-secondary btn-sm" data-edit-level="${u.id}" data-cur-lvl="${u.admin_level}">Level</button>`
                        : ""}
                      <button class="btn btn-danger btn-sm" data-del-user="${u.id}" data-uname="${u.legal_full_name}">Remove</button>
                    </td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      `;

      container.querySelector("#um-region").addEventListener("change", (e) => { filterRegion = e.target.value; load(); });
      container.querySelector("#um-role").addEventListener("change", (e) => { filterRole = e.target.value; load(); });
      container.querySelector("#um-search").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { searchQ = e.target.value; load(); }
      });

      container.querySelector("#um-create-btn").addEventListener("click", () => openCreateUserModal(load));

      container.querySelectorAll("[data-toggle-flag]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const u = users.find((x) => x.id === btn.dataset.uid);
          const flag = btn.dataset.toggleFlag;
          const nextVal = flag === "buy" ? !u.buy_enabled : !u.sell_enabled;
          showModal({
            title: `${nextVal ? "Enable" : "Disable"} ${flag.toUpperCase()} for ${u.legal_full_name}`,
            bodyHtml: `
              <form id="perm-form">
                <p class="card-subtitle" style="margin-bottom:0.8rem;">This action is recorded in the immutable administrator audit log.</p>
                <div class="form-group">
                  <label class="form-label">Reason (required)</label>
                  <input name="reason" class="form-control" placeholder="e.g. Grid emergency or REMIT compliance" minlength="3" required />
                </div>
                <div class="modal-footer">
                  <button type="button" class="btn btn-secondary" data-close-modal>Cancel</button>
                  <button type="submit" class="btn btn-primary">Confirm</button>
                </div>
              </form>
            `,
            onMount: (modal, close) => {
              modal.querySelector("#perm-form").addEventListener("submit", async (ev) => {
                ev.preventDefault();
                const reason = new FormData(ev.target).get("reason");
                try {
                  await api.updateParticipantPermissions(u.id, {
                    buy_enabled: flag === "buy" ? nextVal : undefined,
                    sell_enabled: flag === "sell" ? nextVal : undefined,
                    reason,
                    version: u.participant_version || 1,
                  });
                  close();
                  showToast("Participant permissions updated & logged", "success");
                  await load();
                } catch (err) {
                  showToast(err.detail || "Permission update failed", err.status === 409 ? "warn" : "error");
                  if (err.status === 409) { close(); await load(); }
                }
              });
            },
          });
        });
      });

      container.querySelectorAll("[data-edit-level]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const uid = btn.dataset.editLevel;
          const curLvl = btn.dataset.curLvl;
          showModal({
            title: "Update Administrator Level",
            bodyHtml: `
              <form id="lvl-form">
                <div class="form-group">
                  <label class="form-label">New Admin Level (1-5)</label>
                  <input name="admin_level" type="number" min="1" max="5" class="form-control" value="${curLvl}" required />
                </div>
                <div class="form-group">
                  <label class="form-label">Reason</label>
                  <input name="reason" class="form-control" minlength="3" required />
                </div>
                <div class="modal-footer">
                  <button type="button" class="btn btn-secondary" data-close-modal>Cancel</button>
                  <button type="submit" class="btn btn-primary">Update Level</button>
                </div>
              </form>
            `,
            onMount: (modal, close) => {
              modal.querySelector("#lvl-form").addEventListener("submit", async (ev) => {
                ev.preventDefault();
                const fd = new FormData(ev.target);
                try {
                  await api.updateAdminLevel(uid, {
                    admin_level: Number(fd.get("admin_level")),
                    reason: fd.get("reason"),
                  });
                  close();
                  showToast("Admin level updated", "success");
                  await load();
                } catch (err) {
                  showToast(err.detail || "Failed to update admin level", "error");
                }
              });
            },
          });
        });
      });

      container.querySelectorAll("[data-del-user]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const reason = window.prompt(`Reason for removing/anonymizing ${btn.dataset.uname}:`, "GDPR / Account closure");
          if (!reason) return;
          try {
            await api.deleteAdminUser(btn.dataset.delUser, reason);
            showToast("User removed / anonymized & logged", "success");
            await load();
          } catch (err) {
            showToast(err.detail || "Delete failed", "error");
          }
        });
      });
    } catch (err) {
      container.innerHTML = `<div class="card text-amber">Failed to load users: ${err.detail || err.message}</div>`;
    }
  }

  await load();
}

function openCreateUserModal(onCreated) {
  showModal({
    title: "Create New User",
    bodyHtml: `
      <form id="admin-create-user-form">
        <div class="form-group">
          <label class="form-label">Full Name</label>
          <input name="legal_full_name" class="form-control" required />
        </div>
        <div class="form-group">
          <label class="form-label">Email</label>
          <input name="email" type="email" class="form-control" required />
        </div>
        <div class="form-group">
          <label class="form-label">Password</label>
          <input name="password" type="password" class="form-control" minlength="4" required />
        </div>
        <div class="form-group">
          <label class="form-label">Role</label>
          <select name="role" id="cu-role" class="form-control">
            <option value="MARKET_PARTICIPANT">Market Participant</option>
            <option value="ADMINISTRATOR">Administrator</option>
          </select>
        </div>
        <div class="form-group" id="cu-region-wrap">
          <label class="form-label">Region</label>
          <select name="region_id" class="form-control">
            <option value="SOUTH_WEST_FINLAND">South-West Finland</option>
            <option value="NORTH_FINLAND">North Finland</option>
            <option value="SOUTH_EAST_FINLAND">South-East Finland</option>
          </select>
        </div>
        <div class="form-group" id="cu-level-wrap" style="display:none;">
          <label class="form-label">Admin Level (1-5)</label>
          <input name="admin_level" type="number" min="1" max="5" class="form-control" value="2" />
        </div>
        <div class="modal-footer">
          <button type="button" class="btn btn-secondary" data-close-modal>Cancel</button>
          <button type="submit" class="btn btn-primary">Create</button>
        </div>
      </form>
    `,
    onMount: (modal, close) => {
      const roleSel = modal.querySelector("#cu-role");
      const regWrap = modal.querySelector("#cu-region-wrap");
      const lvlWrap = modal.querySelector("#cu-level-wrap");
      roleSel.addEventListener("change", () => {
        const isAdm = roleSel.value === "ADMINISTRATOR";
        regWrap.style.display = isAdm ? "none" : "block";
        lvlWrap.style.display = isAdm ? "block" : "none";
      });
      modal.querySelector("#admin-create-user-form").addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.target);
        const role = fd.get("role");
        try {
          await api.createAdminUser({
            legal_full_name: fd.get("legal_full_name"),
            email: fd.get("email"),
            password: fd.get("password"),
            role,
            region_id: role === "MARKET_PARTICIPANT" ? fd.get("region_id") : null,
            admin_level: role === "ADMINISTRATOR" ? Number(fd.get("admin_level")) : null,
            initial_balance_eur: "0.000000",
          });
          close();
          showToast("User created & audited", "success");
          onCreated();
        } catch (err) {
          showToast(err.detail || "Creation failed", "error");
        }
      });
    },
  });
}

async function renderTradeManagement(container) {
  let regionFilter = "";
  async function load() {
    container.innerHTML = `<div class="card text-muted">Loading trades and orders...</div>`;
    try {
      const [trades, orders] = await Promise.all([
        api.getAdminTrades({ region_id: regionFilter }),
        api.getAdminOrders({ region_id: regionFilter }),
      ]);
      container.innerHTML = `
        <div class="card" style="margin-bottom:1.15rem;">
          <div class="card-header">
            <div>
              <div class="card-title">Executed Trades (Global Supervision)</div>
              <div class="card-subtitle">Administrators see full buyer &amp; seller identities</div>
            </div>
            <select id="tm-region" class="form-control" style="width:auto;padding:0.42rem 0.7rem;">
              <option value="">All Regions</option>
              <option value="SOUTH_WEST_FINLAND" ${regionFilter === "SOUTH_WEST_FINLAND" ? "selected" : ""}>South-West</option>
              <option value="NORTH_FINLAND" ${regionFilter === "NORTH_FINLAND" ? "selected" : ""}>North</option>
              <option value="SOUTH_EAST_FINLAND" ${regionFilter === "SOUTH_EAST_FINLAND" ? "selected" : ""}>South-East</option>
            </select>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Time</th><th>Region</th><th>Seller</th><th>Buyer</th><th>Volume</th><th>Price</th><th>Amount</th></tr></thead>
              <tbody>
                ${trades.slice(0, 40).map((t) => `
                  <tr>
                    <td>${new Date(t.executed_at).toLocaleString()}</td>
                    <td><span class="status-pill pill-gray">${t.region_id}</span></td>
                    <td>${t.seller_name || t.sell_order_id}</td>
                    <td>${t.buyer_name || t.buy_order_id}</td>
                    <td>${Number(t.kwh).toFixed(4)} kWh</td>
                    <td>€${Number(t.price_eur_kwh).toFixed(4)}</td>
                    <td><strong>€${Number(t.amount_eur).toFixed(4)}</strong></td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>

        <div class="card">
          <div class="card-header"><div class="card-title">Recent Orders (${orders.length})</div></div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Interval</th><th>Region</th><th>Side</th><th>Initial kWh</th><th>Remaining</th><th>Ask Price</th><th>Status</th></tr></thead>
              <tbody>
                ${orders.slice(0, 30).map((o) => `
                  <tr>
                    <td>${new Date(o.interval_start).toLocaleString()}</td>
                    <td>${o.region_id}</td>
                    <td><span class="status-pill ${o.side === "SELL" ? "pill-green" : "pill-blue"}">${o.side}</span></td>
                    <td>${Number(o.initial_kwh).toFixed(4)}</td>
                    <td>${Number(o.remaining_kwh).toFixed(4)}</td>
                    <td>${o.price_eur_kwh ? `€${Number(o.price_eur_kwh).toFixed(4)}` : "Market"}</td>
                    <td><span class="status-pill ${o.status === "FILLED" ? "pill-green" : (o.status === "EXPIRED" ? "pill-amber" : "pill-gray")}">${o.status}</span></td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      `;
      container.querySelector("#tm-region").addEventListener("change", (e) => { regionFilter = e.target.value; load(); });
    } catch (err) {
      container.innerHTML = `<div class="card text-amber">Failed to load trades: ${err.detail || err.message}</div>`;
    }
  }
  await load();
}

async function renderAnalysisView(container) {
  let period = "7d";
  async function load() {
    container.innerHTML = `<div class="card text-muted">Querying read-only Analysis Layer replicas...</div>`;
    try {
      const a = await api.getAdminAnalysis(period);
      container.innerHTML = `
        <div class="card" style="margin-bottom:1.15rem;">
          <div class="card-header">
            <div>
              <div class="card-title">Cross-Region Read-Only Analysis Layer</div>
              <div class="card-subtitle">Executed against read-only replicas — zero impact on live trading</div>
            </div>
            <select id="an-period" class="form-control" style="width:auto;padding:0.42rem 0.7rem;">
              <option value="24h" ${period === "24h" ? "selected" : ""}>Last 24h</option>
              <option value="7d" ${period === "7d" ? "selected" : ""}>Last 7d</option>
              <option value="30d" ${period === "30d" ? "selected" : ""}>Last 30d</option>
              <option value="all" ${period === "all" ? "selected" : ""}>All time</option>
            </select>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Region</th><th>Status</th><th>Participants</th><th>Production</th><th>Consumption</th><th>Traded</th><th>Volume (€)</th><th>Avg Price</th></tr></thead>
              <tbody>
                ${a.regions.map((r) => `
                  <tr>
                    <td><strong>${r.region_id}</strong></td>
                    <td><span class="status-pill ${r.online ? "pill-green" : "pill-red"}">${r.online ? "Online" : "Offline"}</span></td>
                    <td>${r.participant_count}</td>
                    <td>${Number(r.total_production_kwh).toFixed(2)} kWh</td>
                    <td>${Number(r.total_consumption_kwh).toFixed(2)} kWh</td>
                    <td>${Number(r.total_energy_traded_kwh).toFixed(2)} kWh (${r.trade_count})</td>
                    <td>€${Number(r.total_monetary_volume_eur).toFixed(2)}</td>
                    <td>${r.average_execution_price_eur_kwh ? `€${Number(r.average_execution_price_eur_kwh).toFixed(4)}/kWh` : "—"}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>

        <div class="grid-2">
          <div class="card">
            <div class="card-header"><div class="card-title">Energy Source Capacity Mix</div></div>
            <div class="table-wrap">
              <table>
                <thead><tr><th>Source</th><th>Devices</th><th>Total Capacity</th></tr></thead>
                <tbody>
                  ${a.energy_source_mix.map((m) => `
                    <tr>
                      <td><strong>${m.source}</strong></td>
                      <td>${m.device_count}</td>
                      <td>${Number(m.total_capacity_kw).toFixed(1)} ${m.source === "BATTERY_STORAGE" ? "kWh" : "kW"}</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          </div>

          <div class="card">
            <div class="card-header"><div class="card-title">REMIT Price Anomaly &amp; Restriction Watchlist</div></div>
            ${a.price_alerts.length === 0 ? `<div class="text-muted">No anomalies detected.</div>` : a.price_alerts.map((al) => `
              <div class="earnings-row" style="margin-bottom:0.5rem;">
                <div>
                  <span class="status-pill ${al.alert_type === "HIGH_ASK_PRICE" ? "pill-amber" : "pill-red"}">${al.alert_type}</span>
                  <strong style="margin-left:0.4rem;">${al.participant_name}</strong>
                  <div class="card-subtitle">${al.detail}</div>
                </div>
                <span class="card-subtitle">${al.region_id}</span>
              </div>
            `).join("")}
          </div>
        </div>
      `;
      container.querySelector("#an-period").addEventListener("change", (e) => { period = e.target.value; load(); });
    } catch (err) {
      container.innerHTML = `<div class="card text-amber">Analysis Layer unavailable: ${err.detail || err.message}</div>`;
    }
  }
  await load();
}

async function renderAuditLogsView(container, currentUser) {
  container.innerHTML = `<div class="card text-muted">Loading audit logs...</div>`;
  try {
    const [logs, actions] = await Promise.all([api.getAuditLogs(100), api.getAdminActions()]);
    container.innerHTML = `
      <div class="card" style="margin-bottom:1.15rem;">
        <div class="card-header">
          <div>
            <div class="card-title">Immutable Administrator Audit Log (ACTION_PERFORMED)</div>
            <div class="card-subtitle">Append-only record of administrative actions across the platform</div>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Timestamp</th><th>Administrator</th><th>Action</th><th>Target Region</th><th>Reason</th><th>Details</th></tr></thead>
            <tbody>
              ${logs.map((l) => `
                <tr>
                  <td>${new Date(l.ts).toLocaleString()}</td>
                  <td><strong>${l.admin_name}</strong> <span class="status-pill pill-blue">L${l.admin_level}</span></td>
                  <td><span class="mono">${l.action_name}</span></td>
                  <td>${l.target_region_id || "Global"}</td>
                  <td>${l.reason || "—"}</td>
                  <td class="mono">${l.details || ""}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title">Administrator Action Catalog (ADMINISTRATOR_ACTION)</div>
          <span class="card-subtitle">Your level: L${currentUser.admin_level}</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Action</th><th>Min Required Level</th><th>Description</th></tr></thead>
            <tbody>
              ${actions.map((a) => `
                <tr>
                  <td class="mono"><strong>${a.action}</strong></td>
                  <td><span class="status-pill ${currentUser.admin_level >= a.minimum_required_level ? "pill-green" : "pill-amber"}">Level ${a.minimum_required_level}</span></td>
                  <td>${a.reason}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    `;
  } catch (err) {
    container.innerHTML = `<div class="card text-amber">Failed to load audit logs: ${err.detail || err.message}</div>`;
  }
}
