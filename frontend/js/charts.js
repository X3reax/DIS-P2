/**
 * Pure SVG charting & Finland regional map utilities (zero external dependencies).
 */

export function renderSparkline(values, strokeColor = "#16794f", fillColor = "rgba(22,121,79,0.14)") {
  const pts = (values && values.length >= 2) ? values : [0, 0];
  const w = 96;
  const h = 38;
  const pad = 4;
  const min = Math.min(...pts, 0);
  const max = Math.max(...pts, min + 1);
  const span = max - min || 1;

  const coords = pts.map((v, i) => {
    const x = pad + (i / (pts.length - 1)) * (w - pad * 2);
    const y = h - pad - ((v - min) / span) * (h - pad * 2);
    return [x, y];
  });

  const linePath = coords.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const areaPath = `${linePath} L${coords[coords.length - 1][0].toFixed(1)},${h - pad} L${coords[0][0].toFixed(1)},${h - pad} Z`;

  return `
    <svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true">
      <path d="${areaPath}" fill="${fillColor}" />
      <path d="${linePath}" fill="none" stroke="${strokeColor}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" />
    </svg>
  `;
}

export function renderDualAreaChart(series) {
  if (!series || series.length === 0) {
    return `<div class="text-muted" style="padding:3rem 0;text-align:center;">No interval telemetry recorded yet.</div>`;
  }
  const data = series.slice(-48);
  const w = 520;
  const h = 230;
  const ml = 42;
  const mr = 18;
  const mt = 18;
  const mb = 28;
  const cw = w - ml - mr;
  const ch = h - mt - mb;

  const maxVal = Math.max(
    1,
    ...data.map((d) => Math.max(d.production_kw || 0, d.consumption_kw || 0))
  );
  const yMax = Math.ceil(maxVal * 1.15);

  const toX = (i) => ml + (data.length === 1 ? cw / 2 : (i / (data.length - 1)) * cw);
  const toY = (v) => mt + ch - (v / yMax) * ch;

  const prodPts = data.map((d, i) => [toX(i), toY(d.production_kw || 0)]);
  const consPts = data.map((d, i) => [toX(i), toY(d.consumption_kw || 0)]);

  const makeLine = (pts) => pts.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const makeArea = (pts) => `${makeLine(pts)} L${pts[pts.length - 1][0].toFixed(1)},${mt + ch} L${pts[0][0].toFixed(1)},${mt + ch} Z`;

  const gridLines = [0, 0.25, 0.5, 0.75, 1].map((f) => {
    const val = (yMax * f).toFixed(1);
    const y = toY(yMax * f);
    return `
      <line x1="${ml}" y1="${y}" x2="${w - mr}" y2="${y}" stroke="#eaf0f6" stroke-width="1" />
      <text x="${ml - 6}" y="${y + 4}" text-anchor="end" font-size="10" fill="#8798aa">${val} kW</text>
    `;
  }).join("");

  const labelStep = Math.max(1, Math.floor(data.length / 6));
  const xLabels = data.map((d, i) => {
    if (i % labelStep !== 0 && i !== data.length - 1) return "";
    return `<text x="${toX(i)}" y="${h - 8}" text-anchor="middle" font-size="10" fill="#8798aa">${d.label}</text>`;
  }).join("");

  const lastPt = prodPts[prodPts.length - 1];
  const lastCons = consPts[consPts.length - 1];
  const lastLabel = data[data.length - 1].label;

  return `
    <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;">
      ${gridLines}
      <path d="${makeArea(prodPts)}" fill="rgba(22,121,79,0.14)" />
      <path d="${makeArea(consPts)}" fill="rgba(217,130,43,0.14)" />
      <path d="${makeLine(prodPts)}" fill="none" stroke="#16794f" stroke-width="2.4" stroke-linejoin="round" />
      <path d="${makeLine(consPts)}" fill="none" stroke="#d9822b" stroke-width="2.2" stroke-linejoin="round" />
      <line x1="${lastPt[0]}" y1="${mt}" x2="${lastPt[0]}" y2="${mt + ch}" stroke="#cbd5e1" stroke-dasharray="3,3" />
      <circle cx="${lastPt[0]}" cy="${lastPt[1]}" r="4" fill="#16794f" />
      <circle cx="${lastCons[0]}" cy="${lastCons[1]}" r="4" fill="#d9822b" />
      <text x="${lastPt[0] - 4}" y="${mt - 4}" text-anchor="end" font-size="10" font-weight="600" fill="#516478">${lastLabel}</text>
      ${xLabels}
    </svg>
  `;
}

export function renderPieChart(slices) {
  const total = slices.reduce((acc, s) => acc + (s.value || 0), 0) || 1;
  const cx = 75;
  const cy = 75;
  const r = 64;

  let angle = -Math.PI / 2;
  const paths = slices.map((s) => {
    const val = s.value || 0;
    if (val <= 0) return "";
    const frac = val / total;
    if (frac >= 0.999) {
      return `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${s.color}" />`;
    }
    const startAngle = angle;
    const endAngle = angle + frac * 2 * Math.PI;
    angle = endAngle;
    const x1 = cx + r * Math.cos(startAngle);
    const y1 = cy + r * Math.sin(startAngle);
    const x2 = cx + r * Math.cos(endAngle);
    const y2 = cy + r * Math.sin(endAngle);
    const largeArc = frac > 0.5 ? 1 : 0;
    return `<path d="M${cx},${cy} L${x1.toFixed(2)},${y1.toFixed(2)} A${r},${r} 0 ${largeArc},1 ${x2.toFixed(2)},${y2.toFixed(2)} Z" fill="${s.color}" />`;
  }).join("");

  return `
    <svg viewBox="0 0 150 150" width="144" height="144" style="display:block;margin:0 auto;">
      ${paths}
    </svg>
  `;
}

export function renderDonutGauge(percentage, mainText, subText = "", color = "#1db98a", size = 140) {
  const pct = Math.max(0, Math.min(100, percentage || 0));
  const r = 52;
  const c = 2 * Math.PI * r;
  const dash = (pct / 100) * c;

  return `
    <svg viewBox="0 0 140 140" width="${size}" height="${size}" style="display:block;max-width:100%;max-height:100%;margin:0 auto;">
      <circle cx="70" cy="70" r="${r}" fill="none" stroke="#e6edf4" stroke-width="14" />
      <circle cx="70" cy="70" r="${r}" fill="none" stroke="${color}" stroke-width="14"
              stroke-dasharray="${dash.toFixed(1)} ${c.toFixed(1)}"
              stroke-linecap="round" transform="rotate(-90 70 70)" />
      <text x="70" y="${subText ? 68 : 76}" text-anchor="middle" font-size="22" font-weight="800" fill="#0f2438">${mainText}</text>
      ${subText ? `<text x="70" y="88" text-anchor="middle" font-size="11" fill="#516478">${subText}</text>` : ""}
    </svg>
  `;
}

export function renderPriceTrendChart(points, userPrice = null) {
  if (!points || points.length === 0) {
    return `<div class="text-muted" style="padding:3rem 0;text-align:center;">No regional trade prices recorded in this period.</div>`;
  }
  const w = 540;
  const h = 215;
  const ml = 50;
  const mr = 20;
  const mt = 20;
  const mb = 28;
  const cw = w - ml - mr;
  const ch = h - mt - mb;

  const prices = points.map((p) => p.avg_price_eur_kwh);
  if (userPrice !== null) prices.push(userPrice);
  const rawMin = Math.min(...prices);
  const rawMax = Math.max(...prices);
  const yMin = Math.max(0, Math.floor((rawMin - 0.04) * 20) / 20);
  const yMax = Math.max(yMin + 0.1, Math.ceil((rawMax + 0.04) * 20) / 20);

  const toX = (i) => ml + (points.length === 1 ? cw / 2 : (i / (points.length - 1)) * cw);
  const toY = (v) => mt + ch - ((v - yMin) / (yMax - yMin)) * ch;

  const coords = points.map((p, i) => [toX(i), toY(p.avg_price_eur_kwh)]);
  const line = coords.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const area = `${line} L${coords[coords.length - 1][0].toFixed(1)},${mt + ch} L${coords[0][0].toFixed(1)},${mt + ch} Z`;

  const grid = [0, 0.25, 0.5, 0.75, 1].map((f) => {
    const val = yMin + (yMax - yMin) * f;
    const y = toY(val);
    return `
      <line x1="${ml}" y1="${y}" x2="${w - mr}" y2="${y}" stroke="#eaf0f6" />
      <text x="${ml - 6}" y="${y + 4}" text-anchor="end" font-size="10" fill="#8798aa">€${val.toFixed(2)}</text>
    `;
  }).join("");

  let userLine = "";
  if (userPrice !== null) {
    const uy = toY(userPrice);
    userLine = `
      <line x1="${ml}" y1="${uy}" x2="${w - mr}" y2="${uy}" stroke="#16794f" stroke-width="1.8" stroke-dasharray="5,4" />
      <text x="${ml + 6}" y="${uy - 5}" font-size="10" font-weight="700" fill="#16794f">Your price €${userPrice.toFixed(2)}</text>
    `;
  }

  const dots = coords.map(([x, y], i) => `
    <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4" fill="#2f6fed" stroke="#fff" stroke-width="1.5">
      <title>${points[i].label}: €${points[i].avg_price_eur_kwh.toFixed(4)}/kWh</title>
    </circle>
  `).join("");

  const step = Math.max(1, Math.floor(points.length / 7));
  const xLabels = points.map((p, i) =>
    (i % step === 0 || i === points.length - 1)
      ? `<text x="${toX(i)}" y="${h - 8}" text-anchor="middle" font-size="10" fill="#8798aa">${p.label}</text>`
      : ""
  ).join("");

  return `
    <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;">
      ${grid}
      <path d="${area}" fill="rgba(47,111,237,0.12)" />
      <path d="${line}" fill="none" stroke="#2f6fed" stroke-width="2.4" />
      ${userLine}
      ${dots}
      ${xLabels}
    </svg>
  `;
}

export function renderFinlandMap(regions, zoom = 1) {
  const byId = {};
  (regions || []).forEach((r) => { byId[r.region_id] = r; });

  const callout = (regId, title, x, y, align = "start") => {
    const r = byId[regId] || { online: false, latest_consumption_kw: 0, latest_production_kw: 0, surplus_deficit_kw: 0 };
    const cons = Number(r.latest_consumption_kw || 0).toFixed(1);
    const prod = Number(r.latest_production_kw || 0).toFixed(1);
    const diff = Number(r.surplus_deficit_kw || 0);
    const isSurplus = diff >= 0;
    const badgeBg = !r.online ? "#fdeaea" : (isSurplus ? "#e3f5ec" : "#fef3e2");
    const badgeText = !r.online ? "#d64545" : (isSurplus ? "#16794f" : "#a75c10");
    const badgeLabel = !r.online
      ? "Offline"
      : `${isSurplus ? "Surplus +" : "Deficit "}${diff.toFixed(1)} kW`;

    return `
      <g transform="translate(${x}, ${y})">
        <text x="0" y="0" text-anchor="${align}" font-size="13" font-weight="700" fill="#0f2438">${title}</text>
        <text x="0" y="16" text-anchor="${align}" font-size="11" fill="#516478">Power consumption: <tspan font-weight="700" fill="#b56513">${cons} kW</tspan></text>
          <text x="0" y="30" text-anchor="${align}" font-size="11" fill="#516478">Power production: <tspan font-weight="700" fill="#16794f">${prod} kW</tspan></text>
        <rect x="${align === "end" ? -112 : 0}" y="38" width="112" height="20" rx="10" fill="${badgeBg}" />
        <text x="${align === "end" ? -56 : 56}" y="52" text-anchor="middle" font-size="10.5" font-weight="700" fill="${badgeText}">${badgeLabel}</text>
      </g>
    `;
  };

  return `
    <div class="map-container">
      <svg viewBox="0 0 680 420" style="width:100%;height:auto;max-height:420px;">
        <g transform="translate(340,210) scale(${zoom}) translate(-340,-210)">
          <!-- Stylized Finland Silhouette -->
          <path d="M312,24 L334,22 L346,44 L364,40 L372,72 L386,105 L382,135 L398,175 L414,225 L432,272 L408,325 L388,365 L350,388 L302,395 L278,378 L272,340 L282,295 L268,262 L288,225 L302,190 L285,155 L268,125 L262,92 L284,65 L292,38 Z"
                fill="#dcf0e5" stroke="#8dc8a8" stroke-width="2" />
          <!-- Regional Dividers -->
          <path d="M286,232 L348,246 L414,226" fill="none" stroke="#16794f" stroke-width="2" stroke-dasharray="5,5" />
          <path d="M348,246 L350,388" fill="none" stroke="#16794f" stroke-width="2" stroke-dasharray="5,5" />

          <text x="334" y="102" text-anchor="middle" font-size="11" font-weight="700" letter-spacing="2" fill="#16794f">FINLAND</text>

          <!-- Connector Lines & Pins -->
          <line x1="342" y1="154" x2="462" y2="154" stroke="#94a3b8" stroke-width="1.2" />
          <line x1="316" y1="330" x2="215" y2="330" stroke="#94a3b8" stroke-width="1.2" />
          <line x1="382" y1="322" x2="462" y2="322" stroke="#94a3b8" stroke-width="1.2" />

          ${[
            [342, 154, byId["NORTH_FINLAND"]?.online !== false],
            [316, 330, byId["SOUTH_WEST_FINLAND"]?.online !== false],
            [382, 322, byId["SOUTH_EAST_FINLAND"]?.online !== false],
          ].map(([cx, cy, ok]) => `
            <circle cx="${cx}" cy="${cy}" r="14" fill="#fff" stroke="${ok ? "#16794f" : "#d64545"}" stroke-width="2.2" />
            <path d="M${cx + 2},${cy - 7} L${cx - 5},${cy + 1} L${cx},${cy + 1} L${cx - 2},${cy + 7} L${cx + 5},${cy - 1} L${cx},${cy - 1} Z" fill="${ok ? "#16794f" : "#d64545"}" />
          `).join("")}

          ${callout("NORTH_FINLAND", "North Finland", 472, 146, "start")}
          ${callout("SOUTH_WEST_FINLAND", "South-West Finland", 205, 316, "end")}
          ${callout("SOUTH_EAST_FINLAND", "South-East Finland", 472, 310, "start")}
        </g>
      </svg>
      <div class="map-zoom-controls">
        <button class="map-zoom-btn" data-map-zoom="in" title="Zoom in">+</button>
        <button class="map-zoom-btn" data-map-zoom="out" title="Zoom out">−</button>
        <button class="map-zoom-btn" data-map-zoom="reset" title="Reset">⌖</button>
      </div>
    </div>
  `;
}
