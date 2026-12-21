import { renderIsolated } from "../components/boundary.js";
import { buildRow } from "../components/cells.js";
import { matchesFilters, renderFilterBar, renderSelect } from "../components/filters.js";
import { renderTable } from "../components/table.js";

export function renderRunsView(state, ctx) {
  const db = state.catalog;
  const filters = state.filters;
  const keys = [
    "run_id",
    "vendor",
    "status",
    "started",
    "finished",
    "trigger",
    "models",
    "warnings",
    "errors",
    "model_errors",
    "source_errors",
  ];
  const sourceKeys = [
    "run_id",
    "vendor",
    "source",
    "model_ids",
    "status",
    "fetched_at",
    "seconds",
    "error",
    "redacted",
    "url",
    "redirect_to",
  ];
  const runs = db.runs.filter((r) => matchesFilters(r, ["vendor", "run_id"], "started", filters));
  const ids = new Set(runs.map((r) => `${r.run_id}/${r.vendor}`));

  const bar = renderFilterBar(
    renderSelect("run_id", "ทุกรอบ", db.runs.map((r) => r.run_id), { filters, vendors: db.vendors }),
    true,
    { filters, vendors: db.directory ?? db.vendors },
  );

  const runsHtml = renderIsolated(
    "ประวัติการทำงาน",
    () =>
      renderTable(
        { id: "runs", title: "ประวัติการทำงาน", keys, rows: runs.map((r) => buildRow(r, keys, {}, ctx)) },
        ctx,
      ),
    { onError: ctx.onError },
  );

  const sourcesHtml = renderIsolated(
    "ผลรายแหล่งข้อมูล",
    () => {
      const rows = db.sources
        .filter((r) => ids.has(`${r.run_id}/${r.vendor}`))
        .map((r) =>
          buildRow(
            r,
            sourceKeys,
            {
              url: r.sha && r.fetched_at ? {
                source_url: r.url,
                raw_sha256: r.sha,
                fetched_at: r.fetched_at,
              } : null,
            },
            ctx,
          ),
        );
      return renderTable({ id: "sources", title: "ผลรายแหล่งข้อมูล", keys: sourceKeys, rows }, ctx);
    },
    { onError: ctx.onError },
  );

  return { bodyHtml: bar + runsHtml + sourcesHtml };
}
