import { renderIsolated } from "../components/boundary.js";
import { buildRow, cell, deprecationCell, fieldCell } from "../components/cells.js";
import { renderPriceChart } from "../components/chart.js";
import { renderTable } from "../components/table.js";
import { DEPRECATION_FIELDS, FIELD_NAMES } from "../constants.js";
import {
  esc,
  explainValidation,
  formatBudgetRange,
  formatFieldValue,
  formatReasoningAliases,
  formatReasoningControl,
  money,
  muted,
  normalizeEvidenceList,
  refKey,
  renderEvidenceLink,
} from "../format.js";
import { renderEventsTable } from "./events.js";

export function renderDetailView(state, ctx) {
  const db = state.catalog;
  const m = db.models.find((item) => refKey(item) === state.params);
  const eyebrowHtml = state.detailBack === "home"
    ? '<a href="#home">← ภาพรวม</a>'
    : '<a href="#models">← ตารางโมเดล</a>';
  if (!m) {
    return {
      eyebrowHtml,
      bodyHtml: "<p>ไม่พบโมเดลนี้ในข้อมูลล่าสุด</p>",
    };
  }
  const allowed = ctx.domainsOf(m.vendor);
  const titleHtml = renderEvidenceLink(m.display_name, m.provenance?.display_name, allowed);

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
        if (m.reasoning.control) {
          entries.push([
            "Thinking control",
            cell(
              m.reasoning.control,
              m.provenance?.reasoning,
              formatReasoningControl(m.reasoning.control),
            ),
          ]);
        }
        if (m.reasoning.always_on) {
          entries.push([
            "Thinking mode",
            cell(
              "always_on",
              m.provenance?.["reasoning.always_on"] || m.provenance?.reasoning,
              "เปิดตลอด (always_on)",
            ),
          ]);
        }
        if (m.reasoning.toggle_supported) {
          entries.push([
            "Thinking toggle",
            cell(
              "toggle_supported",
              m.provenance?.["reasoning.toggle_supported"] || m.provenance?.reasoning,
              "เปิด/ปิดโหมดคิดได้",
            ),
          ]);
        }
        if (
          m.reasoning.aliases &&
          typeof m.reasoning.aliases === "object" &&
          Object.keys(m.reasoning.aliases).length
        ) {
          const aliasText = formatReasoningAliases(m.reasoning.aliases);
          entries.push([
            "Thinking aliases",
            cell(
              aliasText,
              m.provenance?.["reasoning.aliases"] || m.provenance?.reasoning,
              aliasText,
            ),
          ]);
        }
        if (m.reasoning.budget_range) {
          const budgetText = formatBudgetRange(m.reasoning.budget_range);
          entries.push([
            "Thinking budget",
            cell(
              budgetText,
              m.provenance?.["reasoning.budget_range"] || m.provenance?.reasoning,
              budgetText,
            ),
          ]);
        }
      }
      if (m.price_reason) {
        entries.push(["V-13", cell("missing_pair")]);
      }
      if (m.max_output_tokens_default != null) {
        entries.push([
          FIELD_NAMES.max_output_tokens_default,
          cell(
            m.max_output_tokens_default,
            m.provenance?.max_output_tokens_default || m.provenance?.max_output_tokens,
            money(m.max_output_tokens_default),
          ),
        ]);
      }
      for (const field of ["max_input_tokens", "max_output_tokens"]) {
        for (const [mode, value] of Object.entries(m[field + "_by_mode"] || {})) {
          entries.push([
            `${FIELD_NAMES[field]} · ${mode}`,
            cell(value, m.provenance?.[field + "_by_mode." + mode] || m.provenance?.[field], money(value)),
          ]);
        }
        for (const [mode, choices] of Object.entries(m[field]?.mode_conflicts || {})) {
          for (const choice of choices) {
            entries.push([
              `${FIELD_NAMES[field]} · ${mode} · ข้อมูลขัดกัน`,
              cell(choice.value, choice.evidence, money(choice.value)),
            ]);
          }
        }
      }
      for (const k of ["context_window", "max_input_tokens", "max_output_tokens", "reasoning"]) {
        for (const c of m[k]?.choices || []) {
          const formatted = formatFieldValue(k, c.value);
          entries.push([FIELD_NAMES[k] + " · หลักฐาน", cell(formatted, c.evidence, formatted)]);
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

  const pricesHtml = renderIsolated(
    "ราคาและเงื่อนไข",
    () => {
      const allPrices = m.prices.flatMap((p) => [p, ...(p.choices || [])]);
      const hasBasis = allPrices.some((p) => normalizeEvidenceList(p?.basis_evidence).length > 0);
      const pkeys = [
        "component",
        "service_tier",
        "amount_usd",
        "unit",
        "condition",
        ...(hasBasis ? ["basis_evidence"] : []),
        "region",
        "effective_from",
        "effective_to",
        "raw_label",
        "raw_unit",
        "raw_value",
        "free_tier",
        "status",
      ];
      const prices = allPrices.map((p) => {
        const basisList = normalizeEvidenceList(p.basis_evidence);
        const r = buildRow(
          { ...p, vendor: m.vendor },
          pkeys,
          Object.fromEntries(
            pkeys
              .filter((k) => k !== "status" && k !== "basis_evidence")
              .map((k) => [k, p.evidence]),
          ),
          ctx,
        );
        if (hasBasis) {
          if (basisList.length) {
            const basisText = basisList
              .map((ev) => ev.locator || ev.source_url)
              .filter(Boolean)
              .join(" | ");
            r.cells.basis_evidence = {
              ...cell(
                basisText,
                basisList[0],
                basisText,
                () =>
                  `<div class="basis-stack">` +
                  basisList
                    .map(
                      (ev) =>
                        `<span class="basis-item">${renderEvidenceLink(
                          ev.locator || "หลักฐานฐานราคา",
                          ev,
                          allowed,
                        )}</span>`,
                    )
                    .join("") +
                  `</div>`,
              ),
              sources: basisList,
            };
          } else {
            r.cells.basis_evidence = cell(null);
          }
        }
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
    () => renderPriceChart([
      ...modelEvents(),
      ...db.price_checks.filter((price) => refKey(price) === state.params),
    ], { filters: state.filters }),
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
