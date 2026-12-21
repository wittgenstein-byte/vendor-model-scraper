import {
  esc,
  formatComponent,
  formatConditionText,
  formatRegion,
  formatThaiDate,
  formatTier,
  formatUnit,
  money,
  toThaiYmd,
} from "../format.js";
import { renderSelect } from "./filters.js";

export function renderPriceChart(events, { filters = {}, vendors = {} } = {}) {
  if (!Array.isArray(events) || !events.length) return "";
  const groups = new Map();
  for (const e of [...events].reverse()) {
    if (!e || e.event === "scheduled") continue;
    const ts = Date.parse(e.detected_at);
    if (!Number.isFinite(ts)) continue;
    const key = [
      formatComponent(e.component),
      formatTier(e.service_tier),
      formatUnit(e.unit),
      formatRegion(e.region),
      formatConditionText(e.condition, { compact: true }),
    ]
      .filter(Boolean)
      .join(" · ");
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push({ ...e, _ts: ts });
  }
  if (!groups.size) return "";

  const keys = [...groups.keys()].sort();
  const values = groups.get(filters.series) || groups.get(keys[0]);
  const numericAmounts = values
    .map((v) => Number(v.new_amount_usd))
    .filter((n) => Number.isFinite(n));
  const start = values[0]._ts;
  const end = Math.max(values.at(-1)._ts, start + 1);
  const top = Math.max(...numericAmounts, 0.000001);

  let plot = "";
  let line = "";
  let prev;
  for (const v of values) {
    const x = 88 + ((v._ts - start) / (end - start)) * 640;
    const num = v.new_amount_usd == null ? NaN : Number(v.new_amount_usd);
    if (prev != null) line += ` H${x}`;
    if (Number.isFinite(num)) {
      const y = 145 - (num / top) * 110;
      line += prev == null ? ` M${x} ${y}` : ` V${y}`;
      plot += `<circle class="plot-point" r="5" cx="${x}" cy="${y}"><title>${esc(`${formatThaiDate(v.detected_at)} · $${v.new_amount_usd}`)}</title></circle>`;
      prev = num;
    } else {
      prev = null;
    }
  }

  return (
    `<section class="panel pad"><div class="split"><h2>ประวัติราคา (USD)</h2>` +
    renderSelect("series", "เลือกรายการราคา", keys, { filters, vendors }) +
    `</div><svg class="plot" viewBox="0 0 800 185" role="img" aria-label="กราฟประวัติราคา">` +
    `<path class="plot-axis" d="M88 15V145H740"/>` +
    `<text x="8" y="39">$${esc(money(top))}</text>` +
    `<text x="8" y="148">$0</text>` +
    `<path class="plot-line" d="${line}"/>` +
    plot +
    `<text x="88" y="169">${esc(toThaiYmd(start))}</text>` +
    `<text x="740" y="169" text-anchor="end">${esc(values.length > 1 ? toThaiYmd(end) : "พบราคาครั้งแรก")}</text>` +
    `</svg></section>`
  );
}
