import { esc, formatThaiDate } from "../format.js";

const eventLabels = {
  added: "พบรายการราคาใหม่",
  removed: "รายการราคาหายไป",
  restored: "พบรายการราคาอีกครั้ง",
  scheduled: "ประกาศล่วงหน้า",
  increase: "ราคาปรับขึ้น",
  decrease: "ราคาปรับลง",
};

function bar(value, max, tone) {
  return `<svg class="insight-track" viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden="true">
    <rect width="100" height="8" fill="var(--chart-grid)"/>
    <rect width="${100 * value / Math.max(1, max)}" height="8" fill="var(--chart-${tone})"/>
  </svg>`;
}

export function renderHistoryInsights(catalog, ctx) {
  const rounds = new Map();
  const samples = new Map();
  for (const run of [...catalog.runs].sort((a, b) => a.started.localeCompare(b.started))) {
    if (!rounds.has(run.run_id)) rounds.set(run.run_id, []);
    rounds.get(run.run_id).push(run);
    if (run.status === "success") {
      if (!samples.has(run.vendor)) samples.set(run.vendor, []);
      samples.get(run.vendor).push(run.models);
    }
  }
  if (!rounds.size) return "";

  const vendors = [...samples].sort((a, b) => b[1].at(-1) - a[1].at(-1));
  const maxModels = vendors[0]?.[1].at(-1) || 1;
  const modelRows = vendors.map(([vendor, counts]) => {
    const value = counts.at(-1);
    const delta = value - counts.at(-2);
    const change = counts.length === 1 ? "ครั้งแรก" : delta > 0 ? `+${delta}` : String(delta);
    return `<li><span>${esc(ctx.vendorName(vendor))}</span>${bar(value, maxModels, "line")}
      <b>${value}</b><small aria-label="ผลต่าง">${change}</small></li>`;
  }).join("");

  const counts = new Map(Object.keys(eventLabels).map(key => [key, 0]));
  for (const { event } of catalog.events) {
    if (counts.has(event)) counts.set(event, counts.get(event) + 1);
  }
  const maxEvents = Math.max(...counts.values());
  const eventRows = [...counts].map(([key, value]) =>
    `<li><span>${eventLabels[key]}</span>${bar(value, maxEvents, key)}<b>${value.toLocaleString()}</b></li>`
  ).join("");

  const totals = [...rounds.values()].reverse().map(runs => {
    const successes = runs.filter(run => run.status === "success");
    const total = successes.reduce((sum, run) => sum + run.models, 0);
    const errors = runs.reduce((sum, run) => sum + run.errors, 0);
    return { runs, successful: successes.length, total, errors };
  });
  const peak = totals.reduce((max, round) => Math.max(max, round.total), 1);
  const history = totals.map(({ runs, successful, total, errors }) => `<li>
    <div><strong>${esc(formatThaiDate(runs[0].started))}</strong>
    <span>${runs.map(run => esc(ctx.vendorName(run.vendor))).join(", ")}</span></div>
    ${bar(total, peak, "line")}<b>${successful ? total : "—"}</b>
    <small>สำเร็จ ${successful}/${runs.length} ค่าย · ข้อผิดพลาด ${errors}</small></li>`).join("");

  return `<section class="panel history-insights" aria-label="ข้อมูลจากประวัติการเก็บ">
    <div class="insight-panels">
      <section><h2>จำนวนโมเดลรายค่าย</h2>
        <p>รอบสำเร็จล่าสุดของแต่ละค่าย · ผลต่างเทียบรอบสำเร็จก่อนหน้า</p>
        <ul class="insight-bars model-bars">${modelRows}</ul>
        ${vendors.length ? "" : "<p>ยังไม่มีรอบที่เก็บสำเร็จ</p>"}</section>
      <section><h2>เหตุการณ์ราคาสะสม</h2>
        <p>จำนวนเหตุการณ์แยกตามประเภท รวมการพบราคาครั้งแรก</p>
        <ul class="insight-bars">${eventRows}</ul></section>
    </div>
    <details><summary>ประวัติการเก็บข้อมูล · ${rounds.size} รอบ</summary>
      <p>จำนวนโมเดลจากค่ายที่เก็บสำเร็จในแต่ละรอบ เรียงจากรอบล่าสุด</p>
      <ol class="insight-history">${history}</ol></details></section>`;
}
