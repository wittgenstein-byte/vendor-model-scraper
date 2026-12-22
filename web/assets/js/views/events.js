import { renderIsolated } from "../components/boundary.js";
import { buildRow, cell } from "../components/cells.js";
import { renderEventsTimelineChart } from "../components/chart.js";
import { renderHistoryInsights } from "../components/history-insights.js";
import { renderModelPriceHistory } from "../components/price-history.js";
import { renderModelComparison } from "../components/model-comparison.js";
import { matchesFilters, renderFilterBar, renderSelect } from "../components/filters.js";
import { renderTable } from "../components/table.js";
import { FIELD_NAMES } from "../constants.js";
import { esc, normalizeEvidenceList, renderEvidenceLink } from "../format.js";

function renderEventsKpi(events) {
  let inc = 0;
  let dec = 0;
  let sched = 0;
  let rem = 0;
  let added = 0;
  let restored = 0;
  let maxUp = null;
  let maxDown = null;

  for (const e of events) {
    const pct = e.change_pct == null ? NaN : Number(e.change_pct);
    if (e.event === "increase") {
      inc += 1;
      if (Number.isFinite(pct) && (maxUp == null || pct > maxUp)) maxUp = pct;
    } else if (e.event === "decrease") {
      dec += 1;
      if (Number.isFinite(pct) && (maxDown == null || pct < maxDown)) maxDown = pct;
    } else if (e.event === "scheduled") {
      sched += 1;
    } else if (e.event === "removed") {
      rem += 1;
    } else if (e.event === "added") {
      added += 1;
    } else if (e.event === "restored") {
      restored += 1;
    }
  }

  return (
    `<section class="kpi-strip" aria-label="สรุปเหตุการณ์ราคา">` +
    `<div class="kpi-cell"><span class="kpi-label">ราคาขึ้นหรือลงจริง</span>` +
    `<strong class="kpi-value">${(inc + dec).toLocaleString()}</strong>` +
    `<span class="kpi-sub">เฉพาะรายการที่ราคาเพิ่มขึ้นหรือลดลง</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">ราคาขึ้น</span>` +
    `<strong class="kpi-value${inc ? " up" : ""}">${inc.toLocaleString()}</strong>` +
    `<span class="kpi-sub">${maxUp != null ? `สูงสุด +${esc(maxUp)}%` : "ไม่มีราคาขึ้นในช่วงนี้"}</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">ราคาลง</span>` +
    `<strong class="kpi-value${dec ? " down" : ""}">${dec.toLocaleString()}</strong>` +
    `<span class="kpi-sub">${maxDown != null ? `มากสุด ${esc(maxDown)}%` : "ไม่มีราคาลงในช่วงนี้"}</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">เหตุการณ์ราคาอื่น ๆ</span>` +
    `<strong class="kpi-value">${(added + rem + restored + sched).toLocaleString()}</strong>` +
    `<span class="kpi-sub">เพิ่งพบ ${added.toLocaleString()} · หายไป ${rem.toLocaleString()}` +
    `<br>กลับมา ${restored.toLocaleString()} · ล่วงหน้า ${sched.toLocaleString()}</span></div>` +
    `</section>`
  );
}

export function renderEventsTable(events, vendor, ctx, { id = "events", title = "เหตุการณ์ราคา" } = {}) {
  const basisKeys = ["old_basis_evidence", "new_basis_evidence"].filter((key) =>
    events.some((event) => normalizeEvidenceList(event[key]).length),
  );
  const keys = [
    "model_id",
    "detected_at",
    "vendor",
    "event",
    "component",
    "old_amount_usd",
    "new_amount_usd",
    ...basisKeys,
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
    const row = buildRow(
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
    for (const key of basisKeys) {
      const sources = normalizeEvidenceList(e[key]);
      const names = sources.map((source) => source.locator || "หลักฐานฐานราคา");
      row.cells[key] = {
        ...cell(
          names.join(" | "),
          null,
          null,
          sources.length
            ? () =>
                sources
                  .map((source, index) =>
                    renderEvidenceLink(names[index], source, ctx.domainsOf(e.vendor)),
                  )
                  .join(" · ")
            : null,
        ),
        sources,
      };
    }
    return row;
  });
  return renderTable({ id, title, keys, rows, vendor }, ctx);
}

export function renderEventsView(state, ctx) {
  const db = state.catalog;
  const filters = state.filters;
  const extra = ["model_id", "component", "event"]
    .map((k) =>
      renderSelect(
        k,
        k === "model_id" ? "ทุก Model ID" : "ทุก" + FIELD_NAMES[k],
        [
          ...(k === "event" ? ["adjustments"] : []),
          ...db.events.filter(e => k !== "model_id" || !filters.vendor || e.vendor === filters.vendor).map(e => e[k]),
        ],
        {
          filters,
          vendors: db.vendors,
        },
      ),
    )
    .join("");
  const bar = renderFilterBar(extra, true, { filters, vendors: db.directory ?? db.vendors });
  const filtered = db.events.filter((e) =>
    matchesFilters(e, ["vendor", "model_id", "component", "event"], "detected_at", filters),
  );
  const kpi = renderEventsKpi(filtered);
  const chart = renderIsolated(
    "แนวโน้มเหตุการณ์ราคา",
    () => renderEventsTimelineChart(filtered, { vendors: db.vendors, ctx }),
    { onError: ctx.onError },
  );
  const body = renderIsolated(
    "เหตุการณ์ราคา",
    () => renderEventsTable(filtered, undefined, ctx),
    { onError: ctx.onError },
  );
  const refs = ctx.historyRefs;
  const model = ctx.modelsByKey.get(refs[0]);
  const counts = ctx.candidates?.counts || {};
  const choices = [...ctx.modelsByKey.keys()].filter(ref =>
    (!filters.vendor || ctx.modelsByKey.get(ref).vendor === filters.vendor) &&
    (!refs.length || counts[ref] > 0));
  choices.sort((a, b) => (counts[b] || 0) - (counts[a] || 0) || a.localeCompare(b));
  let prompt = "เพิ่มโมเดลเพื่อเทียบราคา";
  if (refs.length && !ctx.candidates) prompt = "กำลังตรวจรอบที่มีราคาตรงกัน…";
  else if (ctx.candidates?.error) prompt = "อ่านรายชื่อโมเดลที่เทียบได้ไม่สำเร็จ";
  else if (!choices.length) prompt = filters.vendor ? "ไม่มีโมเดลให้เพิ่มจากค่ายนี้" : "ไม่มีโมเดลอื่นที่เทียบได้";
  const picker = `<label>เพิ่มโมเดลเพื่อเทียบราคา <select data-filter="historyModel"${choices.length ? "" : " disabled"}>
    <option value="">${prompt}</option>${choices.map(ref =>
      `<option value="${esc(ref)}">${esc(ref)}${refs.length ? ` · ${counts[ref]} รอบ` : ""}</option>`).join("")}</select></label>`;
  const countNote = refs.length && choices.length
    ? "<p>จำนวนรอบที่ทุกโมเดลมีอย่างน้อยหนึ่งเงื่อนไขราคาตรงกัน นับแต่ละรอบครั้งเดียว</p>" : "";
  const chips = refs.map(ref => `<button type="button" data-action="remove-history-model" data-key="${esc(ref)}" aria-label="นำ ${esc(ref)} ออก">${esc(ref)} ×</button>`).join(" ");
  const comparison = refs.length > 1
    ? renderModelComparison(ctx.priceHistory, refs, db.runs, filters, ctx)
    : model
    ? renderModelPriceHistory(ctx.priceHistory, filters, ctx.domainsOf(model.vendor))
    : "";
  return { bodyHtml: bar + kpi + chart + renderHistoryInsights(db, ctx) +
    `<section class="panel pad"><div class="split"><h2>เปรียบเทียบราคาต่อหน่วยรายโมเดล</h2>${picker}</div>${countNote}<div class="filters">${chips}</div>${comparison}</section>` +
    body };
}
