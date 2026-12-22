import { renderSelect, vendorStatus } from "../components/filters.js";
import { DAY_MS, PAGE_SIZE } from "../constants.js";
import {
  detailsLink,
  esc,
  formatShutdownDate,
  label,
  refKey,
  renderEvidenceAction,
  renderEvidenceLink,
  renderModelPageText,
  resolveCatalogPage,
  resolveModelPage,
  sameEvidence,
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
  const domains = ctx.domainsOf(model.vendor);
  const sources = Array.isArray(model.provenance?.replacement_models)
    ? model.provenance.replacement_models
    : [];
  return replacement.values
    .map((id) => {
      const match = ctx.modelsByKey.get(refKey({ vendor: model.vendor, model_id: id }));
      const annProof = sources.find((item) => item?.model_id === id)?.evidence;
      if (match) {
        const actions = [];
        if (!resolveModelPage(match.model_page, domains)) {
          actions.push('<span class="no-model-page">ยังไม่พบหน้าเฉพาะรุ่น</span>');
        }
        actions.push(detailsLink(match));
        const proofHtml = renderEvidenceAction(annProof, domains, {
          labelText: "หลักฐานประกาศ",
          subject: id,
        });
        if (proofHtml) actions.push(proofHtml);
        return (
          `<span class="identity-cell">${renderModelPageText(id, match, domains)}` +
          `<span class="identity-actions">${actions.join("")}</span></span>`
        );
      }
      return annProof ? renderEvidenceLink(id, annProof, domains) : esc(id);
    })
    .join("");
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
      const nameEv = model.provenance?.display_name;
      const idEv = model.provenance?.model_id;
      const distinctEv = Boolean(nameEv && idEv && !sameEvidence(nameEv, idEv));
      const hasPage = Boolean(resolveModelPage(model.model_page, domains));
      const catalogPage = !hasPage && ctx.catalogPageOf
        ? resolveCatalogPage(ctx.catalogPageOf(model.vendor), domains)
        : null;
      const titleActions = [detailsLink(model, { labelText: "รายละเอียดในระบบ" })];
      if (distinctEv) {
        const nameProofHtml = renderEvidenceAction(nameEv, domains, {
          labelText: "หลักฐานชื่อ",
          subject: name,
        });
        if (nameProofHtml) titleActions.push(nameProofHtml);
      }
      const idActions = [];
      const idProofHtml = renderEvidenceAction(idEv || nameEv, domains, {
        labelText: distinctEv ? "หลักฐาน ID" : "หลักฐาน",
        subject: model.model_id,
      });
      if (idProofHtml) idActions.push(idProofHtml);
      if (!hasPage) {
        idActions.push('<span class="no-model-page">ยังไม่พบหน้าเฉพาะรุ่น</span>');
        if (catalogPage) {
          idActions.push(
            `<a class="catalog-page" href="${esc(catalogPage)}" target="_blank" rel="noopener noreferrer" aria-label="รายการรุ่นของผู้ให้บริการ · เปิดในแท็บใหม่">รายการรุ่นของผู้ให้บริการ<span class="ext-mark" aria-hidden="true">↗</span></a>`,
          );
        }
      }
      return `<tr role="row">
      <td role="cell">
        <div class="overview-title-row">${renderModelPageText(name, model, domains, { className: "overview-model" })}<span class="identity-actions">${titleActions.join("")}</span></div>
        <small class="overview-note"><span class="overview-id-row">${renderModelPageText(model.model_id, model, domains)}<span class="identity-actions">${idActions.join("")}</span></span></small>
      </td>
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
