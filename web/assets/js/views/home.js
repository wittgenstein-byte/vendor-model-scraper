import { cell } from "../components/cells.js";
import { matchesFilters, renderModelSearch, renderSelect, vendorStatus } from "../components/filters.js";
import { DAY_MS, PAGE_SIZE } from "../constants.js";
import {
  esc,
  formatShutdownDate,
  formatThaiDate,
  label,
  refKey,
  renderModelIdentity,
  tag,
  toThaiYmd,
} from "../format.js";
import { icon } from "../icons.js";
import { priceWindow } from "../store.js";

const WINDOW_DAYS = 30;
const NEW_MODEL_DAYS = 7;
const INSIGHTS = [
  ["new", `โมเดลใหม่ ${NEW_MODEL_DAYS} วันล่าสุด`, ({ isNew }) => isNew],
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

function renderShutdown(model, days) {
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
    esc(prefix + formatShutdownDate(value)) +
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
  const domains = ctx.domainsOf(model.vendor);
  return replacement.values
    .map((id) => {
      const match = ctx.modelsByKey.get(refKey({ vendor: model.vendor, model_id: id }));
      return match
        ? renderModelIdentity(match, "model_id", domains, { includeDetail: true, evidence: null })
        : `<span class="identity-cell">${esc(id)}</span>`;
    })
    .join("");
}

function newModelsInWindow(catalog, firstDay, lastDay) {
  const runKey = ({ vendor, run_id }) => `${vendor}/${run_id}`;
  const successfulRuns = catalog.runs
    .filter((run) => run.status === "success" && (run.started || run.finished))
    .sort((a, b) =>
      Date.parse(a.started || a.finished) - Date.parse(b.started || b.finished),
    );
  const seenVendors = new Set();
  const runs = new Map();
  for (const [index, run] of successfulRuns.entries()) {
    runs.set(runKey(run), {
      index,
      day: toThaiYmd(run.finished || run.started),
      baseline: !seenVendors.has(run.vendor),
    });
    seenVendors.add(run.vendor);
  }

  const firstSeen = new Map();
  for (const change of catalog.changes) {
    if (change.change !== "new_model") continue;
    const key = runKey(change);
    const run = runs.get(key);
    if (!run) continue;
    const model = refKey(change);
    const existing = firstSeen.get(model);
    if (!existing || run.index < existing.index) {
      firstSeen.set(model, run);
    }
  }

  return new Set([...firstSeen]
    .filter(([, run]) => !run.baseline && run.day >= firstDay && run.day <= lastDay)
    .map(([model]) => model));
}

function replacementProof(model, id) {
  const proofs = model.provenance?.replacement_models;
  return Array.isArray(proofs) ? proofs.find((item) => item.model_id === id)?.evidence : null;
}

function overviewExport(entries) {
  const keys = ["model_id", "display_name", "vendor", "lifecycle", "earliest_shutdown_date",
    "confirmed_shutdown_date", "replacement_models"];
  const rows = entries.map(({ model }) => {
    const cells = {};
    for (const key of keys) {
      const value = model[key];
      if (key === "replacement_models" && value?.status === "ok") {
        cells[key] = {
          value: value.values.join(", "),
          sources: value.values.map((id) => replacementProof(model, id)),
        };
      } else if (value?.status) {
        cells[key] = value.status === "ok" ? cell(value.value, model.provenance?.[key]) : cell(value.status);
      } else {
        cells[key] = cell(value, model.provenance?.[key]);
      }
    }
    return { cells };
  });
  return { id: "overview", keys, rows };
}

export function renderOverviewResults(state, ctx) {
  const { catalog, filters, pageIdx } = state;
  const q = (filters.q || "").trim().toLowerCase();
  const day = toThaiYmd(ctx.nowMs);
  const today = Date.parse(day);
  const firstNewDay = toThaiYmd(ctx.nowMs - (NEW_MODEL_DAYS - 1) * DAY_MS);
  const newModels = newModelsInWindow(catalog, firstNewDay, day);
  const entries = catalog.models
    .filter(
      (model) =>
        (!filters.vendor || filters.vendor === model.vendor) &&
        (!filters.lifecycle || filters.lifecycle === (model.lifecycle || "unknown")) &&
        `${model.model_id || ""} ${model.display_name || ""}`.toLowerCase().includes(q),
    )
    .map((model) => ({
      model,
      isNew: newModels.has(refKey(model)),
      days: daysUntilShutdown(model.confirmed_shutdown_date, today),
    }));

  const selected = INSIGHTS.find(([key]) => key === filters.insight);
  const active = selected ? entries.filter(selected[2]) : [...entries];
  const rank = ({ days }) => (days >= 0 ? days : Infinity);
  active.sort((a, b) => rank(a) - rank(b) || refKey(a.model).localeCompare(refKey(b.model)));
  const lastPage = Math.max(0, Math.ceil(active.length / PAGE_SIZE) - 1);
  const index = Math.min(pageIdx.overview || 0, lastPage);
  const offset = index * PAGE_SIZE;
  const tableIndex = ctx.registerTable(overviewExport(active));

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
      const identity = renderModelIdentity(model, "model_id", domains, {
        showName: true, includeDetail: true, evidence: null,
      });
      return `<tr role="row">
      <td role="cell">${identity}</td>
      <td role="cell"><span class="overview-mobile-label">ผู้ให้บริการ</span>${esc(ctx.vendorName(model.vendor))}</td>
      <td role="cell"><span class="overview-mobile-label">สถานะ</span>${tag(model.lifecycle || "unknown")}</td>
      <td role="cell"><span class="overview-mobile-label">ยุติบริการ</span>${renderShutdown(model, days)}</td>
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
  return `<div class="overview-insights" aria-label="โมเดลใหม่และกำหนดยุติบริการ">${summary}</div>
    <div class="panel overview-list">
      <div class="bar"><button type="button" data-action="csv" data-table="${tableIndex}">Export CSV</button></div>
      ${table}${pages}</div>`;
}

function renderProviderSummary(slug, catalog, filters) {
  const last = catalog.vendors?.[slug]?.last;
  const run = catalog.runs.find((item) => item.vendor === slug);
  const target = encodeURIComponent(slug);
  const history = `<a href="#runs/${target}">${run ? tag(run.status) : "ยังไม่มีรอบ"}</a>`;
  if (!last) return `<div class="provider-stats">${history}<small>ยังไม่มีข้อมูลสำเร็จ</small></div>`;
  const stale = run && !["success", "running"].includes(run.status);
  const count = run?.status === "success"
    ? catalog.changes.filter((item) => item.vendor === slug && item.run_id === run.run_id).length
    : null;
  const adjustments = catalog.events.filter((event) =>
    matchesFilters(event, ["vendor", "event"], "detected_at", { ...filters, vendor: slug }),
  ).length;
  return `<div class="provider-stats">${history}
    <small>${stale ? "ใช้ข้อมูลเก่า" : "สำเร็จล่าสุด"} · ${esc(formatThaiDate(last.finished || last.started))}</small>
    <a href="#models/${target}">${esc(last.models)} รุ่น</a>
    ${count == null ? "<small>ยังสรุปการเปลี่ยนแปลงไม่ได้</small>" :
      `<a href="#changes/${target}">เปลี่ยนแปลง ${count} รายการ</a>`}
    <a href="#events/${target}/adjustments">ปรับราคา ${adjustments} ครั้งใน 30 วัน</a>
  </div>`;
}

function renderDirectory(directory, catalog, nowMs) {
  if (!directory) return "";
  const entries = Object.entries(directory);
  const filters = { event: "adjustments", ...priceWindow(catalog, nowMs) };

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
        meta = renderProviderSummary(slug, catalog, filters);
      }
      return (
        `<li data-mode="${esc(provider.mode)}" data-vendor="${esc(slug)}">` +
        `<strong>${esc(provider.name)}</strong>` +
        `<small class="overview-note">${esc(status)}</small>` +
        `${meta}</li>`
      );
    })
    .join("");
  return (
    `<details class="panel provider-directory" aria-label="รายชื่อผู้ให้บริการ">` +
    `<summary>ผู้ให้บริการทั้งหมด · ${entries.length} ราย</summary>` +
    `<ul class="vendor-ledger">${items}</ul></details>`
  );
}

export function renderHomeView(state, ctx) {
  const { catalog, filters } = state;
  const options = { filters, vendors: catalog.directory ?? catalog.vendors };
  const lifecycles = catalog.models.map((model) => model.lifecycle || "unknown");
  return {
    bodyHtml: `<section class="overview" aria-label="ภาพรวมทุกผู้ให้บริการ">
      ${renderDirectory(catalog.directory, catalog, ctx.nowMs)}
      <div class="overview-controls">
        ${renderModelSearch(filters.q)}
        ${renderSelect("vendor", "ทุกผู้ให้บริการ", Object.keys(options.vendors), options)}
        ${renderSelect("lifecycle", "ทุกสถานะ", lifecycles, options)}
      </div>
      <div data-slot="overview-results">${renderOverviewResults(state, ctx)}</div>
    </section>`,
  };
}
