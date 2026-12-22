import { renderIsolated } from "../components/boundary.js";
import { buildRow, cell } from "../components/cells.js";
import { renderEventsTimelineChart } from "../components/chart.js";
import { matchesFilters, renderFilterBar, renderSelect } from "../components/filters.js";
import { renderTable } from "../components/table.js";
import { FIELD_NAMES } from "../constants.js";
import { esc, normalizeEvidenceList, renderEvidenceLink } from "../format.js";

function renderEventsKpi(events) {
  const models = new Set();
  const vendors = new Set();
  let inc = 0;
  let dec = 0;
  let sched = 0;
  let rem = 0;
  let added = 0;
  let maxUp = null;
  let maxDown = null;

  for (const e of events) {
    if (e.model_id) models.add(`${e.vendor}/${e.model_id}`);
    if (e.vendor) vendors.add(e.vendor);
    const pct = Number(e.change_pct);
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
    }
  }

  return (
    `<section class="kpi-strip" aria-label="สรุปเหตุการณ์ราคา">` +
    `<div class="kpi-cell"><span class="kpi-label">เหตุการณ์ทั้งหมด</span>` +
    `<strong class="kpi-value">${events.length.toLocaleString()}</strong>` +
    `<span class="kpi-sub">${models.size.toLocaleString()} โมเดล · ${vendors.size} ผู้ให้บริการ</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">ราคาขึ้น</span>` +
    `<strong class="kpi-value${inc ? " up" : ""}">${inc.toLocaleString()}</strong>` +
    `<span class="kpi-sub">${maxUp != null ? `สูงสุด +${esc(maxUp)}%` : "ไม่มีราคาขึ้นในช่วงนี้"}</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">ราคาลง</span>` +
    `<strong class="kpi-value${dec ? " down" : ""}">${dec.toLocaleString()}</strong>` +
    `<span class="kpi-sub">${maxDown != null ? `มากสุด ${esc(maxDown)}%` : "ไม่มีราคาลงในช่วงนี้"}</span></div>` +
    `<div class="kpi-cell"><span class="kpi-label">ล่วงหน้า / หายไป</span>` +
    `<strong class="kpi-value">${(sched + rem).toLocaleString()}</strong>` +
    `<span class="kpi-sub">ล่วงหน้า ${sched} · หาย ${rem} · เพิ่มใหม่ ${added.toLocaleString()}</span></div>` +
    `</section>`
  );
}

export function renderEventsTable(events, vendor, ctx) {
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
  return renderTable({ id: "events", title: "เหตุการณ์ราคา", keys, rows, vendor }, ctx);
}

export function renderEventsView(state, ctx) {
  const db = state.catalog;
  const filters = state.filters;
  const extra = ["model_id", "component", "event"]
    .map((k) =>
      renderSelect(
        k,
        k === "model_id" ? "ทุก Model ID" : "ทุก" + FIELD_NAMES[k],
        db.events.map((e) => e[k]),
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
    () => renderEventsTimelineChart(filtered, { vendors: db.vendors }),
    { onError: ctx.onError },
  );
  const body = renderIsolated(
    "เหตุการณ์ราคา",
    () => renderEventsTable(filtered, undefined, ctx),
    { onError: ctx.onError },
  );
  return { bodyHtml: bar + kpi + chart + body };
}
