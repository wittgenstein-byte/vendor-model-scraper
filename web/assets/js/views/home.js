import { renderSelect, vendorStatus } from "../components/filters.js";
import { DAY_MS, PAGE_SIZE } from "../constants.js";
import {
  detailHash,
  esc,
  formatShutdownDate,
  label,
  refKey,
  renderEvidenceLink,
  tag,
  toThaiYmd,
} from "../format.js";
import { icon } from "../icons.js";

const WINDOW_DAYS = 30;
const INSIGHTS = [
  ["soon", "ยุติบริการภายใน 30 วัน", ({ days }) => days >= 0 && days <= WINDOW_DAYS],
  [
    "watch",
    "เลิกแนะนำแล้ว · ยังไม่ทราบวันยุติที่แน่นอน",
    ({ model, days }) => model.lifecycle === "deprecated" && !Number.isFinite(days),
  ],
];

function daysUntilShutdown(date, today) {
  if (
    date?.status !== "ok" ||
    date.precision !== "day" ||
    !/^\d{4}-\d{2}-\d{2}$/.test(date.value)
  ) {
    return NaN;
  }
  const ms = Date.parse(date.value);
  if (!Number.isFinite(ms) || new Date(ms).toISOString().slice(0, 10) !== date.value) {
    return NaN;
  }
  return (ms - today) / DAY_MS;
}

function renderShutdown(model, days, domains) {
  const confirmed = model.confirmed_shutdown_date;
  const earliest = model.earliest_shutdown_date;
  const dateField =
    confirmed?.status === "ok"
      ? "confirmed_shutdown_date"
      : earliest?.status === "ok"
        ? "earliest_shutdown_date"
        : null;
  const date = dateField && model[dateField];
  const conflict = confirmed?.status === "conflict" || earliest?.status === "conflict";
  const value = date?.value;
  const status =
    confirmed?.status !== "ok" && confirmed?.status !== "not_published"
      ? confirmed?.status
      : earliest?.status;
  if (!value) {
    const message = conflict ? label("conflict") : status ? label(status) : "ยังไม่เผยแพร่";
    return `<span class="muted">${esc(message)}</span>`;
  }
  const prefix = dateField === "earliest_shutdown_date" ? "อาจยุติบริการ " : "";
  const timing = Number.isFinite(days)
    ? days === 0
      ? "วันนี้"
      : days > 0
        ? `อีก ${days} วัน`
        : "เลยกำหนดยุติบริการแล้ว"
    : "";
  const note = [
    conflict ? label("conflict") : "",
    dateField === "confirmed_shutdown_date" && !Number.isFinite(days)
      ? "ระบุวันไม่แน่นอน"
      : timing,
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    renderEvidenceLink(prefix + formatShutdownDate(value), model.provenance?.[dateField], domains) +
    (note ? `<small class="overview-note">${esc(note)}</small>` : "")
  );
}

function renderReplacements(model, ctx) {
  const replacement = model.replacement_models;
  if (
    replacement?.status !== "ok" ||
    !Array.isArray(replacement.values) ||
    !replacement.values.length
  ) {
    return replacement?.status === "conflict" ? esc(label("conflict")) : "—";
  }
  return replacement.values
    .map((id) => {
      const match = ctx.modelsByKey.get(refKey({ vendor: model.vendor, model_id: id }));
      return match ? `<a href="${detailHash(match)}">${esc(id)}</a>` : esc(id);
    })
    .join("<br>");
}

function renderKpiStrip(catalog, ctx) {
  const today = Date.parse(toThaiYmd(ctx.nowMs));
  const totalModels = catalog.models.length;
  const enabledVendors = Object.keys(catalog.vendors || {}).length;
  const dirEntries = Object.entries(catalog.directory || {});
  const totalProviders = dirEntries.length || enabledVendors;
  const refOnlyCount = dirEntries.filter(([, p]) => p.mode === "reference_only").length;

  const anchor =
    catalog.demo && catalog.events?.length ? Date.parse(catalog.events[0].detected_at) : ctx.nowMs;
  const baseMs = Number.isFinite(anchor) ? anchor : ctx.nowMs;
  const cutoffMs = baseMs - WINDOW_DAYS * DAY_MS;

  let recentEvents = 0;
  let incCount = 0;
  let decCount = 0;
  let addedCount = 0;
  for (const ev of catalog.events || []) {
    const ts = Date.parse(ev.detected_at);
    if (!Number.isFinite(ts) || ts < cutoffMs) continue;
    recentEvents += 1;
    if (ev.event === "increase") incCount += 1;
    else if (ev.event === "decrease") decCount += 1;
    else if (ev.event === "added") addedCount += 1;
  }

  let warnCount = 0;
  let soonCount = 0;
  let attentionCount = 0;
  for (const m of catalog.models) {
    const hasWarn = m.validation?.result && m.validation.result !== "pass";
    const days = daysUntilShutdown(m.confirmed_shutdown_date, today);
    const isSoon = Number.isFinite(days) && days >= 0 && days <= WINDOW_DAYS;
    if (hasWarn) warnCount += 1;
    if (isSoon) soonCount += 1;
    if (hasWarn || isSoon) attentionCount += 1;
  }

  const eventSub =
    incCount || decCount
      ? `ขึ้น ${incCount.toLocaleString()} · ลง ${decCount.toLocaleString()}`
      : `เพิ่มใหม่ ${addedCount.toLocaleString()} รายการ`;
  const vendorSub = refOnlyCount
    ? `จากทั้งหมด ${totalProviders} ราย · อ้างอิง ${refOnlyCount} ราย`
    : `จากทั้งหมด ${totalProviders} ราย`;

  return (
    `<section class="kpi-strip" aria-label="สรุปภาพรวม">` +
    `<div class="kpi-cell"><span class="kpi-label">โมเดลทั้งหมด</span>` +
    `<strong class="kpi-value">${totalModels.toLocaleString()}</strong>` +
    `<span class="kpi-sub">สแนปช็อตล่าสุดในระบบ</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">ผู้ให้บริการที่เปิด</span>` +
    `<strong class="kpi-value">${enabledVendors.toLocaleString()}</strong>` +
    `<span class="kpi-sub">${esc(vendorSub)}</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">เหตุการณ์ราคา 30 วัน</span>` +
    `<strong class="kpi-value">${recentEvents.toLocaleString()}</strong>` +
    `<span class="kpi-sub">${esc(eventSub)}</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">รายการต้องตรวจสอบ</span>` +
    `<strong class="kpi-value">${attentionCount.toLocaleString()}</strong>` +
    `<span class="kpi-sub">คำเตือน ${warnCount.toLocaleString()} · ใกล้ยุติ ${soonCount.toLocaleString()}</span></div>` +
    `</section>`
  );
}

export function renderOverviewResults(state, ctx) {
  const { catalog, filters, pageIdx } = state;
  const q = (filters.q || "").trim().toLowerCase();
  const today = Date.parse(toThaiYmd(ctx.nowMs));
  const entries = catalog.models
    .filter(
      (model) =>
        (!filters.vendor || filters.vendor === model.vendor) &&
        (!filters.lifecycle || filters.lifecycle === (model.lifecycle || "unknown")) &&
        `${model.model_id || ""} ${model.display_name || ""}`.toLowerCase().includes(q),
    )
    .map((model) => ({ model, days: daysUntilShutdown(model.confirmed_shutdown_date, today) }));

  const selected = INSIGHTS.find(([key]) => key === filters.insight);
  const active = selected ? entries.filter(selected[2]) : [...entries];
  const rank = ({ days }) => (days >= 0 ? days : Infinity);
  active.sort((a, b) => rank(a) - rank(b) || refKey(a.model).localeCompare(refKey(b.model)));
  const lastPage = Math.max(0, Math.ceil(active.length / PAGE_SIZE) - 1);
  const index = Math.min(pageIdx.overview || 0, lastPage);
  const offset = index * PAGE_SIZE;

  const summary = INSIGHTS.map(
    ([key, title, matches]) =>
      `<button type="button" data-action="overview-insight" data-key="${key}" ` +
      `aria-pressed="${selected?.[0] === key}"><strong>${entries.filter(matches).length.toLocaleString()}</strong>` +
      `<span>${esc(title)}</span></button>`,
  ).join("");

  const rows = active
    .slice(offset, offset + PAGE_SIZE)
    .map(({ model, days }) => {
      const domains = ctx.domainsOf(model.vendor);
      const name = model.display_name || model.model_id;
      const id = renderEvidenceLink(model.model_id, model.provenance?.model_id, domains);
      return `<tr role="row">
      <td role="cell"><a class="detail overview-model" href="${detailHash(model)}">${esc(name)}</a>
        <small class="overview-note">${id}</small></td>
      <td role="cell"><span class="overview-mobile-label">ผู้ให้บริการ</span>${esc(ctx.vendorName(model.vendor))}</td>
      <td role="cell"><span class="overview-mobile-label">สถานะ</span>${tag(model.lifecycle || "unknown")}</td>
      <td role="cell"><span class="overview-mobile-label">ยุติบริการ</span>${renderShutdown(model, days, domains)}</td>
      <td role="cell"><span class="overview-mobile-label">โมเดลทดแทน</span>${renderReplacements(model, ctx)}</td>
    </tr>`;
    })
    .join("");
  const table = rows
    ? `<table class="overview-table" role="table" aria-label="โมเดลและกำหนดยุติบริการ">
      <thead role="rowgroup"><tr role="row">
        <th scope="col" role="columnheader">โมเดล</th>
        <th scope="col" role="columnheader">ผู้ให้บริการ</th>
        <th scope="col" role="columnheader">สถานะ</th>
        <th scope="col" role="columnheader">กำหนดยุติบริการ</th>
        <th scope="col" role="columnheader">โมเดลทดแทน</th>
      </tr></thead>
      <tbody role="rowgroup">${rows}</tbody>
    </table>`
    : `<p class="overview-empty">${icon("info", { size: 15 })}<span>ไม่พบโมเดลที่ตรงกับตัวกรอง</span></p>`;
  const pages =
    lastPage > 0
      ? `<div class="pager">
    <button type="button" data-action="overview-page" data-key="prev" ${index ? "" : "disabled"}>${icon("chevron-left", { size: 14 })}<span>ก่อนหน้า</span></button>
    <span>${offset + 1}–${Math.min(offset + PAGE_SIZE, active.length)} / ${active.length}</span>
    <button type="button" data-action="overview-page" data-key="next" ${index < lastPage ? "" : "disabled"}><span>ถัดไป</span>${icon("chevron-right", { size: 14 })}</button>
  </div>`
      : "";
  return `<div class="overview-insights" aria-label="สรุปกำหนดยุติบริการ">${summary}</div>
    <div class="panel overview-list">${table}${pages}</div>`;
}

function renderDirectory(directory, catalog) {
  if (!directory) return "";
  const entries = Object.entries(directory);
  const modelCounts = new Map();
  const warnCounts = new Map();
  for (const m of catalog.models || []) {
    modelCounts.set(m.vendor, (modelCounts.get(m.vendor) || 0) + 1);
    if (m.validation?.result && m.validation.result !== "pass") {
      warnCounts.set(m.vendor, (warnCounts.get(m.vendor) || 0) + 1);
    }
  }

  const items = entries
    .map(([slug, provider]) => {
      const reference = provider.mode === "reference_only";
      const enabled = provider.mode === "enabled";
      const status = vendorStatus(provider.mode);
      let meta = "";
      if (reference) {
        const links = [
          ["models", "โมเดล"],
          ["pricing", "ราคา"],
        ]
          .map(
            ([key, title]) =>
              `<a href="${esc(provider[key])}" target="_blank" rel="noopener noreferrer" ` +
              `aria-label="${esc(provider.name)} · ${title}">${title} ${icon("external-link", { size: 12 })}</a>`,
          )
          .join(" · ");
        meta = `<span class="vendor-row-meta">${links}</span>`;
      } else if (enabled) {
        const count = modelCounts.get(slug) || 0;
        const warns = warnCounts.get(slug) || 0;
        const hasLast = Boolean(catalog.vendors?.[slug]?.last);
        const parts = hasLast
          ? [`${count.toLocaleString()} รุ่น`, ...(warns ? [`เตือน ${warns}`] : [])]
          : ["ยังไม่มีข้อมูล"];
        meta = `<span class="vendor-row-meta">${esc(parts.join(" · "))}</span>`;
      }
      return (
        `<li data-mode="${esc(provider.mode)}">` +
        `<strong>${esc(provider.name)}</strong>` +
        `<small class="overview-note">${esc(status)}</small>` +
        `${meta}</li>`
      );
    })
    .join("");
  return (
    `<section class="panel provider-directory" aria-label="รายชื่อผู้ให้บริการ">` +
    `<div class="bar"><h2>ผู้ให้บริการทั้งหมด <small>· ${entries.length} ราย</small></h2></div>` +
    `<ul class="vendor-ledger">${items}</ul></section>`
  );
}

export function renderHomeView(state, ctx) {
  const { catalog, filters } = state;
  const options = { filters, vendors: catalog.directory ?? catalog.vendors };
  const lifecycles = catalog.models.map((model) => model.lifecycle || "unknown");
  return {
    bodyHtml: `<section class="overview" aria-label="ภาพรวมทุกผู้ให้บริการ">
      ${renderKpiStrip(catalog, ctx)}
      ${renderDirectory(catalog.directory, catalog)}
      <div class="overview-controls">
        <input type="search" id="query" aria-label="ค้นหาโมเดล" placeholder="ค้นหาชื่อหรือรหัสโมเดล" value="${esc(filters.q || "")}">
        ${renderSelect("vendor", "ทุกผู้ให้บริการ", Object.keys(options.vendors), options)}
        ${renderSelect("lifecycle", "ทุกสถานะ", lifecycles, options)}
      </div>
      <div data-slot="overview-results">${renderOverviewResults(state, ctx)}</div>
    </section>`,
  };
}
