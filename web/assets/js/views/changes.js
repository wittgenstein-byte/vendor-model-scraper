import { renderIsolated } from "../components/boundary.js";
import { buildRow, cell, cutoffCell, deprecationCell } from "../components/cells.js";
import { matchesFilters, renderFilterBar, renderSelect } from "../components/filters.js";
import { renderTable } from "../components/table.js";
import { DEPRECATION_FIELDS, FIELD_NAMES } from "../constants.js";
import { formatFieldValue } from "../format.js";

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
  const body = renderIsolated(
    "รายการที่เปลี่ยน",
    () => {
      const rows = db.changes
        .filter((r) => matchesFilters(r, ["vendor", "run_id", "change"], null, filters))
        .map((r) => {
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
          row.cells.field = cell(r.field, null, FIELD_NAMES[r.field]);
          row.cells.old_value = deprecationCell(r.field, r.old_value, r.old_evidence, allowed);
          row.cells.new_value = deprecationCell(r.field, r.new_value, r.new_evidence, allowed);
          return row;
        });
      return renderTable({ id: "changes", title: "รายการที่เปลี่ยน", keys, rows }, ctx);
    },
    { onError: ctx.onError },
  );
  return { bodyHtml: bar + body };
}
