import { renderPriceComparisonChart } from "./chart.js";
import {
  esc, formatConditionText, formatSeriesLabel, formatShutdownDate, formatTier, formatUnit,
  formatUsd, renderEvidenceLink,
} from "../format.js";

const PRICE_COMPONENTS = [
  ["input", "Input", ["input"]],
  ["output", "Output", ["output"]],
  ["cache", "Cache", ["cache_read", "cache_write"]],
  ["other", "อื่น ๆ", []],
];

function priceCategory(component) {
  return PRICE_COMPONENTS.find(([, , components]) => components.includes(component))?.[0] ?? "other";
}

function comparisonGroups(series, axis) {
  const groups = new Map();
  for (const item of series) {
    const condition = { ...item.condition };
    const tier = axis === "tier" ? null : item.service_tier;
    const prompt = condition.prompt_tokens;
    if (axis === "prompt") delete condition.prompt_tokens;
    const key = JSON.stringify([
      item.component, tier, item.unit, item.region,
      Object.entries(condition).sort(([a], [b]) => a.localeCompare(b)),
    ]);
    if (!groups.has(key)) groups.set(key, { ...item, key, service_tier: tier, condition, prices: [] });
    groups.get(key).prices.push({
      ...item,
      seriesLabel: axis === "tier" ? formatTier(item.service_tier) || "ไม่ระบุระดับบริการ" :
        prompt == null ? "ไม่ระบุช่วง prompt" : formatConditionText({ prompt_tokens: prompt }),
    });
  }
  return [...groups.values()];
}

function renderDailyPrices(series, days, domains) {
  const headers = series.map((item) => `<th scope="col">${esc(item.seriesLabel)}</th>`).join("");
  const rows = [...days].reverse().map((day) => {
    const prices = series.map((item) => {
      const price = item.days[day];
      return `<td>${price ? renderEvidenceLink(formatUsd(price.amount_usd), price.evidence, domains) : "—"}</td>`;
    }).join("");
    return `<tr><th scope="row">${esc(formatShutdownDate(day))}</th>${prices}</tr>`;
  }).join("");
  return `<div class="grid"><table aria-label="ราคาตามวันตรวจ"><thead><tr><th scope="col">วันที่ตรวจ (ไทย)</th>${headers}</tr></thead><tbody>${rows}</tbody></table></div>`;
}

function summarizePrices(prices, days, unit) {
  const day = days.at(-1);
  if (!day) return "";
  const latest = prices.filter(item => item.days[day]).sort((a, b) =>
    Number(a.days[day].amount_usd) - Number(b.days[day].amount_usd));
  const first = latest[0], last = latest.at(-1);
  const quote = item => `${formatUsd(item.days[day].amount_usd)} (${item.seriesLabel})`;
  const low = Number(first.days[day].amount_usd), high = Number(last.days[day].amount_usd);
  const range = latest.length === 1 ? quote(first) : low === high
    ? `${latest.length} เงื่อนไขราคาเท่ากันที่ ${formatUsd(low)}`
    : `ต่ำสุด ${quote(first)} · สูงสุด ${quote(last)} · ส่วนต่าง ${formatUsd(high - low)}`;
  const changes = [];
  let comparable = 0;
  for (const item of prices) {
    const observations = Object.entries(item.days).sort(([a], [b]) => a.localeCompare(b));
    if (observations.length > 1) comparable++;
    for (let i = 1; i < observations.length; i++) {
      const [at, current] = observations[i];
      const previous = observations[i - 1][1];
      if (Number(previous.amount_usd) !== Number(current.amount_usd)) {
        changes.push({ at, label: item.seriesLabel, previous, current });
      }
    }
  }
  changes.sort((a, b) => b.at.localeCompare(a.at));
  const change = changes[0];
  const trend = change
    ? `พบการเปลี่ยนราคา ${changes.length} ครั้ง · ล่าสุดที่ตรวจพบ ${formatShutdownDate(change.at)} · ${change.label} จาก ${formatUsd(change.previous.amount_usd)} เป็น ${formatUsd(change.current.amount_usd)}`
    : comparable ? `ตรวจซ้ำได้ ${comparable} เงื่อนไข ราคาคงเดิมในวันที่ตรวจ` : "ยังไม่มีเงื่อนไขที่มีราคาสองวันให้เทียบ";
  return `<p><strong>${esc(formatShutdownDate(day))} · ${esc(formatUnit(unit))}</strong><br>${esc(range)}<br>${esc(trend)}</p>`;
}

export function renderModelPriceHistory(history, filters, domains) {
  const title = "เปรียบเทียบราคาตามวันตรวจ";
  const message = history?.error
    ? "อ่านประวัติราคาไม่สำเร็จ"
    : history ? "ยังไม่มีราคาจากรอบตรวจที่บันทึกไว้" : "กำลังอ่านประวัติราคา…";
  const series = history?.series ?? [];
  if (!series.length) return `<section class="panel pad"><h2>${title}</h2><p>${message}</p></section>`;

  const categories = PRICE_COMPONENTS.filter(([key]) => series.some((item) => priceCategory(item.component) === key));
  const category = categories.some(([key]) => key === filters.historyComponent)
    ? filters.historyComponent : categories[0][0];
  const subset = series.filter((item) => priceCategory(item.component) === category);
  const byPrompt = comparisonGroups(subset, "prompt");
  const byTier = comparisonGroups(subset, "tier");
  const defaultAxis = !byPrompt.some(g => g.prices.length > 1) && byTier.some(g => g.prices.length > 1) ? "tier" : "prompt";
  const axis = filters.historyAxis || defaultAxis;
  const groups = axis === "tier" ? byTier : byPrompt;
  const group = groups.find((item) => item.key === filters.historyGroup) ??
    groups.find((item) => item.service_tier === "standard" && item.unit === "per_1m_tokens" && item.prices.length > 1) ??
    groups.find(item => item.prices.length > 1) ?? groups[0];
  const prices = [...group.prices].sort((a, b) => a.seriesLabel.localeCompare(b.seriesLabel));
  const days = [...new Set(prices.flatMap((item) => Object.keys(item.days)))].sort();
  const changed = prices.some((item) =>
    new Set(Object.values(item.days).map((price) => Number(price.amount_usd))).size > 1,
  );
  const components = categories.map(([key, label]) =>
    `<option value="${key}"${key === category ? " selected" : ""}>${label}</option>`,
  ).join("");
  const compare = groups.map((item) =>
    `<option value="${esc(item.key)}"${item === group ? " selected" : ""}>${esc(formatSeriesLabel(item))}</option>`,
  ).join("");
  const content = changed ? renderPriceComparisonChart(prices, days, { unit: group.unit }) : renderDailyPrices(prices, days, domains);
  return `<section class="panel pad"><div class="split"><h2>${title}</h2>
    <div class="filters" aria-label="ตัวเลือกเปรียบเทียบราคา">
    <select data-filter="historyComponent" aria-label="ส่วนประกอบราคา">${components}</select>
    <select data-filter="historyAxis" aria-label="เปรียบเทียบตาม">
      <option value="prompt"${axis === "prompt" ? " selected" : ""}>เทียบช่วง prompt</option>
      <option value="tier"${axis === "tier" ? " selected" : ""}>เทียบระดับบริการ</option></select>
    <select data-filter="historyGroup" aria-label="ชุดราคาและเงื่อนไข">${compare}</select></div></div>
    ${summarizePrices(prices, days, group.unit)}${content}</section>`;
}
