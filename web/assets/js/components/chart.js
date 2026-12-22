import {
  esc,
  formatComponent,
  formatConditionText,
  formatDeltaPct,
  formatSeriesLabel,
  formatShortThaiDate,
  formatShutdownDate,
  formatThaiDate,
  formatTier,
  formatUnit,
  formatUsd,
  label,
  money,
  toThaiYmd,
} from "../format.js";
import { renderSelect } from "./filters.js";

const EVENT_TYPES = Object.freeze([
  "added",
  "increase",
  "decrease",
  "scheduled",
  "restored",
  "removed",
]);

const STACK_ORDER = Object.freeze([
  "added",
  "scheduled",
  "increase",
  "decrease",
  "restored",
  "removed",
]);

const MAX_LOLLIPOP_ITEMS = 60;
const MAX_STACKED_DAYS = 30;

function roundCoord(n) {
  return Math.round(n * 10) / 10;
}

function niceTickUsd(value) {
  if (!Number.isFinite(value) || value <= 0) return "$0";
  const rounded = Number(value.toPrecision(3));
  return "$" + money(rounded);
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

function computeSeriesSummary(values) {
  const active = values.filter((v) => v.event !== "scheduled");
  const scheduled = values.filter((v) => v.event === "scheduled");
  const latestActive = active.at(-1) || null;
  const firstActive = active.find((v) => Number.isFinite(Number(v.new_amount_usd))) || null;
  const latestScheduled = scheduled.at(-1) || null;

  const chips = [];
  if (latestActive) {
    if (latestActive.event === "removed" || latestActive.new_amount_usd == null) {
      chips.push(`สถานะ <strong>${esc(label("removed"))}</strong>`);
    } else {
      chips.push(`ปัจจุบัน <strong>${esc(formatUsd(latestActive.new_amount_usd))}</strong>`);
    }
  } else if (latestScheduled && latestScheduled.old_amount_usd != null) {
    chips.push(`ปัจจุบัน <strong>${esc(formatUsd(latestScheduled.old_amount_usd))}</strong>`);
  }

  if (
    firstActive &&
    latestActive &&
    firstActive !== latestActive &&
    latestActive.new_amount_usd != null
  ) {
    const startAmt = Number(firstActive.new_amount_usd);
    const endAmt = Number(latestActive.new_amount_usd);
    if (Number.isFinite(startAmt) && Number.isFinite(endAmt) && startAmt > 0 && startAmt !== endAmt) {
      const net = ((endAmt - startAmt) / startAmt) * 100;
      const cls = net > 0 ? "up" : "down";
      chips.push(`สุทธิ <span class="${cls}">${esc(formatDeltaPct(net))}</span>`);
    } else {
      chips.push("แนวโน้ม <strong>คงที่</strong>");
    }
  }

  if (latestScheduled && latestScheduled.new_amount_usd != null) {
    const pct = resolveDeltaPct(latestScheduled);
    const pctPart = Number.isFinite(pct) && pct !== 0 ? ` (${formatDeltaPct(pct)})` : "";
    const effPart = latestScheduled.vendor_effective_date
      ? ` · มีผล ${formatShutdownDate(latestScheduled.vendor_effective_date)}`
      : "";
    chips.push(
      `ประกาศล่วงหน้า <strong>${esc(formatUsd(latestScheduled.new_amount_usd))}${esc(pctPart)}</strong>${esc(effPart)}`,
    );
  }

  chips.push(`${values.length.toLocaleString()} เหตุการณ์`);
  return chips.join(" · ");
}

export function renderPriceChart(events, { filters = {}, vendors = {} } = {}) {
  if (!Array.isArray(events) || !events.length) return "";
  const groups = new Map();
  const chronological = [...events].reverse();

  for (let idx = 0; idx < chronological.length; idx += 1) {
    const e = chronological[idx];
    if (!e || typeof e !== "object") continue;
    const { plotTs, detectedTs } = parseEffectiveTs(e);
    if (!Number.isFinite(plotTs)) continue;
    const key = formatSeriesLabel(e) || "รายการราคาหลัก";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push({ ...e, _plotTs: plotTs, _detectedTs: detectedTs, _order: idx });
  }
  if (!groups.size) return "";

  const keys = [...groups.keys()].sort();
  const selectedKey = filters.series && groups.has(filters.series) ? filters.series : keys[0];
  const values = [...groups.get(selectedKey)].sort((a, b) => {
    if (a._plotTs !== b._plotTs) return a._plotTs - b._plotTs;
    const aSched = a.event === "scheduled" ? 1 : 0;
    const bSched = b.event === "scheduled" ? 1 : 0;
    if (aSched !== bSched) return aSched - bSched;
    if (a._detectedTs !== b._detectedTs) return a._detectedTs - b._detectedTs;
    return a._order - b._order;
  });

  const amounts = [];
  for (const v of values) {
    const nextNum = v.new_amount_usd == null ? NaN : Number(v.new_amount_usd);
    const prevNum = v.old_amount_usd == null ? NaN : Number(v.old_amount_usd);
    if (Number.isFinite(nextNum)) amounts.push(nextNum);
    if (Number.isFinite(prevNum)) amounts.push(prevNum);
  }

  const maxAmount = Math.max(...amounts, 0.000001);
  const yMax = maxAmount * 1.12;
  const left = 86;
  const right = 788;
  const top = 26;
  const bottom = 172;
  const plotW = right - left;
  const plotH = bottom - top;
  const yOf = (val) => bottom - (Math.max(0, val) / yMax) * plotH;

  const start = values[0]._plotTs;
  const end = values.at(-1)._plotTs;
  const sameTime = end <= start;

  const coords = values.map((v, idx) => {
    let x;
    if (values.length === 1) {
      x = left + plotW * 0.35;
    } else if (sameTime) {
      x = left + 28 + (idx / (values.length - 1)) * (plotW - 56);
    } else {
      x = left + ((v._plotTs - start) / (end - start)) * plotW;
    }
    return { v, x };
  });

  // Prevent exact horizontal collisions when multiple events share the same timestamp.
  for (let i = 1; i < coords.length; i += 1) {
    if (coords[i].x - coords[i - 1].x < 6) {
      coords[i].x = Math.min(right, coords[i - 1].x + 8);
    }
  }

  // Horizontal gridlines + Y-axis ticks (4 levels: 0%, 33%, 67%, 100%).
  const gridParts = [];
  for (const frac of [0, 1 / 3, 2 / 3, 1]) {
    const val = yMax * frac;
    const y = roundCoord(bottom - frac * plotH);
    if (frac > 0) {
      gridParts.push(`<line class="plot-grid" x1="${left}" y1="${y}" x2="${right}" y2="${y}"/>`);
    }
    gridParts.push(
      `<text class="plot-text" x="${left - 10}" y="${roundCoord(y + 4)}" text-anchor="end">${esc(niceTickUsd(val))}</text>`,
    );
  }

  let obsLine = "";
  let schedLine = "";
  let lastObs = null;
  const markers = [];
  const presentKinds = new Set();

  for (const { v, x } of coords) {
    const kind = EVENT_TYPES.includes(v.event) ? v.event : "added";
    presentKinds.add(kind);
    const rx = roundCoord(x);
    const num = v.new_amount_usd == null ? NaN : Number(v.new_amount_usd);
    const oldNum = v.old_amount_usd == null ? NaN : Number(v.old_amount_usd);
    let markerY = bottom;

    if (kind === "scheduled") {
      if (Number.isFinite(num)) {
        markerY = yOf(num);
        const ry = roundCoord(markerY);
        if (lastObs) {
          schedLine += ` M${roundCoord(lastObs.x)} ${roundCoord(lastObs.y)} H${rx} V${ry}`;
        } else if (Number.isFinite(oldNum)) {
          const anchorX = sameTime
            ? Math.max(left, rx - 60)
            : left + ((Math.max(start, v._detectedTs) - start) / Math.max(1, end - start)) * plotW;
          const anchorY = roundCoord(yOf(oldNum));
          schedLine += ` M${roundCoord(anchorX)} ${anchorY} H${rx} V${ry}`;
        }
      }
    } else if (kind === "removed" || !Number.isFinite(num)) {
      markerY = bottom;
      if (lastObs) {
        obsLine += ` H${rx}`;
        schedLine += ` M${rx} ${roundCoord(lastObs.y)} V${bottom}`;
        lastObs = null;
      } else if (Number.isFinite(oldNum)) {
        schedLine += ` M${rx} ${roundCoord(yOf(oldNum))} V${bottom}`;
      }
    } else {
      markerY = yOf(num);
      const ry = roundCoord(markerY);
      if (lastObs) {
        obsLine += ` H${rx} V${ry}`;
      } else {
        obsLine += ` M${rx} ${ry}`;
      }
      lastObs = { x, y: markerY, amount: num };
    }

    const ry = roundCoord(markerY);
    const pct = resolveDeltaPct(v);
    let deltaSvg = "";
    if (
      (kind === "increase" || kind === "decrease" || kind === "scheduled") &&
      Number.isFinite(pct) &&
      pct !== 0
    ) {
      const deltaText = formatDeltaPct(pct, { decimals: 1, arrow: false });
      const labelY =
        kind === "decrease"
          ? Math.min(bottom - 6, ry + 18)
          : Math.max(top - 6, ry - 10);
      const anchor = rx > right - 36 ? "end" : rx < left + 36 ? "start" : "middle";
      const cls = kind === "increase" ? "up" : kind === "decrease" ? "down" : "";
      deltaSvg = `<text class="plot-delta-label${cls ? " " + cls : ""}" x="${rx}" y="${roundCoord(labelY)}" text-anchor="${anchor}">${esc(deltaText)}</text>`;
    }

    const tip = buildEventTooltip(v);
    const aria = `${label(kind)} ${v.new_amount_usd != null ? formatUsd(v.new_amount_usd) : ""}`.trim();
    markers.push(
      `<g class="plot-hit" tabindex="0" role="img" aria-label="${esc(aria)}" data-tip="${esc(tip)}">` +
        `<circle cx="${rx}" cy="${ry}" r="11" fill="transparent" stroke="none"/>` +
        renderMarkerShape(kind, rx, ry) +
        deltaSvg +
        `</g>`,
    );
  }

  const xLabels = [];
  const startLabel = toThaiYmd(start);
  const lastIsScheduled = values.at(-1)?.event === "scheduled";
  const endLabel = sameTime
    ? values.length > 1
      ? `${values.length} เหตุการณ์ในวันเดียวกัน`
      : "พบราคาครั้งแรก"
    : `${toThaiYmd(end)}${lastIsScheduled ? " (มีผล)" : ""}`;
  xLabels.push(`<text class="plot-text" x="${left}" y="196">${esc(startLabel)}</text>`);
  if (!sameTime && values.length > 2) {
    const midTs = start + (end - start) / 2;
    xLabels.push(
      `<text class="plot-text" x="${roundCoord(left + plotW / 2)}" y="196" text-anchor="middle">${esc(toThaiYmd(midTs))}</text>`,
    );
  }
  xLabels.push(`<text class="plot-text" x="${right}" y="196" text-anchor="end">${esc(endLabel)}</text>`);

  const orderedLegend = EVENT_TYPES.filter((k) => presentKinds.has(k));

  return (
    `<section class="panel pad chart-panel">` +
    `<div class="chart-head split">` +
    `<h2>ประวัติราคา (USD)</h2>` +
    renderSelect("series", "เลือกรายการราคา", keys, { filters, vendors }) +
    `</div>` +
    `<div class="chart-meta">${computeSeriesSummary(values)}</div>` +
    `<svg class="plot" viewBox="0 0 820 212" role="img" aria-label="กราฟประวัติราคา">` +
    gridParts.join("") +
    `<path class="plot-axis" d="M${left} ${top}V${bottom}H${right}"/>` +
    (obsLine ? `<path class="plot-line" d="${obsLine.trim()}"/>` : "") +
    (schedLine
      ? `<path class="plot-line-scheduled" d="${schedLine.trim()}" stroke-dasharray="5 4"/>`
      : "") +
    markers.join("") +
    xLabels.join("") +
    `</svg>` +
    renderLegend(orderedLegend) +
    `</section>`
  );
}

function renderDeltaLollipopChart(deltaItems, allEvents, vendors) {
  const totalDeltas = deltaItems.length;
  let plotted = [...deltaItems];
  const capped = plotted.length > MAX_LOLLIPOP_ITEMS;
  if (capped) {
    // Keep highest-impact price changes first, prioritizing observed changes over scheduled.
    plotted.sort((a, b) => {
      const aObs = a.event.event === "scheduled" ? 0 : 1;
      const bObs = b.event.event === "scheduled" ? 0 : 1;
      if (aObs !== bObs) return bObs - aObs;
      return Math.abs(b.pct) - Math.abs(a.pct);
    });
    plotted = plotted.slice(0, MAX_LOLLIPOP_ITEMS);
  }
  plotted.sort((a, b) => {
    if (a.plotTs !== b.plotTs) return a.plotTs - b.plotTs;
    return Math.abs(b.pct) - Math.abs(a.pct);
  });

  const maxAbsPct = Math.max(60, ...plotted.map((item) => Math.abs(item.pct) * 1.15));
  const yLim = Math.ceil(maxAbsPct / 20) * 20;

  const left = 68;
  const right = 790;
  const top = 24;
  const bottom = 176;
  const plotW = right - left;
  const plotH = bottom - top;
  const yZero = top + plotH / 2;
  const yOf = (pct) => yZero - (pct / yLim) * (plotH / 2);

  const gridParts = [];
  const showThresholdLeftTick = Math.abs(yOf(50) - yZero) >= 16;
  for (const tick of [-yLim, -50, 0, 50, yLim]) {
    if (Math.abs(tick) === 50 && yLim === 50) continue;
    const y = roundCoord(yOf(tick));
    if (tick === 0) {
      gridParts.push(`<line class="plot-axis" x1="${left}" y1="${y}" x2="${right}" y2="${y}"/>`);
    } else if (Math.abs(tick) === 50) {
      gridParts.push(
        `<line class="plot-threshold" x1="${left}" y1="${y}" x2="${right}" y2="${y}" stroke-dasharray="4 4"/>`,
      );
    } else {
      gridParts.push(`<line class="plot-grid" x1="${left}" y1="${y}" x2="${right}" y2="${y}"/>`);
    }
    if (Math.abs(tick) !== 50 || showThresholdLeftTick) {
      const tickText = tick > 0 ? `+${tick}%` : `${tick}%`;
      gridParts.push(
        `<text class="plot-text" x="${left - 10}" y="${roundCoord(y + 4)}" text-anchor="end">${esc(tickText)}</text>`,
      );
    }
  }
  gridParts.push(
    `<text class="plot-text" x="${right}" y="${roundCoord(yOf(50) - 4)}" text-anchor="end">V-11 +50%</text>`,
    `<text class="plot-text" x="${right}" y="${roundCoord(yOf(-50) + 12)}" text-anchor="end">V-11 -50%</text>`,
  );

  const count = plotted.length;
  const slotW = count > 0 ? plotW / count : plotW;
  const hitW = roundCoord(Math.max(10, Math.min(28, slotW)));
  const showAllLabels = count <= 16;
  const presentKinds = new Set();
  const stems = [];
  const dividers = [];
  let prevDay = "";

  for (let i = 0; i < count; i += 1) {
    const item = plotted[i];
    const { event: e, pct, plotTs } = item;
    const x = count === 1 ? left + plotW / 2 : left + (i + 0.5) * slotW;
    const rx = roundCoord(x);
    const ry = roundCoord(yOf(pct));
    const kind = e.event === "scheduled" ? "scheduled" : pct >= 0 ? "increase" : "decrease";
    presentKinds.add(kind);

    const day = toThaiYmd(plotTs);
    if (prevDay && day !== prevDay) {
      const divX = roundCoord(left + i * slotW);
      dividers.push(`<line class="plot-grid" x1="${divX}" y1="${top}" x2="${divX}" y2="${bottom}"/>`);
    }
    prevDay = day;

    const stemCls =
      kind === "scheduled"
        ? "plot-stem-scheduled"
        : pct >= 0
          ? "plot-stem-up"
          : "plot-stem-down";
    const dashAttr = kind === "scheduled" ? ' stroke-dasharray="4 3"' : "";

    let labelSvg = "";
    if (showAllLabels) {
      const dy = pct >= 0 ? Math.max(top - 6, ry - 10) : Math.min(bottom + 12, ry + 17);
      const cls = kind === "increase" ? "up" : kind === "decrease" ? "down" : "";
      labelSvg =
        `<text class="plot-delta-label${cls ? " " + cls : ""}" x="${rx}" y="${roundCoord(dy)}" text-anchor="middle">` +
        `${esc(formatDeltaPct(pct, { decimals: 0, arrow: false }))}</text>`;
    }

    const hitTop = roundCoord(Math.min(yZero, ry) - 8);
    const hitHeight = roundCoord(Math.abs(yZero - ry) + 16);
    const vendorName = vendors?.[e.vendor]?.name || e.vendor || "";
    const tip = buildEventTooltip(e, { vendorName, includeModel: true });
    const aria = `${vendorName} ${e.model_id || ""} ${label(kind)} ${formatDeltaPct(pct)}`.trim();

    stems.push(
      `<g class="plot-hit" tabindex="0" role="img" aria-label="${esc(aria)}" data-tip="${esc(tip)}">` +
        `<rect x="${roundCoord(rx - hitW / 2)}" y="${hitTop}" width="${hitW}" height="${hitHeight}" fill="transparent" stroke="none"/>` +
        `<line class="${stemCls}" x1="${rx}" y1="${roundCoord(yZero)}" x2="${rx}" y2="${ry}"${dashAttr}/>` +
        renderMarkerShape(kind, rx, ry) +
        labelSvg +
        `</g>`,
    );
  }

  const firstDay = toThaiYmd(plotted[0].plotTs);
  const lastDay = toThaiYmd(plotted.at(-1).plotTs);
  const xLabels = [
    `<text class="plot-text" x="${left}" y="200">${esc(formatShortThaiDate(firstDay))}</text>`,
  ];
  if (firstDay !== lastDay) {
    const midDay = toThaiYmd(plotted[Math.floor(count / 2)].plotTs);
    if (midDay !== firstDay && midDay !== lastDay) {
      xLabels.push(
        `<text class="plot-text" x="${roundCoord(left + plotW / 2)}" y="200" text-anchor="middle">${esc(formatShortThaiDate(midDay))}</text>`,
      );
    }
    xLabels.push(
      `<text class="plot-text" x="${right}" y="200" text-anchor="end">${esc(formatShortThaiDate(lastDay))}</text>`,
    );
  } else {
    xLabels.push(
      `<text class="plot-text" x="${right}" y="200" text-anchor="end">${esc(`${totalDeltas.toLocaleString()} รายการในวันเดียวกัน`)}</text>`,
    );
  }

  const incCount = deltaItems.filter((d) => d.event.event === "increase").length;
  const decCount = deltaItems.filter((d) => d.event.event === "decrease").length;
  const schedCount = deltaItems.filter((d) => d.event.event === "scheduled").length;
  const v11Count = deltaItems.filter((d) => Math.abs(d.pct) > 50).length;
  const nonDeltaCount = allEvents.length - totalDeltas;

  const metaParts = [];
  if (incCount) metaParts.push(`<span class="up">ราคาขึ้น ${incCount.toLocaleString()}</span>`);
  if (decCount) metaParts.push(`<span class="down">ราคาลง ${decCount.toLocaleString()}</span>`);
  if (schedCount) metaParts.push(`ประกาศล่วงหน้า <strong>${schedCount.toLocaleString()}</strong>`);
  if (v11Count) metaParts.push(`เกิน ±50% (V-11) <strong>${v11Count.toLocaleString()}</strong>`);
  if (nonDeltaCount > 0) metaParts.push(`เหตุการณ์ฐาน/อื่น ${nonDeltaCount.toLocaleString()}`);
  if (capped) metaParts.push(`แสดง ${MAX_LOLLIPOP_ITEMS} รายการเด่นจาก ${totalDeltas.toLocaleString()}`);

  const legendKinds = ["increase", "decrease", "scheduled"].filter((k) => presentKinds.has(k));

  return (
    `<section class="panel pad chart-panel">` +
    `<div class="chart-head split">` +
    `<h2>แนวโน้มการเปลี่ยนแปลงราคา (%)</h2>` +
    `<div class="chart-meta">${metaParts.join(" · ")}</div>` +
    `</div>` +
    `<svg class="plot plot-timeline" viewBox="0 0 820 214" role="img" aria-label="กราฟแนวโน้มร้อยละการเปลี่ยนแปลงราคา">` +
    gridParts.join("") +
    dividers.join("") +
    `<path class="plot-axis" d="M${left} ${top}V${bottom}"/>` +
    stems.join("") +
    xLabels.join("") +
    `</svg>` +
    renderLegend(legendKinds) +
    `</section>`
  );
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

export function renderEventsTimelineChart(events, { vendors = {} } = {}) {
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
    return renderDeltaLollipopChart(deltaItems, events, vendors);
  }
  return renderDailyActivityChart(events, vendors);
}
