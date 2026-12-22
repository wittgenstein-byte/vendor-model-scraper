import { renderIsolated } from "../components/boundary.js";
import { buildRow } from "../components/cells.js";
import { matchesFilters, renderFilterBar, renderSelect } from "../components/filters.js";
import { renderTable } from "../components/table.js";

function renderRunsKpi(runs, sources) {
  const vendors = new Set();
  let okRuns = 0;
  let issueRuns = 0;
  let totalWarnings = 0;
  let totalErrors = 0;
  let totalModels = 0;

  for (const r of runs) {
    if (r.vendor) vendors.add(r.vendor);
    if (r.status === "success") okRuns += 1;
    else if (r.status !== "running") issueRuns += 1;
    totalWarnings += Number(r.warnings) || 0;
    totalErrors += Number(r.errors) || 0;
    totalModels += Number(r.models) || 0;
  }

  let okSources = 0;
  let redactedSources = 0;
  for (const s of sources) {
    if (s.status === 200 || s.status === "200") okSources += 1;
    if (s.redacted) redactedSources += 1;
  }

  return (
    `<section class="kpi-strip" aria-label="สรุปสถานะการทำงาน">` +
    `<div class="kpi-cell"><span class="kpi-label">รอบการทำงาน</span>` +
    `<strong class="kpi-value">${runs.length.toLocaleString()}</strong>` +
    `<span class="kpi-sub">${vendors.size} ผู้ให้บริการในช่วงที่กรอง</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">รอบสำเร็จ</span>` +
    `<strong class="kpi-value">${okRuns.toLocaleString()}</strong>` +
    `<span class="kpi-sub">อ่านโมเดลรวม ${totalModels.toLocaleString()} รายการ</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">รอบผิดพลาด / คำเตือน</span>` +
    `<strong class="kpi-value">${issueRuns.toLocaleString()}</strong>` +
    `<span class="kpi-sub">คำเตือน ${totalWarnings} · ข้อผิดพลาด ${totalErrors}</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">คำขอรายแหล่ง</span>` +
    `<strong class="kpi-value">${sources.length.toLocaleString()}</strong>` +
    `<span class="kpi-sub">HTTP 200: ${okSources} · ปิดบังข้อมูล: ${redactedSources}</span></div>` +
    `</section>`
  );
}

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
  const filteredSources = db.sources.filter((r) => ids.has(`${r.run_id}/${r.vendor}`));

  const bar = renderFilterBar(
    renderSelect("run_id", "ทุกรอบ", db.runs.map((r) => r.run_id), { filters, vendors: db.vendors }),
    true,
    { filters, vendors: db.directory ?? db.vendors },
  );
  const kpi = renderRunsKpi(runs, filteredSources);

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
      const rows = filteredSources.map((r) =>
        buildRow(
          r,
          sourceKeys,
          {
            url: {
              source_url: r.url,
              fetched_at: r.fetched_at,
            },
          },
          ctx,
        ),
      );
      return renderTable({ id: "sources", title: "ผลรายแหล่งข้อมูล", keys: sourceKeys, rows }, ctx);
    },
    { onError: ctx.onError },
  );

  return { bodyHtml: bar + kpi + runsHtml + sourcesHtml };
}
