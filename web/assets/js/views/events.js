import { renderIsolated } from "../components/boundary.js";
import { buildRow } from "../components/cells.js";
import { matchesFilters, renderFilterBar, renderSelect } from "../components/filters.js";
import { renderTable } from "../components/table.js";
import { FIELD_NAMES } from "../constants.js";

export function renderEventsTable(events, vendor, ctx) {
  const keys = [
    "model_id",
    "detected_at",
    "vendor",
    "event",
    "component",
    "old_amount_usd",
    "new_amount_usd",
    "change_pct",
    "service_tier",
    "unit",
    "region",
    "condition",
    "last_seen_old_at",
    "vendor_effective_date",
    "run_id",
  ];
  const rows = events.map((e) => {
    const proof = e.new_evidence || e.old_evidence;
    return buildRow(
      e,
      keys,
      {
        old_amount_usd: e.old_evidence,
        new_amount_usd: e.new_evidence,
        component: proof,
        condition: proof,
        service_tier: proof,
        unit: proof,
        region: proof,
        vendor_effective_date: proof,
      },
      ctx,
    );
  });
  return renderTable({ id: "events", title: "เหตุการณ์ราคา", keys, rows, vendor }, ctx);
}

export function renderEventsView(state, ctx) {
  const db = state.catalog;
  const filters = state.filters;
  const extra = ["model_id", "component", "event"]
    .map((k) =>
      renderSelect(k, "ทุก" + FIELD_NAMES[k], db.events.map((e) => e[k]), {
        filters,
        vendors: db.vendors,
      }),
    )
    .join("");
  const bar = renderFilterBar(extra, true, { filters, vendors: db.vendors });
  const body = renderIsolated(
    "เหตุการณ์ราคา",
    () =>
      renderEventsTable(
        db.events.filter((e) =>
          matchesFilters(e, ["vendor", "model_id", "component", "event"], "detected_at", filters),
        ),
        undefined,
        ctx,
      ),
    { onError: ctx.onError },
  );
  return { bodyHtml: bar + body };
}
