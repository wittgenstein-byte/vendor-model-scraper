import { renderIsolated } from "../components/boundary.js";
import { buildRow, cell, fieldCell } from "../components/cells.js";
import { matchesFilters, renderFilterBar, renderSelect } from "../components/filters.js";
import { renderTable } from "../components/table.js";
import { FIELD_NAMES } from "../constants.js";
import {
  detailHash,
  esc,
  formatTimeWindow,
  money,
  muted,
  normalizeEvidenceList,
  renderEvidenceLink,
  tag,
} from "../format.js";
import { icon } from "../icons.js";
import { resolveReferenceDay } from "../schema.js";

export const MODEL_COLUMNS = Object.freeze([
  "model_id",
  "vendor",
  "display_name",
  "category",
  "lifecycle",
  "context_window",
  "max_input_tokens",
  "max_output_tokens",
  "knowledge_cutoff",
  "reasoning",
  "input",
  "output",
  "cache_read",
  "validation",
]);

export function renderModelsTable(state, ctx) {
  const db = state.catalog;
  const visible = state.visibleCols || new Set(MODEL_COLUMNS);
  const filters = state.filters;
  const q = (filters.q || "").toLowerCase();
  const day = resolveReferenceDay(db, ctx.nowMs);

  const rows = db.models
    .filter(
      (m) =>
        matchesFilters(
          { ...m, validation: m.validation.result },
          ["vendor", "category", "lifecycle", "validation"],
          null,
          filters,
        ) && `${m.model_id} ${m.display_name}`.toLowerCase().includes(q),
    )
    .map((m) => {
      const allowed = ctx.domainsOf(m.vendor);
      const row = buildRow(m, ["model_id", "vendor"], {}, ctx);
      row.href = detailHash(m);
      for (const k of MODEL_COLUMNS.slice(2, 10)) {
        row.cells[k] = fieldCell(m, k, allowed);
      }
      const scope = db.vendors[m.vendor]?.scope || {};
      const prices = Array.isArray(m.prices) ? m.prices : [];
      for (const k of MODEL_COLUMNS.slice(10, 13)) {
        const matched = prices.filter(
          (p) =>
            p.component === k &&
            p.service_tier === scope.tier &&
            (p.region ?? null) === (scope.region ?? null) &&
            (!scope.billing_tier || p.condition?.billing_tier === scope.billing_tier) &&
            !p.condition?.promotion &&
            (!p.condition?.modality || p.condition.modality === "non-audio") &&
            (!p.effective_from || p.effective_from <= day) &&
            (!p.effective_to || p.effective_to >= day),
        );
        const good = matched.filter((a) => a.status === "ok");
        const refs = () =>
          `<div class="price-stack">` +
          good
            .map((a) => {
              const tags = [
                a.condition?.prompt_tokens,
                a.condition?.mode,
                formatTimeWindow(a.condition?.time_window),
              ].filter(Boolean);
              const extraTip = a.condition?.time_window_schedule
                ? `ตารางเวลา: ${a.condition.time_window_schedule}`
                : "";
              return (
                `<span class="price-line">` +
                renderEvidenceLink(
                  "$" + money(a.amount_usd) + (tags.length ? ` (${tags.join(", ")})` : ""),
                  a.evidence,
                  allowed,
                  extraTip,
                ) +
                `</span>`
              );
            })
            .join("") +
          `</div>`;
        row.cells[k] = {
          ...cell(
            good.map((a) => a.amount_usd).join(" | "),
            good[0]?.evidence,
            null,
            good.length ? refs : muted(matched.length ? matched[0].status : "—"),
          ),
          sources: good
            .flatMap((a) => [a.evidence, ...normalizeEvidenceList(a.basis_evidence)])
            .filter(Boolean),
        };
      }
      row.cells.validation = cell(
        m.validation.result,
        null,
        null,
        tag(m.validation.result),
      );
      return row;
    });

  return renderTable(
    {
      id: "models",
      title: "โมเดล · Standard Paid / 1M tokens",
      keys: MODEL_COLUMNS.filter((k) => visible.has(k)),
      rows,
    },
    ctx,
  );
}

export function renderModelsView(state, ctx) {
  const db = state.catalog;
  const all = db.models;
  const visible = state.visibleCols || new Set(MODEL_COLUMNS);
  const filters = state.filters;

  const extra =
    `<input type="search" id="query" aria-label="ค้นหา Model ID หรือชื่อ" placeholder="ค้นหา Model ID หรือชื่อ" value="${esc(filters.q || "")}">` +
    renderSelect("category", "ทุกประเภท", all.map((m) => m.category), { filters, vendors: db.vendors }) +
    renderSelect("lifecycle", "ทุกสถานะรุ่น", all.map((m) => m.lifecycle), { filters, vendors: db.vendors }) +
    renderSelect("validation", "ทุกผลตรวจ", ["pass", "warning", "error"], { filters, vendors: db.vendors }) +
    `<button type="button" data-action="columns" aria-expanded="${Boolean(filters.columns)}">${icon("columns-3", { size: 14 })}<span>คอลัมน์</span></button>`;

  let html = renderFilterBar(extra, false, { filters, vendors: db.directory ?? db.vendors });
  if (filters.columns) {
    html +=
      `<div class="columns">` +
      MODEL_COLUMNS.map(
        (k) =>
          `<label><input type="checkbox" data-col="${k}" ${visible.has(k) ? "checked" : ""}${k === "model_id" ? " disabled" : ""}>${esc(FIELD_NAMES[k] || k)}</label>`,
      ).join("") +
      `</div>`;
  }
  const tableHtml = renderIsolated("ตารางโมเดล", () => renderModelsTable(state, ctx), {
    onError: ctx.onError,
  });
  return { bodyHtml: `${html}<div data-slot="models-table">${tableHtml}</div>` };
}
