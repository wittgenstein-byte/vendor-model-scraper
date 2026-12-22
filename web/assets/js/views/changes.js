import { renderIsolated } from "../components/boundary.js";
import { buildRow, cell, cutoffCell, deprecationCell } from "../components/cells.js";
import { matchesFilters, renderFilterBar, renderSelect } from "../components/filters.js";
import { renderTable } from "../components/table.js";
import { DEPRECATION_FIELDS, FIELD_NAMES } from "../constants.js";
import { label, formatFieldValue } from "../format.js";

function renderChangesKpi(changes) {
  const models = new Set();
  let newModels = 0;
  let removedModels = 0;
  let lifecycleChanges = 0;
  let fieldChanges = 0;
  let priceChanges = 0;
  let warnErr = 0;

  for (const r of changes) {
    if (r.model_id) models.add(`${r.vendor}/${r.model_id}`);
    if (r.change === "new_model") newModels += 1;
    else if (r.change === "removed_model") removedModels += 1;
    else if (r.change === "lifecycle_changed") lifecycleChanges += 1;
    else if (r.change === "field_changed") fieldChanges += 1;
    else if (r.change === "price_changed") priceChanges += 1;
    if (r.validation && r.validation !== "pass" && r.validation !== "ok") warnErr += 1;
  }

  return (
    `<section class="kpi-strip" aria-label="สรุปการเปลี่ยนแปลง">` +
    `<div class="kpi-cell"><span class="kpi-label">รายการที่เปลี่ยน</span>` +
    `<strong class="kpi-value">${changes.length.toLocaleString()}</strong>` +
    `<span class="kpi-sub">${models.size.toLocaleString()} โมเดลที่ได้รับผลกระทบ</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">โมเดลใหม่ / หายไป</span>` +
    `<strong class="kpi-value">${(newModels + removedModels).toLocaleString()}</strong>` +
    `<span class="kpi-sub">ใหม่ ${newModels} · หาย ${removedModels}</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">เปลี่ยนสถานะ / สเปก</span>` +
    `<strong class="kpi-value">${(lifecycleChanges + fieldChanges).toLocaleString()}</strong>` +
    `<span class="kpi-sub">สถานะ ${lifecycleChanges} · สเปก ${fieldChanges}</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">เปลี่ยนราคา</span>` +
    `<strong class="kpi-value">${priceChanges.toLocaleString()}</strong>` +
    `<span class="kpi-sub">ควรตรวจ/ผิดพลาด ${warnErr} รายการ</span></div>` +
    `</section>`
  );
}

export function renderChangesView(state, ctx) {
  const db = state.catalog;
  const filters = state.filters;
  const keys = [
    "model_id",
    "vendor",
    "change",
    "field",
    "old_value",
    "new_value",
    "change_pct",
    "validation",
    "run_id",
  ];
  const bar = renderFilterBar(
    renderSelect("run_id", "ทุกรอบ", db.runs.map((r) => r.run_id), { filters, vendors: db.vendors }) +
      renderSelect("change", "ทุกการเปลี่ยนแปลง", db.changes.map((r) => r.change), {
        filters,
        vendors: db.vendors,
      }),
    false,
    { filters, vendors: db.directory ?? db.vendors },
  );
  const filtered = db.changes.filter((r) =>
    matchesFilters(r, ["vendor", "run_id", "change"], null, filters),
  );
  const kpi = renderChangesKpi(filtered);
  const body = renderIsolated(
    "รายการที่เปลี่ยน",
    () => {
      const rows = filtered.map((r) => {
        const allowed = ctx.domainsOf(r.vendor);
        if (r.field === "knowledge_cutoff") {
          const row = buildRow(r, keys, {}, ctx);
          row.cells.field = cell(r.field, null, FIELD_NAMES[r.field]);
          row.cells.old_value = cutoffCell(
            r.old_value,
            r.old_evidence,
            allowed,
            null,
            r.previous_observation,
          );
          row.cells.new_value = cutoffCell(r.new_value, r.new_evidence || r.evidence, allowed);
          return row;
        }
        if (!DEPRECATION_FIELDS.includes(r.field)) {
          const row = buildRow(
            r,
            keys,
            {
              old_value: r.old_evidence || (r.new_value == null ? r.evidence : null),
              new_value: r.new_value == null ? null : r.new_evidence || r.evidence,
            },
            ctx,
          );
          if (r.field === "lifecycle") {
            for (const key of ["old_value", "new_value"]) {
              if (typeof r[key] === "string") row.cells[key].display = label(r[key]);
            }
          }
          if (r.old_value && typeof r.old_value === "object") {
            const formatted = formatFieldValue(r.field, r.old_value);
            row.cells.old_value = cell(
              formatted,
              r.old_evidence || (r.new_value == null ? r.evidence : null),
              formatted,
            );
          }
          if (r.new_value && typeof r.new_value === "object") {
            const formatted = formatFieldValue(r.field, r.new_value);
            row.cells.new_value = cell(formatted, r.new_evidence || r.evidence, formatted);
          }
          return row;
        }
        const row = buildRow(r, keys, {}, ctx);
        const depCtx = { vendor: r.vendor, modelsByKey: ctx.modelsByKey };
        row.cells.field = cell(r.field, null, FIELD_NAMES[r.field]);
        row.cells.old_value = deprecationCell(r.field, r.old_value, r.old_evidence, allowed, depCtx);
        row.cells.new_value = deprecationCell(r.field, r.new_value, r.new_evidence, allowed, depCtx);
        return row;
      });
      return renderTable({ id: "changes", title: "รายการที่เปลี่ยน", keys, rows }, ctx);
    },
    { onError: ctx.onError },
  );
  return { bodyHtml: bar + kpi + body };
}
