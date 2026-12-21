import { renderIsolated } from "../components/boundary.js";
import { buildRow, cell, deprecationCell, fieldCell } from "../components/cells.js";
import { renderPriceChart } from "../components/chart.js";
import { renderTable } from "../components/table.js";
import { DEPRECATION_FIELDS, FIELD_NAMES } from "../constants.js";
import {
  esc,
  explainValidation,
  money,
  muted,
  refKey,
  renderEvidenceLink,
  txt,
} from "../format.js";
import { renderEventsTable } from "./events.js";

export function renderDetailView(state, ctx) {
  const db = state.catalog;
  const m = db.models.find((item) => refKey(item) === state.params);
  if (!m) {
    return {
      eyebrowHtml: '<a href="#models">← ตารางโมเดล</a>',
      bodyHtml: "<p>ไม่พบโมเดลนี้ในข้อมูลล่าสุด</p>",
    };
  }
  const allowed = ctx.domainsOf(m.vendor);
  const titleHtml = renderEvidenceLink(m.display_name, m.provenance?.display_name, allowed);
  const eyebrowHtml = '<a href="#models">← ตารางโมเดล</a>';

  const specsHtml = renderIsolated(
    "ข้อมูลโมเดล",
    () => {
      const entries = [
        "model_id",
        "display_name",
        "aliases",
        "category",
        "lifecycle",
        "context_window",
        "max_input_tokens",
        "max_output_tokens",
        "knowledge_cutoff",
        "reasoning",
      ].map((k) => [FIELD_NAMES[k], fieldCell(m, k, allowed)]);

      if (DEPRECATION_FIELDS.some((k) => m[k])) {
        for (const key of DEPRECATION_FIELDS) {
          entries.push([
            FIELD_NAMES[key],
            deprecationCell(key, m[key], m.provenance?.[key], allowed),
          ]);
        }
      }
      if (m.reasoning?.status === "ok") {
        entries.push(["Thinking control", cell(m.reasoning.control, m.provenance?.reasoning)]);
      }
      if (m.reasoning?.always_on) {
        entries.push(["Thinking", cell("always_on", m.provenance?.["reasoning.always_on"] || m.provenance?.reasoning)]);
      }
      if (m.price_reason) {
        entries.push(["V-13", cell("missing_pair")]);
      }
      if (m.reasoning?.budget_range) {
        entries.push(["Thinking budget", cell(txt(m.reasoning.budget_range), m.provenance?.reasoning)]);
      }
      for (const [mode, v] of Object.entries(m.max_output_tokens_by_mode || {})) {
        entries.push([
          mode,
          cell(
            v,
            m.provenance?.["max_output_tokens_by_mode." + mode] || m.provenance?.max_output_tokens,
            money(v),
          ),
        ]);
      }
      for (const k of ["context_window", "max_input_tokens", "max_output_tokens", "reasoning"]) {
        for (const c of m[k]?.choices || []) {
          entries.push([FIELD_NAMES[k] + " · หลักฐาน", cell(txt(c.value), c.evidence)]);
        }
      }
      const cutoff = m.knowledge_cutoff || {};
      const audits = (m.cutoff_checks || []).map((s) => ({
        source: s.source,
        reason: s.reason,
        proof: s.evidence || {
          source_url: s.url,
          raw_sha256: s.sha,
          fetched_at: s.fetched_at,
          locator: s.locator,
        },
      }));
      const details = entries.map(([k, v]) => ({
        vendor: m.vendor,
        cells: {
          field: cell(k),
          value: v,
          cutoff_status: cell(k === FIELD_NAMES.knowledge_cutoff ? cutoff.status : null),
          precision: cell(
            k === FIELD_NAMES.knowledge_cutoff
              ? cutoff.values?.map((x) => x.precision).join(", ")
              : null,
          ),
          kind: cell(
            k === FIELD_NAMES.knowledge_cutoff
              ? cutoff.values?.map((x) => x.kind).join(", ")
              : null,
          ),
          reason:
            k === FIELD_NAMES.knowledge_cutoff
              ? { ...cell(m.cutoff_reason), sources: audits.map((s) => s.proof) }
              : cell(k === "V-13" ? m.price_reason : null),
        },
      }));
      const checks = audits
        .map((s) =>
          renderEvidenceLink(s.reason ? `${s.source} · ${s.reason}` : s.source, s.proof, allowed),
        )
        .join("<br>");
      const notice = m.validation?.messages?.length
        ? `<div class="notice">${esc(explainValidation(m.validation.messages))}</div>`
        : "";
      const auditBar =
        checks && m.category === "text"
          ? `<div class="panel pad">เอกสารที่ตรวจสำหรับ Knowledge cutoff · ${checks}</div>`
          : "";
      return (
        notice +
        auditBar +
        renderTable(
          {
            id: "detail",
            title: "ข้อมูลโมเดล",
            keys: ["field", "value", "cutoff_status", "precision", "kind", "reason"],
            rows: details,
            vendor: m.vendor,
          },
          ctx,
        )
      );
    },
    { onError: ctx.onError },
  );

  const pkeys = [
    "component",
    "service_tier",
    "amount_usd",
    "unit",
    "condition",
    "region",
    "effective_from",
    "effective_to",
    "raw_label",
    "raw_unit",
    "raw_value",
    "free_tier",
    "status",
  ];
  const pricesHtml = renderIsolated(
    "ราคาและเงื่อนไข",
    () => {
      const prices = m.prices
        .flatMap((p) => [p, ...(p.choices || [])])
        .map((p) => {
          const r = buildRow(
            { ...p, vendor: m.vendor },
            pkeys,
            Object.fromEntries(pkeys.filter((k) => k !== "status").map((k) => [k, p.evidence])),
            ctx,
          );
          if (p.status !== "ok") r.cells.amount_usd = cell(p.status, null, null, muted(p.status));
          return r;
        });
      return renderTable(
        { id: "prices", title: "ราคาและเงื่อนไข", keys: pkeys, rows: prices, vendor: m.vendor },
        ctx,
      );
    },
    { onError: ctx.onError },
  );

  const modelEvents = () => db.events.filter((e) => refKey(e) === state.params);
  const chartHtml = renderIsolated(
    "ประวัติราคา (USD)",
    () => renderPriceChart(modelEvents(), { filters: state.filters, vendors: db.vendors }),
    { onError: ctx.onError },
  );
  const eventsHtml = renderIsolated(
    "เหตุการณ์ราคา",
    () => renderEventsTable(modelEvents(), m.vendor, ctx),
    { onError: ctx.onError },
  );

  return {
    titleHtml,
    eyebrowHtml,
    bodyHtml: specsHtml + pricesHtml + chartHtml + eventsHtml,
  };
}
