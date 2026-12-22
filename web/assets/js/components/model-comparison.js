import { renderPriceComparisonChart } from "./chart.js";
import {
  detailsLink,
  esc,
  formatSeriesLabel,
  formatThaiDate,
  formatUsd,
  renderEvidenceAction,
  renderModelPageText,
  resolveModelPage,
} from "../format.js";

function renderComparisonHeader(ref, ctx) {
  const model = ctx?.modelsByKey?.get(ref);
  if (!model) return esc(ref);
  const domains = ctx.domainsOf ? ctx.domainsOf(model.vendor) : [];
  const actions = [detailsLink(model)];
  const evHtml = renderEvidenceAction(model.provenance?.model_id, domains, {
    labelText: "หลักฐาน",
    subject: ref,
  });
  if (evHtml) actions.push(evHtml);
  if (!resolveModelPage(model.model_page, domains)) {
    actions.push('<span class="no-model-page">ยังไม่พบหน้าเฉพาะรุ่น</span>');
  }
  return (
    `<span class="identity-cell">${renderModelPageText(ref, model, domains)}` +
    `<span class="identity-actions">${actions.join("")}</span></span>`
  );
}

export function renderModelComparison(histories, refs, runs, filters, ctx = null) {
  if (!histories) return "<p>กำลังอ่านราคาของโมเดลที่เลือก…</p>";
  if (histories.error) return "<p>อ่านประวัติราคาของโมเดลที่เลือกไม่สำเร็จ</p>";
  const indexes = histories.map(history => new Map(history.series.map(item => [item.key, item])));
  const vendors = new Set(refs.map(ref => ref.split("/")[0]));
  const labels = new Map();
  for (const run of [...runs].sort((a, b) => a.started.localeCompare(b.started))) {
    if (vendors.has(run.vendor) && !labels.has(run.run_id)) labels.set(run.run_id, formatThaiDate(run.started));
  }
  const groups = [];
  for (const item of indexes[0].values()) {
    const matches = indexes.map(index => index.get(item.key));
    if (matches.some(match => !match)) continue;
    const overlap = Object.keys(item.rounds).filter(id => labels.has(id) && matches.every(match => Object.hasOwn(match.rounds, id)));
    groups.push({ item, matches, overlap: overlap.length });
  }
  if (!groups.length) return "<p>ไม่มีรายการที่ส่วนประกอบราคา หน่วย ระดับบริการ ภูมิภาค และเงื่อนไขตรงกันครบทุกโมเดล</p>";
  const standardInput = item => item.component === "input" && item.service_tier === "standard";
  groups.sort((a, b) => b.overlap - a.overlap || Number(standardInput(b.item)) - Number(standardInput(a.item)) ||
    formatSeriesLabel(a.item).localeCompare(formatSeriesLabel(b.item)));
  const group = groups.find(g => g.item.key === filters.comparisonKey) || groups[0];
  const options = groups.map(g => `<option value="${esc(g.item.key)}"${g === group ? " selected" : ""}>${esc(formatSeriesLabel(g.item))} · เทียบได้ ${g.overlap} รอบ</option>`).join("");
  const selector = `<label>รายการราคาที่ตรงกัน <select data-filter="comparisonKey">${options}</select></label>`;
  if (!group.overlap) return selector + "<p>พบเงื่อนไขนี้ในทุกโมเดล แต่ยังไม่มีรอบที่ตรวจพบราคาพร้อมกันครบทุกโมเดล</p>";

  const ids = [...labels.keys()];
  const lines = group.matches.map((item, i) => ({
    seriesLabel: refs[i],
    days: Object.fromEntries(Object.entries(item.rounds).map(([id, amount]) => [id, { amount_usd: amount }])),
  }));
  const gapLine = { seriesLabel: "ส่วนต่างสูงสุด–ต่ำสุด", days: {} };
  let latest, previous;
  const rows = ids.map(id => {
    const amounts = group.matches.map(item => item.rounds[id]);
    const complete = amounts.every(amount => amount != null);
    let gap = "—";
    if (complete) {
      const values = amounts.map(Number);
      const min = Math.min(...values);
      const spread = Math.max(...values) - min;
      previous = latest;
      latest = { id, spread, min, cheapest: refs.filter((_, i) => values[i] === min) };
      gap = formatUsd(spread);
      gapLine.days[id] = { amount_usd: spread };
    }
    return `<tr><th scope="row">${esc(labels.get(id))}</th>${amounts.map(a => `<td>${esc(formatUsd(a))}</td>`).join("")}<td>${gap}</td></tr>`;
  }).reverse().join("");
  const delta = previous ? latest.spread - previous.spread : null;
  const trend = delta == null ? "มีรอบที่เทียบได้หนึ่งรอบ" :
    Math.abs(delta) < Number.EPSILON * Math.max(1, latest.spread, previous.spread) ? "ส่วนต่างคงเดิมจากรอบที่เทียบได้ก่อนหน้า" :
    `ส่วนต่าง${delta > 0 ? "กว้างขึ้น" : "แคบลง"} ${formatUsd(Math.abs(delta))} จากรอบที่เทียบได้ก่อนหน้า`;
  const summary = `<p><strong>รอบล่าสุดที่เทียบได้ · ${esc(labels.get(latest.id))}</strong><br>
    ราคาต่ำสุด ${esc(formatUsd(latest.min))} · ${esc(latest.cheapest.join(", "))}<br>
    ส่วนต่างสูงสุด–ต่ำสุด ${esc(formatUsd(latest.spread))} · ${esc(trend)}</p>`;
  const spreadView = filters.comparisonView === "spread";
  const viewPicker = `<label>แสดงกราฟ <select data-filter="comparisonView">
    <option value="prices">ราคาของแต่ละโมเดล</option>
    <option value="spread"${spreadView ? " selected" : ""}>ส่วนต่างสูงสุด–ต่ำสุด</option></select></label>`;
  return `<div class="filters">${selector}${viewPicker}</div>` + summary +
    renderPriceComparisonChart(spreadView ? [gapLine] : lines, ids, {
      unit: group.item.unit, roundLabels: labels, spread: spreadView,
    }) +
    `<details><summary>ราคาและส่วนต่างรายรอบ · เทียบได้ครบ ${group.overlap} รอบ</summary>
    <div class="grid"><table aria-label="ราคาเทียบรายรอบ"><thead><tr><th scope="col">เวลาเริ่มตรวจ (ไทย)</th>
    ${refs.map(ref => `<th scope="col">${renderComparisonHeader(ref, ctx)}</th>`).join("")}<th scope="col">ส่วนต่างสูงสุด–ต่ำสุด</th>
    </tr></thead><tbody>${rows}</tbody></table></div></details>`;
}
