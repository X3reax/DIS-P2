import { api } from "../api.js";
import { renderDonutGauge, renderDualAreaChart, renderPieChart, renderSparkline } from "../charts.js";

export async function renderDashboardView(container) {
  // Present live energy, battery, earnings, and monthly wallet data for the signed-in participant.
  if (!container.dataset.loaded) {
    container.innerHTML = `<div class="card text-muted">Loading live telemetry...</div>`;
  }
  try {
    const d = await api.getDashboard();
    const snapshot = JSON.stringify(d);

    // Avoid rebuilding charts and event handlers when a refresh returns unchanged data.
    if (
      container.dataset.loaded === "true" &&
      container.dataset.snapshot === snapshot
    ) {
      return;
    }

    const prod = Number(d.latest_production_kw || 0).toFixed(1);
    const cons = Number(d.latest_consumption_kw || 0).toFixed(1);
    const surp = Number(d.latest_surplus_sold_kw || 0).toFixed(1);

    const lastStr = d.last_update
      ? new Date(d.last_update).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
      : "No readings";

    const topUpdateEl = document.getElementById("header-last-update");
    if (topUpdateEl) topUpdateEl.textContent = `Last update: ${lastStr}`;

    const src = d.consumption_sources;
    const bat = d.battery_storage;
    const earn = d.earnings_today;
    const netSign = Number(earn.net_eur) >= 0 ? "+" : "-";
    const fmtSignedEur = (v) => {
      const n = Number(v || 0);
      if (n > 0) return `+€${n.toFixed(2)}`;
      if (n < 0) return `-€${Math.abs(n).toFixed(2)}`;
      return "€0.00";
    };
    const walVal = Number(earn.wallet_balance_eur || 0);
    const walColor = walVal > 0 ? "var(--emerald-700)" : (walVal < 0 ? "var(--amber-600)" : "var(--navy-900)");
    const stype = earn.projected_settlement_type || (walVal > 0 ? "REFUND" : (walVal < 0 ? "INVOICE" : "ZERO"));
    const badgeClass = stype === "REFUND" ? "pill-green" : (stype === "INVOICE" ? "pill-amber" : "pill-gray");
    const badgeText = stype === "REFUND" ? "Monthly Refund" : (stype === "INVOICE" ? "Monthly Invoice" : "Balanced (€0.00)");
    const nextResetStr = earn.next_reset_at
      ? new Date(earn.next_reset_at).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" })
      : "1st of next month";

    const flagsNotice = (!d.buy_enabled || !d.sell_enabled)
      ? `<div class="card" style="margin-bottom:1rem;border-left:4px solid var(--amber-600);background:#fffcf5;">
           <strong>Trading restriction active:</strong>
           ${!d.sell_enabled ? "Selling is currently paused by an Administrator. " : ""}
           ${!d.buy_enabled ? "Buying is currently paused by an Administrator." : ""}
         </div>`
      : "";

    container.innerHTML = `
      ${flagsNotice}
      <div class="grid-3">
        <div class="card kpi-card">
          <div>
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#e3f5ec;color:#16794f;">☀</span>
              <span class="card-subtitle" style="font-weight:600;color:var(--text-900);">Latest Production</span>
            </div>
            <div class="kpi-value">${prod}<span class="kpi-unit">kW</span></div>
          </div>
          ${renderSparkline(d.sparkline_production, "#16794f", "rgba(22,121,79,0.14)")}
        </div>

        <div class="card kpi-card">
          <div>
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#fef3e2;color:#d9822b;">⌂</span>
              <span class="card-subtitle" style="font-weight:600;color:var(--text-900);">Latest Consumption</span>
            </div>
            <div class="kpi-value">${cons}<span class="kpi-unit">kW</span></div>
          </div>
          ${renderSparkline(d.sparkline_consumption, "#d9822b", "rgba(217,130,43,0.14)")}
        </div>

        <div class="card kpi-card">
          <div>
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#eaf1ff;color:#2f6fed;">↑</span>
              <span class="card-subtitle" style="font-weight:600;color:var(--text-900);">Latest Surplus Sold</span>
            </div>
            <div class="kpi-value">${surp}<span class="kpi-unit">kW</span></div>
          </div>
          ${renderSparkline(d.sparkline_surplus, "#2f6fed", "rgba(47,111,237,0.14)")}
        </div>
      </div>

      <div class="grid-dashboard-mid">
        <div class="card">
          <div class="card-header">
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#eaf1ff;color:#2f6fed;">↗</span>
              <span class="card-title">Consumption &amp; Production</span>
            </div>
            <div style="display:flex;gap:1rem;font-size:0.78rem;">
              <span><span style="color:#16794f;font-weight:700;">—</span> Production</span>
              <span><span style="color:#d9822b;font-weight:700;">—</span> Consumption</span>
            </div>
          </div>
          ${renderDualAreaChart(d.today_series)}
        </div>

        <div class="card">
          <div class="card-header">
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#e3f5ec;color:#16794f;">◔</span>
              <span class="card-title">Source of Consumption (Today)</span>
            </div>
          </div>
          ${renderPieChart([
            { value: Number(src.generator_pct), color: "#16794f" },
            { value: Number(src.battery_pct), color: "#6fd4b6" },
            { value: Number(src.market_pct), color: "#2f6fed" },
            { value: Number(src.unmatched_pct || 0), color: "#c4ccd6" },
          ])}
          <div style="margin-top:0.9rem;display:flex;flex-direction:column;gap:0.35rem;font-size:0.82rem;">
            <div><span style="display:inline-block;width:10px;height:10px;border-radius:3px;background:#16794f;margin-right:6px;"></span><strong>${src.generator_pct}%</strong> Own Generation (direct)</div>
            <div><span style="display:inline-block;width:10px;height:10px;border-radius:3px;background:#6fd4b6;margin-right:6px;"></span><strong>${src.battery_pct}%</strong> Battery</div>
            <div><span style="display:inline-block;width:10px;height:10px;border-radius:3px;background:#2f6fed;margin-right:6px;"></span><strong>${src.market_pct}%</strong> Bought on the market</div>
            <div><span style="display:inline-block;width:10px;height:10px;border-radius:3px;background:#c4ccd6;margin-right:6px;"></span><strong>${src.unmatched_pct || 0}%</strong> Not covered</div>
          </div>
        </div>

        <div class="card" style="display:flex;flex-direction:column;justify-content:space-between;">
          <div class="card-header">
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#e3f5ec;color:#16794f;">🔋</span>
              <span class="card-title">Battery Storage Balance</span>
            </div>
          </div>
          ${bat.has_battery
            ? renderDonutGauge(bat.percentage, `${bat.percentage}%`, `(${Number(bat.stored_kwh).toFixed(1)} kWh)`)
            : `<div style="text-align:center;padding:2.2rem 0.5rem;">
                 <div class="status-pill pill-gray">No Battery Registered</div>
                 <p class="card-subtitle" style="margin-top:0.75rem;">Register a battery in Devices to track storage.</p>
               </div>`}
          <div class="card-subtitle" style="text-align:center;">
            ${bat.has_battery ? `Max capacity: ${Number(bat.capacity_max_kwh).toFixed(1)} kWh` : ""}
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title-wrap">
            <span class="card-icon" style="background:#fef3e2;color:#d9822b;">€</span>
            <span class="card-title">Earnings (Today)</span>
          </div>
        </div>
        <div class="earnings-layout">
          <div class="earnings-rows">
            <div class="earnings-row">
              <span><span class="status-pill pill-green" style="padding:0.2rem 0.45rem;margin-right:0.5rem;">↑</span>You sold</span>
              <span class="text-green">€${Number(earn.sold_eur).toFixed(2)}</span>
            </div>
            <div class="earnings-row">
              <span><span class="status-pill pill-blue" style="padding:0.2rem 0.45rem;margin-right:0.5rem;">↓</span>You paid</span>
              <span class="text-blue">-€${Number(earn.paid_eur).toFixed(2)}</span>
            </div>
            <div class="earnings-row">
              <span><span class="status-pill pill-green" style="padding:0.2rem 0.45rem;margin-right:0.5rem;">+</span>Net today</span>
              <span class="${Number(earn.net_eur) >= 0 ? "text-green" : "text-amber"}">${netSign}€${Math.abs(Number(earn.net_eur)).toFixed(2)}</span>
            </div>
          </div>
          <div class="wallet-box">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;">
              <div class="card-subtitle" style="font-weight:600;">💳 Monthly Wallet (now)</div>
              <span class="status-pill ${badgeClass}">${badgeText}</span>
            </div>
            <div class="wallet-amount" style="color:${walColor};">${fmtSignedEur(walVal)}</div>
            <div class="card-subtitle">Start of day: ${fmtSignedEur(earn.balance_start_of_day_eur)}</div>
            <div class="card-subtitle" style="margin-top:0.25rem;">Resets to €0.00 on <strong>${nextResetStr}</strong></div>
            ${earn.last_settlement_balance_eur !== null && earn.last_settlement_balance_eur !== undefined
              ? `<div class="card-subtitle" style="margin-top:0.2rem;">Last month: ${fmtSignedEur(earn.last_settlement_balance_eur)} (${earn.last_settlement_type})</div>`
              : ""}
          </div>
        </div>
      </div>
    `;

    container.dataset.loaded = "true";
    container.dataset.snapshot = snapshot;

  } catch (err) {
    console.error("Dashboard refresh failed:", err);

    if (container.dataset.loaded !== "true") {
      container.innerHTML = `<div class="card text-amber">Failed to load dashboard: ${err.detail || err.message}</div>`;
    }
  }
}
