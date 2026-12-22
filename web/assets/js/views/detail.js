import { renderIsolated } from "../components/boundary.js";
import { buildRow, cell, deprecationCell, fieldCell } from "../components/cells.js";
import { renderModelPriceHistory } from "../components/price-history.js";
import { renderTable } from "../components/table.js";
import { DEPRECATION_FIELDS, FIELD_DESCRIPTIONS, FIELD_NAMES } from "../constants.js";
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
  renderModelIdentity,
  resolveCatalogPage,
  tag,
} from "../format.js";
import { resolveReferenceDay } from "../schema.js";
import { icon } from "../icons.js";
import { renderEventsTable } from "./events.js";

function renderMetaRibbon(model, ctx) {
  const allowed = ctx.domainsOf(model.vendor);
  const facts = [];
  if (model.context_window?.status === "ok" && model.context_window.value != null) {
    facts.push(`Context ${model.context_window.approximate ? "≈ " : ""}${money(model.context_window.value)}`);
  }
  if (model.max_output_tokens?.status === "ok") {
    if (model.max_output_tokens.value != null) {
      facts.push(`Max output ${money(model.max_output_tokens.value)}`);
    } else if (model.max_output_tokens.raw) {
      facts.push(`Max output: ${model.max_output_tokens.raw}`);
    }
  }
  if (model.knowledge_cutoff?.status === "ok" && model.knowledge_cutoff.values?.length) {
    facts.push(`Cutoff ${model.knowledge_cutoff.values.map((v) => v.value).join(" · ")}`);
  }

  return (
    `<div class="model-meta-ribbon" aria-label="สรุปข้อมูลรุ่น">` +
    renderModelIdentity(model, "model_id", allowed, {
      includeDetail: false,
      showMissingNote: true,
      codeWrap: true,
    }) +
    `<span>${esc(ctx.vendorName(model.vendor))}</span>` +
    (model.category ? `<span>${esc(model.category)}</span>` : "") +
    tag(model.lifecycle || "unknown") +
    tag(model.validation?.result || "pass") +
    facts.map((fact) => `<span class="muted">${esc(fact)}</span>`).join("") +
    `</div>`
  );
}

const BACK_LINKS = Object.freeze({
  home: ["home", "ภาพรวม"],
  models: ["models", "ตารางโมเดล"],
  events: ["events", "ประวัติราคา"],
  changes: ["changes", "การเปลี่ยนแปลง"],
});

export function renderDetailView(state, ctx) {
  const db = state.catalog;
  const m = db.models.find((item) => refKey(item) === state.params);
  const [backHash, backLabel] = BACK_LINKS[state.detailBack] || BACK_LINKS.models;
  const eyebrowHtml = `<a href="#${backHash}">${icon("arrow-left", { size: 14 })}<span>${esc(backLabel)}</span></a>`;
  if (!m) {
    return {
      eyebrowHtml,
      bodyHtml: `<section class="panel pad"><p>ไม่พบโมเดลนี้ในข้อมูลล่าสุด</p></section>`,
    };
  }
  const allowed = ctx.domainsOf(m.vendor);
  const catalogPage = ctx.catalogPageOf ? resolveCatalogPage(ctx.catalogPageOf(m.vendor), allowed) : null;
  const titleHtml = renderModelIdentity(m, "display_name", allowed, {
    includeDetail: false,
    showMissingNote: true,
    catalogPage,
  });
  const ribbonHtml = renderMetaRibbon(m, ctx);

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
      ].map((k) => [k, FIELD_NAMES[k], fieldCell(m, k, allowed)]);

      if (DEPRECATION_FIELDS.some((k) => m[k])) {
        const depCtx = { vendor: m.vendor, modelsByKey: ctx.modelsByKey };
        for (const key of DEPRECATION_FIELDS) {
          entries.push([
            key,
            FIELD_NAMES[key],
            deprecationCell(key, m[key], m.provenance?.[key], allowed, depCtx),
          ]);
        }
      }
      if (m.reasoning?.status === "ok") {
        if (m.reasoning.control) {
          entries.push([
            "reasoning",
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
            "reasoning",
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
            "reasoning",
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
            "reasoning",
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
            "reasoning",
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
        entries.push(["reason", "V-13", cell("missing_pair")]);
      }
      if (m.max_output_tokens_default != null) {
        entries.push([
          "max_output_tokens_default",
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
            field,
            `${FIELD_NAMES[field]} · ${mode}`,
            cell(
              value,
              m.provenance?.[field + "_by_mode." + mode] || m.provenance?.[field],
              money(value),
            ),
          ]);
        }
        for (const [mode, choices] of Object.entries(m[field]?.mode_conflicts || {})) {
          for (const choice of choices) {
            entries.push([
              field,
              `${FIELD_NAMES[field]} · ${mode} · ข้อมูลขัดกัน`,
              cell(choice.value, choice.evidence, money(choice.value)),
            ]);
          }
        }
      }
      for (const k of ["context_window", "max_input_tokens", "max_output_tokens", "reasoning"]) {
        for (const c of m[k]?.choices || []) {
          const formatted = formatFieldValue(k, c.value);
          entries.push([k, FIELD_NAMES[k] + " · หลักฐาน", cell(formatted, c.evidence, formatted)]);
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
      const details = entries.map(([fieldKey, labelText, v]) => {
        const desc = fieldKey && FIELD_DESCRIPTIONS?.[fieldKey];
        const fieldCellObj = desc
          ? cell(
              labelText,
              null,
              labelText,
              `<span class="th-wrap"><span>${esc(labelText)}</span>` +
                `<button type="button" class="th-hint" data-tip="${esc(desc)}" aria-label="${esc(`คำอธิบาย ${labelText}: ${desc}`)}">${icon("help-circle", { size: 12 })}</button></span>`,
            )
          : cell(labelText);
        return {
          vendor: m.vendor,
          cells: {
            field: fieldCellObj,
            value: v,
            cutoff_status: cell(labelText === FIELD_NAMES.knowledge_cutoff ? cutoff.status : null),
            precision: cell(
              labelText === FIELD_NAMES.knowledge_cutoff
                ? cutoff.values?.map((x) => x.precision).join(", ")
                : null,
            ),
            kind: cell(
              labelText === FIELD_NAMES.knowledge_cutoff
                ? cutoff.values?.map((x) => x.kind).join(", ")
                : null,
            ),
            reason:
              labelText === FIELD_NAMES.knowledge_cutoff
                ? { ...cell(m.cutoff_reason), sources: audits.map((s) => s.proof) }
                : cell(labelText === "V-13" ? m.price_reason : null),
          },
        };
      });
      const checks = audits
        .map((s) =>
          renderEvidenceLink(s.reason ? `${s.source} · ${s.reason}` : s.source, s.proof, allowed),
        )
        .join("<br>");
      const notice = m.validation?.messages?.length
        ? `<div class="notice">${icon("alert-triangle", { size: 15 })}<span>${esc(explainValidation(m.validation.messages))}</span></div>`
        : "";
      const auditBar =
        checks && m.category === "text"
          ? `<div class="panel pad">${icon("shield-check", { size: 15 })} เอกสารที่ตรวจสำหรับ Knowledge cutoff · ${checks}</div>`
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
      const day = resolveReferenceDay(db, ctx.nowMs);
      const allPrices = m.prices.flatMap((p) => [p, ...(p.choices || [])])
        .filter((p) => !p.effective_from || p.effective_from <= day);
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

  const modelEvents = db.events.filter((e) => refKey(e) === state.params);
  const scheduled = modelEvents.filter((e) => e.event === "scheduled");
  const actual = modelEvents.filter((e) => e.event !== "scheduled");
  const history = renderModelPriceHistory(ctx.priceHistory, state.filters, ctx.domainsOf(m.vendor));
  const schedulesHtml = scheduled.length
    ? renderIsolated(
        "ประกาศราคาล่วงหน้า",
        () => renderEventsTable(scheduled, m.vendor, ctx, {
          id: "scheduled-prices", title: "ประกาศราคาล่วงหน้า",
        }),
        { onError: ctx.onError },
      )
    : "";
  const eventsHtml = renderIsolated(
    "เหตุการณ์ราคา",
    () => renderEventsTable(actual, m.vendor, ctx),
    { onError: ctx.onError },
  );

  return {
    titleHtml,
    eyebrowHtml,
    bodyHtml: ribbonHtml + specsHtml + pricesHtml + history + schedulesHtml + eventsHtml,
  };
}
