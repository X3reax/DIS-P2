import { api } from "../api.js";
import { renderPriceTrendChart } from "../charts.js";

const REGION_NAMES = {
  SOUTH_WEST_FINLAND: "South-West Finland",
  NORTH_FINLAND: "North Finland",
  SOUTH_EAST_FINLAND: "South-East Finland",
};

export async function renderSummaryView(container) {
  let period = "24h";

  async function load() {
    container.innerHTML = `<div class="card text-muted">Loading historical summary from Analysis Layer...</div>`;
    try {
      const [s, trades] = await Promise.all([
        api.getSummary(period),
        api.getParticipantTrades(25),
      ]);
      const act = s.my_activity;
      const reg = s.regional_market;
      const netSign = Number(act.net_earnings_eur) >= 0 ? "+" : "-";
      const myPrice = s.my_selling_price_eur_kwh !== null ? Number(s.my_selling_price_eur_kwh) : null;

      container.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.9rem;flex-wrap:wrap;gap:0.75rem;">
          <div>
            <span style="font-weight:700;font-size:1.05rem;">My activity</span>
            <span class="card-subtitle" style="margin-left:0.5rem;">${s.period_label} · based on your meter readings and trades</span>
          </div>
          <div style="display:flex;align-items:center;gap:0.75rem;">
            <span class="status-pill pill-green">Net earnings ${netSign}€${Math.abs(Number(act.net_earnings_eur)).toFixed(2)}</span>
            <select id="summary-period" class="form-control" style="width:auto;padding:0.42rem 0.75rem;">
              <option value="24h" ${period === "24h" ? "selected" : ""}>Last 24 hours</option>
              <option value="7d" ${period === "7d" ? "selected" : ""}>Last 7 days</option>
              <option value="30d" ${period === "30d" ? "selected" : ""}>Last 30 days</option>
              <option value="all" ${period === "all" ? "selected" : ""}>All time</option>
            </select>
          </div>
        </div>

        <div class="grid-5">
          <div class="card">
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#e3f5ec;color:#16794f;">☀</span>
              <span class="card-subtitle" style="font-weight:600;color:var(--text-900);">Produced</span>
            </div>
            <div class="kpi-value">${Number(act.produced_kwh).toFixed(1)}<span class="kpi-unit">kWh</span></div>
            <div class="kpi-sub">All devices</div>
          </div>  
          <div class="card">
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#fef3e2;color:#d9822b;">⌂</span>
              <span class="card-subtitle" style="font-weight:600;color:var(--text-900);">Consumed</span>
            </div>
            <div class="kpi-value">${Number(act.consumed_kwh).toFixed(1)}<span class="kpi-unit">kWh</span></div>
            <div class="kpi-sub">Total used</div>
          </div>
          <div class="card">
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#eaf1ff;color:#2f6fed;">↑</span>
              <span class="card-subtitle" style="font-weight:600;color:var(--text-900);">Sold</span>
            </div>
            <div class="kpi-value">${Number(act.sold_kwh).toFixed(1)}<span class="kpi-unit">kWh</span></div>
            <div class="kpi-sub text-green">+€${Number(act.sold_eur).toFixed(2)} earned</div>
          </div>
          <div class="card">
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#eaf1ff;color:#2f6fed;">↓</span>
              <span class="card-subtitle" style="font-weight:600;color:var(--text-900);">Bought</span>
            </div>
            <div class="kpi-value">${Number(act.bought_kwh).toFixed(1)}<span class="kpi-unit">kWh</span></div>
            <div class="kpi-sub text-blue">-€${Number(act.bought_eur).toFixed(2)} spent</div>
          </div>
          <div class="card">
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#e3f5ec;color:#16794f;">🍃</span>
              <span class="card-subtitle" style="font-weight:600;color:var(--text-900);">CO₂ avoided</span>
            </div>
            <div class="kpi-value">${Number(act.co2_avoided_kg).toFixed(1)}<span class="kpi-unit">kg</span></div>
            <div class="kpi-sub">Est. 0.08 kg CO₂/kWh</div>
          </div>
        </div>

        <div style="margin:1.25rem 0 0.75rem;">
          <span style="font-weight:700;font-size:1.05rem;">My region · ${REGION_NAMES[reg.region_id] || reg.region_id}</span>
          <span class="card-subtitle" style="margin-left:0.5rem;">Aggregated, anonymous data from your region only</span>
        </div>

        <div class="grid-summary-bot">
          <div class="card">
            <div class="card-header" style="align-items:flex-start;flex-wrap:wrap;">
              <div>
                <div class="card-title">Market price</div>
                <div class="card-subtitle">Average price of trades in your region</div>
              </div>
              <div style="display:flex;gap:1.1rem;font-size:0.8rem;">
                <div><div class="card-subtitle">Average</div><strong>${reg.avg_price_eur_kwh ? `€${Number(reg.avg_price_eur_kwh).toFixed(2)}/kWh` : "—"}</strong></div>
                <div><div class="card-subtitle">Highest${reg.highest_date ? ` · ${reg.highest_date}` : ""}</div><strong>${reg.highest_price_eur_kwh ? `€${Number(reg.highest_price_eur_kwh).toFixed(2)}/kWh` : "—"}</strong></div>
                <div><div class="card-subtitle">Lowest${reg.lowest_date ? ` · ${reg.lowest_date}` : ""}</div><strong>${reg.lowest_price_eur_kwh ? `€${Number(reg.lowest_price_eur_kwh).toFixed(2)}/kWh` : "—"}</strong></div>
              </div>
            </div>
            ${renderPriceTrendChart(reg.price_trend, myPrice)}
          </div>

          <div class="card">
            <div class="card-header">
              <div class="card-title-wrap">
                <span class="card-icon" style="background:#eaf1ff;color:#2f6fed;">⇄</span>
                <div>
                  <div class="card-title">Regional trading</div>
                  <div class="card-subtitle">${s.period_label}</div>
                </div>
              </div>
            </div>
            <div class="earnings-rows">
              <div class="earnings-row">
                <span class="text-muted">Energy traded</span>
                <strong>${Number(reg.energy_traded_kwh).toFixed(2)} kWh</strong>
              </div>
              <div class="earnings-row">
                <span class="text-muted">Trades</span>
                <strong>${reg.trade_count}</strong>
              </div>
              <div class="earnings-row">
                <span class="text-muted">Average price</span>
                <strong>${reg.avg_price_eur_kwh ? `€${Number(reg.avg_price_eur_kwh).toFixed(2)}/kWh` : "—"}</strong>
              </div>
            </div>
          </div>
        </div>

        <div class="card" style="margin-top:1.15rem;">
          <div class="card-header">
            <div class="card-title">My Recent Trades (Anonymized)</div>
            <span class="card-subtitle">Counterpart identities are hidden for privacy</span>
          </div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Executed At</th>
                  <th>Side</th>
                  <th>Volume</th>
                  <th>Price</th>
                  <th>Total</th>
                </tr>
              </thead>
              <tbody>
                ${trades.length === 0 ? `<tr><td colspan="5" class="text-muted">No trades executed yet.</td></tr>` : trades.map((t) => `
                  <tr>
                    <td>${new Date(t.executed_at).toLocaleString()}</td>
                    <td><span class="status-pill ${t.side === "SELL" ? "pill-green" : "pill-blue"}">${t.side}</span></td>
                    <td>${Number(t.kwh).toFixed(4)} kWh</td>
                    <td>€${Number(t.price_eur_kwh).toFixed(4)}/kWh</td>
                    <td><strong>€${Number(t.amount_eur).toFixed(4)}</strong></td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      `;

      container.querySelector("#summary-period").addEventListener("change", (e) => {
        period = e.target.value;
        load();
      });
    } catch (err) {
      container.innerHTML = `<div class="card text-amber">Failed to load summary: ${err.detail || err.message}</div>`;
    }
  }

  await load();
}
