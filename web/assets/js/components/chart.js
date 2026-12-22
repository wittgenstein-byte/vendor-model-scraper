import {
  esc,
  formatComponent,
  formatConditionText,
  formatDeltaPct,
  formatShortThaiDate,
  formatShutdownDate,
  formatThaiDate,
  formatTier,
  formatUnit,
  formatUsd,
  label,
  renderEvidenceAction,
  renderModelIdentity,
  toThaiYmd,
} from "../format.js";


const STACK_ORDER = Object.freeze([
  "added",
  "scheduled",
  "increase",
  "decrease",
  "restored",
  "removed",
]);

const MAX_STACKED_DAYS = 30;

function roundCoord(n) {
  return Math.round(n * 10) / 10;
}

function parseEffectiveTs(event) {
  const detected = Date.parse(event?.detected_at);
  if (
    event?.event === "scheduled" &&
    typeof event.vendor_effective_date === "string" &&
    /^\d{4}-\d{2}-\d{2}$/.test(event.vendor_effective_date)
  ) {
    const eff = Date.parse(event.vendor_effective_date + "T00:00:00Z");
    if (Number.isFinite(eff) && (!Number.isFinite(detected) || eff >= detected)) {
      return { plotTs: eff, detectedTs: Number.isFinite(detected) ? detected : eff };
    }
  }
  return { plotTs: detected, detectedTs: detected };
}

function resolveDeltaPct(event) {
  if (event?.change_pct != null && event.change_pct !== "") {
    const parsed = Number(event.change_pct);
    if (Number.isFinite(parsed)) return parsed;
  }
  const oldVal = event?.old_amount_usd == null ? NaN : Number(event.old_amount_usd);
  const newVal = event?.new_amount_usd == null ? NaN : Number(event.new_amount_usd);
  if (Number.isFinite(oldVal) && Number.isFinite(newVal) && oldVal > 0) {
    return ((newVal - oldVal) / oldVal) * 100;
  }
  return NaN;
}

function renderLegend(kinds, extraItems = []) {
  const items = kinds.map(
    (kind) =>
      `<span class="chart-legend-item">` +
      `<span class="chart-swatch ${esc(kind)}" aria-hidden="true"></span>` +
      `${esc(label(kind))}</span>`,
  );
  for (const extra of extraItems) {
    items.push(
      `<span class="chart-legend-item">` +
        `<span class="chart-swatch ${esc(extra.cls)}" aria-hidden="true"></span>` +
        `${esc(extra.text)}</span>`,
    );
  }
  return items.length ? `<div class="chart-legend" aria-label="คำอธิบายสัญลักษณ์">${items.join("")}</div>` : "";
}

function renderMarkerShape(kind, x, y) {
  const cx = roundCoord(x);
  const cy = roundCoord(y);
  switch (kind) {
    case "increase":
      return `<polygon class="plot-point plot-point-increase" points="${cx},${roundCoord(cy - 6.5)} ${roundCoord(cx - 5.5)},${roundCoord(cy + 4.5)} ${roundCoord(cx + 5.5)},${roundCoord(cy + 4.5)}"/>`;
    case "decrease":
      return `<polygon class="plot-point plot-point-decrease" points="${cx},${roundCoord(cy + 6.5)} ${roundCoord(cx - 5.5)},${roundCoord(cy - 4.5)} ${roundCoord(cx + 5.5)},${roundCoord(cy - 4.5)}"/>`;
    case "scheduled":
      return `<polygon class="plot-point plot-point-scheduled" points="${cx},${roundCoord(cy - 6)} ${roundCoord(cx + 6)},${cy} ${cx},${roundCoord(cy + 6)} ${roundCoord(cx - 6)},${cy}"/>`;
    case "removed":
      return (
        `<circle class="plot-point plot-point-removed" cx="${cx}" cy="${cy}" r="5"/>` +
        `<path class="plot-point-removed" d="M${roundCoord(cx - 2.5)} ${roundCoord(cy - 2.5)}L${roundCoord(cx + 2.5)} ${roundCoord(cy + 2.5)}M${roundCoord(cx + 2.5)} ${roundCoord(cy - 2.5)}L${roundCoord(cx - 2.5)} ${roundCoord(cy + 2.5)}"/>`
      );
    case "restored":
      return `<circle class="plot-point plot-point-restored" cx="${cx}" cy="${cy}" r="5"/>`;
    case "added":
    default:
      return `<circle class="plot-point plot-point-added" cx="${cx}" cy="${cy}" r="4.5"/>`;
  }
}

function buildEventTooltip(event, { vendorName = "", includeModel = false } = {}) {
  const lines = [];
  if (includeModel) {
    const head = [vendorName || event.vendor, event.model_id].filter(Boolean).join(" · ");
    if (head) lines.push(head);
  }
  const pct = resolveDeltaPct(event);
  const pctTag = Number.isFinite(pct) && pct !== 0 ? ` (${formatDeltaPct(pct)})` : "";
  const compInfo = [
    formatComponent(event.component),
    event.service_tier ? formatTier(event.service_tier) : "",
  ]
    .filter(Boolean)
    .join(" · ");
  lines.push(`${label(event.event)}${pctTag}${includeModel && compInfo ? ` · ${compInfo}` : ""}`);

  const unit = formatUnit(event.unit);
  const unitSuffix = unit ? ` ${unit}` : "";
  if (event.old_amount_usd != null && event.new_amount_usd != null) {
    lines.push(`${formatUsd(event.old_amount_usd)} → ${formatUsd(event.new_amount_usd)}${unitSuffix}`);
  } else if (event.new_amount_usd != null) {
    lines.push(`${formatUsd(event.new_amount_usd)}${unitSuffix}`);
  } else if (event.old_amount_usd != null) {
    lines.push(`ราคาเดิม ${formatUsd(event.old_amount_usd)}${unitSuffix}`);
  }

  if (Number.isFinite(pct) && Math.abs(pct) > 50) {
    lines.push("เกณฑ์ V-11: ราคาเปลี่ยนเกิน ±50%");
  }

  const cond = formatConditionText(event.condition, { compact: true });
  if (includeModel && cond) lines.push(`เงื่อนไข: ${cond}`);
  if (event.detected_at) lines.push(`ตรวจพบ: ${formatThaiDate(event.detected_at)}`);
  if (event.vendor_effective_date) {
    lines.push(`วันที่มีผล: ${formatShutdownDate(event.vendor_effective_date)}`);
  }
  const locator = event.new_evidence?.locator || event.old_evidence?.locator;
  if (locator) lines.push(`แหล่ง: ${locator}`);
  return lines.join("\n");
}

export function renderPriceComparisonChart(series, days, { unit, roundLabels = null, spread = false }) {
  const axisLabel = `${spread ? "ส่วนต่างราคา" : "ราคา"} (USD ${formatUnit(unit)})`;
  const left = 82;
  const right = 758;
  const top = 14;
  const bottom = 154;
  const times = days.map((day, index) => roundLabels ? index : Date.parse(day + "T00:00:00Z"));
  const span = times.at(-1) - times[0];
  const amounts = series.flatMap((item) => Object.values(item.days).map((price) => Number(price.amount_usd)));
  const max = amounts.reduce((peak, amount) => Math.max(peak, amount), 0);
  const xOf = (time) => span ? roundCoord(left + (time - times[0]) / span * (right - left)) : (left + right) / 2;
  const yOf = (amount) => max ? roundCoord(bottom - amount / max * (bottom - top)) : bottom;
  const styles = [
    ["var(--chart-line)", ""],
    ["var(--chart-scheduled)", "6 4"],
    ["var(--tone-warning-ink)", "2 4"],
    ["var(--tone-danger-ink)", "8 3 2 3"],
  ];

  const ticks = (max ? [0, 1 / 3, 2 / 3, 1] : [0]).map((fraction) => {
    const y = yOf(max * fraction);
    const amount = Number((max * fraction).toPrecision(3));
    const tickLabel = amount > 0 && amount < 0.000001 ? `$${amount.toExponential(2)}` : formatUsd(amount);
    return `<line class="plot-grid" x1="${left}" y1="${y}" x2="${right}" y2="${y}"/><text class="plot-text" x="${left - 8}" y="${y + 4}" text-anchor="end">${esc(tickLabel)}</text>`;
  }).join("");
  const dateLabels = times.length === 1 ? times : times.length < 5 ? [times[0], times.at(-1)] :
    [times[0], times[0] + span / 2, times.at(-1)];
  const dates = dateLabels.map((time, index) =>
    `<text class="plot-text" x="${xOf(roundLabels ? Math.round(time) : time)}" y="178" text-anchor="${index === 0 ? "start" : index === dateLabels.length - 1 ? "end" : "middle"}">${esc(roundLabels ? roundLabels.get(days[Math.round(time)]) : formatShutdownDate(new Date(time).toISOString().slice(0, 10)))}</text>`,
  ).join("");

  const layers = series.map((item, index) => {
    const [color, dash] = styles[index % styles.length];
    let connected = false;
    let path = "";
    const marks = [];
    days.forEach((day, dayIndex) => {
      const price = item.days[day];
      if (!price) {
        connected = false;
        return;
      }
      const x = xOf(times[dayIndex]);
      const y = yOf(Number(price.amount_usd));
      path += connected ? ` H${x} V${y}` : ` M${x} ${y}`;
      connected = true;
      const tip = esc(`${item.seriesLabel} · ${roundLabels?.get(day) ?? formatShutdownDate(day)} · ${formatUsd(price.amount_usd)}`);
      marks.push(`<g class="plot-hit" tabindex="0" aria-label="${tip}" data-tip="${tip}"><circle cx="${x}" cy="${y}" r="4" fill="${color}"/></g>`);
    });
    return `<path class="plot-comparison-line" d="${path.trim()}" fill="none" stroke="${color}" stroke-width="2.5" stroke-dasharray="${dash}"/>${marks.join("")}`;
  }).join("");
  const legend = series.map((item, index) => {
    const [color, dash] = styles[index % styles.length];
    return `<span class="chart-legend-item"><svg width="24" height="8" aria-hidden="true"><path d="M0 4H24" stroke="${color}" stroke-width="2" stroke-dasharray="${dash}"/></svg> ${esc(item.seriesLabel)}</span>`;
  }).join("");
  return `<svg class="plot" viewBox="0 -24 800 212" role="group" aria-label="${esc(axisLabel)} ตาม${roundLabels ? "รอบตรวจ" : "วันตรวจ"}">
    <text class="plot-text" x="${left}" y="-6">${esc(axisLabel)}</text>${ticks}${layers}${dates}</svg>
    <div class="chart-legend">${legend}</div>`;
}


function renderPriceChangeGroups(deltaItems, allEvents, vendors, ctx = null) {
  const groups = new Map();
  for (const { event, pct, plotTs } of deltaItems) {
    const day = event.event === "scheduled" && /^\d{4}-\d{2}-\d{2}$/.test(event.vendor_effective_date)
      ? event.vendor_effective_date : toThaiYmd(plotTs);
    const key = JSON.stringify([day, event.event, pct]);
    if (!groups.has(key)) groups.set(key, { day, kind: event.event, pct, events: [] });
    groups.get(key).events.push(event);
  }
  const ordered = [...groups.values()].sort((a, b) => a.day.localeCompare(b.day) || b.pct - a.pct);
  const days = [...new Set(ordered.map(group => group.day))];
  const first = Date.parse(days[0]);
  const last = Date.parse(days.at(-1));
  const left = 72, right = 720, top = 32, bottom = 146;
  const x = day => first === last ? (left + right) / 2 :
    roundCoord(left + (Date.parse(day) - first) / (last - first) * (right - left));
  const low = ordered.reduce((min, g) => Math.min(min, g.pct), 0);
  const high = ordered.reduce((max, g) => Math.max(max, g.pct), 0);
  const y = pct => roundCoord(bottom - (pct - low) / (high - low) * (bottom - top));
  const percent = n => (n > 0 ? "+" : "") + n.toLocaleString("th-TH", { maximumSignificantDigits: 6 }) + "%";
  const ticks = [...new Set([low, 0, high])].map(n =>
    `<line class="${n === 0 ? "plot-axis" : "plot-grid"}" x1="${left}" y1="${y(n)}" x2="${right}" y2="${y(n)}"/>
     <text class="plot-text" x="${left - 10}" y="${y(n) + 4}" text-anchor="end">${esc(percent(n))}</text>`).join("");
  const guides = [-50, 50].filter(n => n > low && n < high).map(n =>
    `<line class="plot-threshold" x1="${left}" x2="${right}" y1="${y(n)}" y2="${y(n)}" stroke-dasharray="3 5"/>
     <text class="plot-text" x="${left - 10}" y="${y(n) + 4}" text-anchor="end">${esc(percent(n))}</text>`).join("");
  const dateTicks = [];
  let lastTick = -Infinity;
  for (const day of days) {
    const pos = x(day);
    if (day !== days.at(-1) && (pos - lastTick < 130 || right - pos < 130)) continue;
    dateTicks.push(`<text class="plot-text" x="${pos}" y="173" text-anchor="middle">${esc(formatShortThaiDate(day))}</text>`);
    lastTick = pos;
  }
  const marks = ordered.map(g => {
    const tip = `${formatShutdownDate(g.day)} · ${label(g.kind)} · ${percent(g.pct)} · ${g.events.length} รายการ`;
    const isolated = ordered.length <= 6 && ordered.every(other => other === g ||
      Math.abs(x(other.day) - x(g.day)) > 100 || Math.abs(y(other.pct) - y(g.pct)) > 26);
    const countLabel = isolated ? `<text class="plot-text" x="${x(g.day)}" y="${y(g.pct) - 12}"
      text-anchor="middle">${g.events.length} รายการ</text>` : "";
    return `<g class="plot-hit" tabindex="0" role="button" data-action="open-price-day" data-day="${esc(g.day)}"
      aria-label="เปิดรายการของวันนั้น · ${esc(tip)}" data-tip="${esc(tip)}">
      <circle cx="${x(g.day)}" cy="${y(g.pct)}" r="12" fill="transparent"/>
      ${renderMarkerShape(g.kind, x(g.day), y(g.pct))}${countLabel}</g>`;
  }).join("");
  const byDay = new Map();
  for (const group of ordered) {
    if (!byDay.has(group.day)) byDay.set(group.day, []);
    byDay.get(group.day).push(group);
  }
  const details = [...byDay].map(([day, dayGroups]) => {
    const models = new Map();
    let count = 0;
    for (const group of dayGroups) {
      for (const e of group.events) {
        const key = JSON.stringify([e.vendor, e.model_id]);
        if (!models.has(key)) models.set(key, {
          vendorSlug: e.vendor,
          vendor: vendors?.[e.vendor]?.name || e.vendor || "—",
          model: e.model_id || "—",
          sampleProof: e.new_evidence || e.old_evidence || null,
          rows: [],
        });
        const context = [formatComponent(e.component), formatTier(e.service_tier),
          e.region, formatConditionText(e.condition)].filter(Boolean).join(" · ");
        models.get(key).rows.push(`<td>${esc(formatUnit(e.unit) || "—")}</td>
          <td class="num">${esc(formatUsd(e.old_amount_usd))}</td><td class="num">${esc(formatUsd(e.new_amount_usd))}</td>
          <td class="num">${esc(percent(group.pct))}</td><td class="wrap">${esc(context || "—")}</td>
          <td>${esc(label(group.kind))}</td>`);
        count++;
      }
    }
    const bodies = [...models.values()].sort((a, b) =>
      a.vendor.localeCompare(b.vendor) || a.model.localeCompare(b.model)
    ).map(({ vendorSlug, vendor, model, sampleProof, rows }) => {
      const meta = vendorSlug && ctx?.modelsByKey ? ctx.modelsByKey.get(`${vendorSlug}/${model}`) : null;
      const domains = vendorSlug && ctx?.domainsOf ? ctx.domainsOf(vendorSlug) : [];
      let modelHtml;
      if (meta) {
        modelHtml = renderModelIdentity(meta, "model_id", domains, { includeDetail: true });
      } else if (sampleProof && domains.length) {
        const evHtml = renderEvidenceAction(sampleProof, domains, { labelText: "หลักฐาน", subject: model });
        modelHtml = `<span class="identity-cell"><span class="model-plain">${esc(model)}</span>${evHtml ? `<span class="identity-actions">${evHtml}</span>` : ""}</span>`;
      } else {
        modelHtml = esc(model);
      }
      const names = `<td rowspan="${rows.length}">${esc(vendor)}</td>
        <th scope="rowgroup" rowspan="${rows.length}">${modelHtml}</th>`;
      return `<tbody>${rows.map((cells, i) => `<tr>${i === 0 ? names : ""}${cells}</tr>`).join("")}</tbody>`;
    }).join("");
    const date = esc(formatShutdownDate(day));
    const group = dayGroups[0];
    const note = dayGroups.length === 1 ? ` · ${esc(label(group.kind))} <strong>${esc(percent(group.pct))}</strong>` : "";
    return `<details class="price-change-group" data-day="${esc(day)}"><summary>${date}${note} · ${count.toLocaleString()} รายการ</summary>
      <div class="grid"><table aria-label="การเปลี่ยนราคา ${date}"><thead><tr>
        <th scope="col">ค่าย</th><th scope="col">Model ID</th><th scope="col">หน่วย</th>
        <th scope="col" class="num">ราคาเดิม</th><th scope="col" class="num">ราคาใหม่</th>
        <th scope="col" class="num">เปลี่ยนแปลง (%)</th><th scope="col">เงื่อนไขราคา</th><th scope="col">เหตุการณ์</th>
      </tr></thead>${bodies}</table></div></details>`;
  }).join("");
  const scheduled = deltaItems.filter(item => item.event.event === "scheduled").length;
  const observed = deltaItems.length - scheduled;
  const unknown = allEvents.filter(e => e.event === "scheduled" && !Number.isFinite(resolveDeltaPct(e))).length;
  const summary = [`ตรวจพบการขึ้นหรือลงแล้ว ${observed} รายการ`, `ประกาศล่วงหน้าที่ระบุการเปลี่ยนแปลงได้ ${scheduled} รายการ`];
  if (unknown) summary.push(`ประกาศที่ยังคำนวณเปอร์เซ็นต์ไม่ได้ ${unknown} รายการ`);
  return `<section class="panel pad chart-panel"><h2>แนวโน้มการเปลี่ยนแปลงราคา (%)</h2>
    <p>${summary.join(" · ")}</p>
    <svg class="plot plot-timeline" viewBox="0 0 800 185" role="group" aria-label="เปอร์เซ็นต์การเปลี่ยนราคาตามวันที่">
      ${ticks}${guides}${marks}${dateTicks.join("")}</svg>
    ${renderLegend([...new Set(ordered.map(g => g.kind))])}
    <p>กดจุดเพื่อดูรายการของวันนั้น · ประกาศล่วงหน้าใช้วันที่มีผลเมื่อระบุไว้ ส่วนราคาที่เปลี่ยนแล้วใช้วันที่ตรวจพบ</p>
    ${details}</section>`;
}

function topCounts(map, limit = 3) {
  return [...map.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, limit)
    .map(([name, n]) => `${name} (${n.toLocaleString()})`)
    .join(", ");
}

function renderDailyActivityChart(events, vendors) {
  const byDay = new Map();
  const presentKinds = new Set();

  for (const e of events) {
    if (!e || typeof e !== "object") continue;
    const day = toThaiYmd(e.detected_at) || "ไม่ระบุวันที่";
    const kind = STACK_ORDER.includes(e.event) ? e.event : "added";
    presentKinds.add(kind);
    if (!byDay.has(day)) {
      byDay.set(day, {
        day,
        total: 0,
        byKind: Object.fromEntries(STACK_ORDER.map((k) => [k, 0])),
        byVendor: new Map(),
        byComponent: new Map(),
      });
    }
    const bucket = byDay.get(day);
    bucket.total += 1;
    bucket.byKind[kind] = (bucket.byKind[kind] || 0) + 1;
    const vName = vendors?.[e.vendor]?.name || e.vendor || "";
    if (vName) bucket.byVendor.set(vName, (bucket.byVendor.get(vName) || 0) + 1);
    const cName = formatComponent(e.component);
    if (cName) bucket.byComponent.set(cName, (bucket.byComponent.get(cName) || 0) + 1);
  }

  let days = [...byDay.values()].sort((a, b) => a.day.localeCompare(b.day));
  const truncated = days.length > MAX_STACKED_DAYS;
  if (truncated) days = days.slice(-MAX_STACKED_DAYS);
  if (!days.length) return "";

  const maxTotal = Math.max(...days.map((d) => d.total), 1);
  const yMax = Math.ceil((maxTotal * 1.15) / Math.max(1, Math.pow(10, Math.floor(Math.log10(maxTotal))))) *
    Math.max(1, Math.pow(10, Math.floor(Math.log10(maxTotal))));

  const left = 64;
  const right = 790;
  const top = 26;
  const bottom = 172;
  const plotW = right - left;
  const plotH = bottom - top;

  const gridParts = [];
  for (const frac of [0, 0.5, 1]) {
    const val = Math.round(yMax * frac);
    const y = roundCoord(bottom - frac * plotH);
    if (frac > 0) {
      gridParts.push(`<line class="plot-grid" x1="${left}" y1="${y}" x2="${right}" y2="${y}"/>`);
    }
    gridParts.push(
      `<text class="plot-text" x="${left - 10}" y="${roundCoord(y + 4)}" text-anchor="end">${esc(val.toLocaleString())}</text>`,
    );
  }

  const slotW = plotW / days.length;
  const barW = roundCoord(Math.max(12, Math.min(54, slotW * 0.58)));
  const bars = [];
  const xLabels = [];
  const labelStride = Math.max(1, Math.ceil(days.length / 8));

  for (let i = 0; i < days.length; i += 1) {
    const bucket = days[i];
    const centerX = days.length === 1 ? left + plotW / 2 : left + (i + 0.5) * slotW;
    const x0 = roundCoord(centerX - barW / 2);
    let cursorY = bottom;
    const segments = [];

    for (const kind of STACK_ORDER) {
      const count = bucket.byKind[kind] || 0;
      if (!count) continue;
      const segH = Math.max(2, (count / yMax) * plotH);
      cursorY -= segH;
      segments.push(
        `<rect class="plot-bar plot-point-${esc(kind)}" x="${x0}" y="${roundCoord(cursorY)}" width="${barW}" height="${roundCoord(segH)}" rx="1"/>`,
      );
    }

    const barTop = roundCoord(cursorY);
    const tipLines = [
      `${formatShortThaiDate(bucket.day)} · รวม ${bucket.total.toLocaleString()} รายการ`,
    ];
    for (const kind of STACK_ORDER) {
      if (bucket.byKind[kind]) {
        tipLines.push(`${label(kind)}: ${bucket.byKind[kind].toLocaleString()}`);
      }
    }
    const vendorSummary = topCounts(bucket.byVendor, 3);
    if (vendorSummary) tipLines.push(`ผู้ให้บริการ: ${vendorSummary}`);
    const compSummary = topCounts(bucket.byComponent, 3);
    if (compSummary) tipLines.push(`ส่วนประกอบ: ${compSummary}`);

    const aria = `${formatShortThaiDate(bucket.day)} ${bucket.total} เหตุการณ์`;
    bars.push(
      `<g class="plot-hit" tabindex="0" role="img" aria-label="${esc(aria)}" data-tip="${esc(tipLines.join("\n"))}">` +
        `<rect x="${roundCoord(x0 - 4)}" y="${top}" width="${roundCoord(barW + 8)}" height="${plotH}" fill="transparent" stroke="none"/>` +
        segments.join("") +
        `<text class="plot-delta-label" x="${roundCoord(centerX)}" y="${roundCoord(Math.max(top - 4, barTop - 6))}" text-anchor="middle">${esc(bucket.total.toLocaleString())}</text>` +
        `</g>`,
    );

    if (i % labelStride === 0 || i === days.length - 1) {
      xLabels.push(
        `<text class="plot-text" x="${roundCoord(centerX)}" y="196" text-anchor="middle">${esc(formatShortThaiDate(bucket.day))}</text>`,
      );
    }
  }

  const orderedLegend = STACK_ORDER.filter((k) => presentKinds.has(k));
  const metaParts = [
    `รวม <strong>${events.length.toLocaleString()}</strong> รายการ`,
    `${byDay.size.toLocaleString()} วัน`,
    "ยังไม่พบการเปลี่ยนราคาเป็นร้อยละในช่วงนี้",
  ];
  if (truncated) metaParts.push(`แสดง ${MAX_STACKED_DAYS} วันล่าสุด`);

  return (
    `<section class="panel pad chart-panel">` +
    `<div class="chart-head split">` +
    `<h2>กิจกรรมเหตุการณ์ราคารายวัน</h2>` +
    `<div class="chart-meta">${metaParts.join(" · ")}</div>` +
    `</div>` +
    `<svg class="plot plot-timeline" viewBox="0 0 820 212" role="img" aria-label="กราฟสรุปจำนวนเหตุการณ์ราคารายวัน">` +
    gridParts.join("") +
    `<path class="plot-axis" d="M${left} ${top}V${bottom}H${right}"/>` +
    bars.join("") +
    xLabels.join("") +
    `</svg>` +
    renderLegend(orderedLegend) +
    `</section>`
  );
}

export function renderEventsTimelineChart(events, { vendors = {}, ctx = null } = {}) {
  if (!Array.isArray(events) || !events.length) return "";

  const deltaItems = [];
  for (const e of events) {
    if (!e || typeof e !== "object") continue;
    if (e.event !== "increase" && e.event !== "decrease" && e.event !== "scheduled") continue;
    const pct = resolveDeltaPct(e);
    if (!Number.isFinite(pct) || pct === 0) continue;
    const { plotTs } = parseEffectiveTs(e);
    if (!Number.isFinite(plotTs)) continue;
    deltaItems.push({ event: e, pct, plotTs });
  }

  if (deltaItems.length > 0) {
    return renderPriceChangeGroups(deltaItems, events, vendors, ctx);
  }
  return renderDailyActivityChart(events, vendors);
}
