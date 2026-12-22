import { DATE_FIELDS } from "../constants.js";
import {
  detailsLink,
  esc,
  formatComponent,
  formatConditionHtml,
  formatConditionText,
  formatFieldValue,
  formatReasoningSummary,
  formatRegion,
  formatShutdownDate,
  formatThaiDate,
  formatTier,
  formatUnit,
  label,
  money,
  muted,
  normalizeEvidenceList,
  refKey,
  renderEvidenceAction,
  renderEvidenceLink,
  renderModelIdentity,
  renderModelPageText,
  resolveModelPage,
  tag,
  txt,
} from "../format.js";
import { icon } from "../icons.js";

const CHANGE_TONES = Object.freeze({
  new_model: "pass",
  removed_model: "error",
  lifecycle_changed: "preview",
  field_changed: "unknown",
  price_changed: "warning",
});

function badge(tone, text) {
  return `<span class="tag ${esc(tone)}">${esc(text)}</span>`;
}

export function cell(value, e = null, display = value, html = null) {
  return { value, e, display, html };
}

export function showCell(c, allowedDomains) {
  if (!c) return "—";
  if (typeof c.html === "function") return c.html();
  if (c.html != null) return c.html;
  if (c.display == null || c.display === "") return "—";
  return renderEvidenceLink(c.display, c.e, allowedDomains);
}

export function deprecationCell(field, value, evidence, allowedDomains, ctx = null) {
  if (!value) return cell(null, null, null, muted("ไม่มีข้อมูลในรอบนี้"));
  if (value.status === "conflict") {
    const rawChoices = Array.isArray(value.choices) ? value.choices : [];
    const choices = rawChoices.map((choice) =>
      deprecationCell(field, { ...choice.value, status: "ok" }, choice.evidence, allowedDomains, ctx),
    );
    return {
      ...cell(
        choices.map((choice) => choice.value).join(" | "),
        null,
        null,
        muted(value.status) + "<br>" + choices.map((choice) => choice.html).join("<br>"),
      ),
      sources: choices.flatMap((choice) => choice.sources || [choice.e]).filter(Boolean),
    };
  }
  if (value.status !== "ok") {
    const text = label(value.status);
    return cell(
      value.status,
      evidence,
      text,
      evidence ? renderEvidenceLink(text, evidence, allowedDomains) : muted(value.status),
    );
  }
  if (field === "replacement_models") {
    const sources = Array.isArray(evidence) ? evidence : [];
    const values = Array.isArray(value.values) ? value.values : [];
    const refs = values.map((id) => {
      const annProof = sources.find((item) => item?.model_id === id)?.evidence;
      const target = ctx?.vendor && ctx?.modelsByKey
        ? ctx.modelsByKey.get(refKey({ vendor: ctx.vendor, model_id: id }))
        : null;
      if (target) {
        const actions = [];
        if (!resolveModelPage(target.model_page, allowedDomains)) {
          actions.push('<span class="no-model-page">ยังไม่พบหน้าเฉพาะรุ่น</span>');
        }
        actions.push(detailsLink(target));
        const proofHtml = renderEvidenceAction(annProof, allowedDomains, {
          labelText: "หลักฐานประกาศ",
          subject: id,
        });
        if (proofHtml) actions.push(proofHtml);
        return (
          `<span class="identity-cell">${renderModelPageText(id, target, allowedDomains)}` +
          `<span class="identity-actions">${actions.join("")}</span></span>`
        );
      }
      return renderEvidenceLink(id, annProof, allowedDomains);
    });
    return {
      ...cell(values.join(", "), null, null, refs.join("<br>")),
      sources: sources.map((item) => item?.evidence).filter(Boolean),
    };
  }
  const display = formatShutdownDate(value.value);
  return cell(value.value, evidence, display, renderEvidenceLink(display, evidence, allowedDomains));
}

export function cutoffCell(value, evidence, allowedDomains, reason, previous) {
  if (!value) return cell(null);
  let entries = [];
  if (value.status === "ok") {
    const list = Array.isArray(value.values) ? value.values : [];
    entries = list.map((item) => ({
      item,
      proof: Array.isArray(evidence)
        ? evidence.find((p) => p?.kind === item.kind)?.evidence
        : evidence,
    }));
  } else if (value.status === "conflict") {
    const choices = Array.isArray(value.choices) ? value.choices : [];
    entries = choices.flatMap((choice) =>
      (Array.isArray(choice?.value?.values) ? choice.value.values : []).map((item) => ({
        item,
        proof: choice.evidence,
      })),
    );
  }
  const state = reason
    ? `<span tabindex="0" data-tip="${esc(reason)}">${muted(value.status)}</span>`
    : muted(value.status);
  const refs = entries
    .map(({ item, proof }) => renderEvidenceLink(item.value, proof, allowedDomains))
    .join(" · ");
  const text = entries.map(({ item }) => item.value).join(" | ");
  const prior = previous
    ? cutoffCell(previous.value, previous.evidence, allowedDomains)
    : null;
  const html =
    (value.status === "ok" ? refs : [state, refs].filter(Boolean).join("<br>")) +
    (prior ? `<br><small class="cell-sub">ค่าล่าสุดที่ยืนยันได้</small> ${prior.html}` : "");
  const csvValue =
    value.status === "ok"
      ? text
      : [value.status, text, prior?.value].filter(Boolean).join(" | ");
  return {
    ...cell(csvValue, null, null, html),
    sources: [
      ...entries.map(({ proof }) => proof).filter(Boolean),
      ...(prior?.sources || []),
    ],
  };
}

export function fieldCell(model, key, allowedDomains) {
  const v = model?.[key];
  const e = model?.provenance?.[key];
  if (key === "model_id" || key === "display_name") {
    return cell(
      v,
      e,
      v,
      () => renderModelIdentity(model, key, allowedDomains, { includeDetail: false, showMissingNote: true }),
    );
  }
  if (key === "lifecycle") return cell(v, e, label(v || "unknown"));
  if (key === "knowledge_cutoff") {
    const proofs = model?.provenance?.cutoff_by_kind;
    const evidence = proofs
      ? Object.entries(proofs).map(([kind, proof]) => ({ kind, evidence: proof }))
      : e;
    return cutoffCell(v, evidence, allowedDomains, model?.cutoff_reason);
  }
  if (v?.status === "conflict" && Array.isArray(v.choices) && v.choices.length > 0) {
    const items = v.choices.map((choice) => ({
      text: formatFieldValue(key, choice?.value),
      proof: choice?.evidence || null,
    }));
    const csvValue = [v.status, ...items.map((item) => item.text).filter(Boolean)].join(" | ");
    const html = () =>
      muted(v.status) +
      "<br>" +
      items
        .map((item) => renderEvidenceLink(item.text || "—", item.proof, allowedDomains))
        .join("<br>");
    return {
      ...cell(csvValue, null, null, html),
      sources: items.map((item) => item.proof).filter(Boolean),
    };
  }
  if (v?.status && v.status !== "ok") {
    return cell(v.status, null, null, muted(v.status));
  }
  if (key === "reasoning") {
    const summary = formatReasoningSummary(v);
    return cell(summary, e, summary);
  }
  if (v?.value != null) {
    const display =
      (v.approximate ? "≈ " : "") +
      money(v.value) +
      (v.by_mode?.long_decode ? " (long decode)" : "");
    if (key === "max_output_tokens" && v.default != null && v.default !== v.value) {
      const defaultProof = model?.provenance?.max_output_tokens_default || null;
      const defaultText = `ค่าเริ่มต้น ${money(v.default)}`;
      const html = () =>
        renderEvidenceLink(display, e, allowedDomains) +
        `<br><small class="cell-sub">${
          defaultProof
            ? renderEvidenceLink(defaultText, defaultProof, allowedDomains)
            : esc(defaultText)
        }</small>`;
      return {
        ...cell(v.value, e, display, html),
        sources: [e, defaultProof].filter(Boolean),
      };
    }
    return cell(v.value, e, display);
  }
  if (v?.status === "ok" && v.raw != null) {
    return cell(v.raw, e, v.raw);
  }
  return cell(Array.isArray(v) ? v.join(", ") : v, e);
}

export function buildRow(obj, keys, proof = {}, ctx = {}) {
  const proofs = { ...(proof || {}) };
  const allowedDomains = ctx.domainsOf ? ctx.domainsOf(obj.vendor) : [];
  const modelsByKey = ctx.modelsByKey;
  const cells = {};

  for (const k of keys) {
    const v = obj[k];
    if (k === "condition" && v && typeof v === "object") {
      const condText = formatConditionText(v);
      const basisList = normalizeEvidenceList(obj.basis_evidence);
      cells[k] = {
        ...cell(
          condText,
          proofs[k],
          condText,
          () => formatConditionHtml(v, proofs[k], allowedDomains, basisList),
        ),
        sources: [proofs[k], ...basisList].filter(Boolean),
      };
      continue;
    }

    let display = txt(v);
    let html = null;

    if (k === "vendor" && v != null && ctx.vendorName) display = ctx.vendorName(v);
    if (k === "component" && v) display = formatComponent(v);
    if (k === "service_tier" && v) display = formatTier(v);
    if (k === "unit" && v) display = formatUnit(v);
    if (k === "region" && v) display = formatRegion(v);
    if (DATE_FIELDS.includes(k)) display = formatThaiDate(v);
    if ((k === "status" || k === "validation") && typeof v === "string") {
      html = tag(v === "ok" ? "pass" : v);
    }
    if (k === "error" && v === "redirect outside source") {
      display = "หยุดเมื่อเปลี่ยนไปยัง URL นอกขอบเขต";
    }
    if (k === "event" && v) {
      display = label(v);
      html = tag(v);
    }
    if (k === "change" && v) {
      display = label(v);
      html = badge(CHANGE_TONES[v] || "unknown", display);
    }
    if (k === "run_id" && v != null) display = String(v).slice(0, 8);
    if (k === "change_pct" && v != null) {
      const num = Number(v);
      if (Number.isFinite(num) && num !== 0) {
        const up = num > 0;
        const arrow = icon(up ? "arrow-up" : "arrow-down", { size: 13 });
        html = `<span class="${up ? "up" : "down"}">${up ? "+" : ""}${esc(v)}% ${arrow}</span>`;
      } else {
        html = `<span class="muted">${esc(v)}%</span>`;
      }
    }
    if (k.endsWith("_usd") && v != null) display = "$" + money(v);
    if (k === "model_id" && modelsByKey) {
      const meta = modelsByKey.get(refKey(obj));
      if (meta) {
        proofs[k] = meta.provenance?.model_id;
        html = () => renderModelIdentity(meta, "model_id", allowedDomains, { includeDetail: true });
      } else {
        const histProof = proofs[k] || obj.new_evidence || obj.old_evidence || obj.evidence || null;
        const evHtml = renderEvidenceAction(histProof, allowedDomains, {
          labelText: "หลักฐาน",
          subject: String(v ?? ""),
        });
        html = () =>
          `<span class="identity-cell"><span class="model-plain">${esc(v)}</span>` +
          (evHtml ? `<span class="identity-actions">${evHtml}</span>` : "") +
          `</span>`;
      }
    }
    cells[k] = cell(v, proofs[k], display, html);
  }
  return { vendor: obj.vendor, cells };
}
