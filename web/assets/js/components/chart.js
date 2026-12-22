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

export function renderPriceChart(events, { filters = {} } = {}) {
  if (!Array.isArray(events) || !events.length) return "";
  const groups = new Map();
  for (const e of [...events].reverse()) {
    if (!e || e.event === "scheduled") continue;
    const ts = Date.parse(e.detected_at);
    if (!Number.isFinite(ts)) continue;
    const name = [
      formatComponent(e.component),
      formatTier(e.service_tier),
      formatUnit(e.unit),
      formatRegion(e.region),
      formatConditionText(e.condition, { compact: true }),
    ]
      .filter(Boolean)
      .join(" · ");
    const key = e.price_key || name;
    if (!groups.has(key)) groups.set(key, { name, values: [] });
    groups.get(key).values.push({ ...e, _ts: ts });
  }
  if (!groups.size) return "";

  const entries = [...groups].sort(([, a], [, b]) => a.name.localeCompare(b.name));
  const selected = groups.has(filters.series) ? filters.series : entries[0][0];
  const seen = new Set();
  const values = groups.get(selected).values.sort((a, b) =>
    a._ts - b._ts || Number(a.event === "observed") - Number(b.event === "observed"),
  ).filter((v) => {
    const key = JSON.stringify([v._ts, v.new_amount_usd]);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  const options = entries.map(([key, { name }]) =>
    `<option value="${esc(key)}"${key === selected ? " selected" : ""}>${esc(name)}</option>`,
  ).join("");
  const numericAmounts = values
    .filter((v) => v.new_amount_usd != null)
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
    `<select data-filter="series" aria-label="เลือกรายการราคา">${options}</select>` +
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
