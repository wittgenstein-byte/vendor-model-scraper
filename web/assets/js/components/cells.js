import { DATE_FIELDS } from "../constants.js";
import {
  detailsLink,
  esc,
  formatThaiDate,
  label,
  money,
  muted,
  refKey,
  renderEvidenceLink,
  tag,
  txt,
} from "../format.js";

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

export function deprecationCell(field, value, evidence, allowedDomains) {
  if (!value) return cell(null, null, null, muted("ไม่มีข้อมูลในรอบนี้"));
  if (value.status === "conflict") {
    const rawChoices = Array.isArray(value.choices) ? value.choices : [];
    const choices = rawChoices.map((choice) =>
      deprecationCell(field, { ...choice.value, status: "ok" }, choice.evidence, allowedDomains),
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
    const refs = values.map((id) =>
      renderEvidenceLink(
        id,
        sources.find((item) => item?.model_id === id)?.evidence,
        allowedDomains,
      ),
    );
    return {
      ...cell(values.join(", "), null, null, refs.join(", ")),
      sources: sources.map((item) => item?.evidence).filter(Boolean),
    };
  }
  return cell(
    value.value,
    evidence,
    value.value,
    renderEvidenceLink(value.value, evidence, allowedDomains),
  );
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
    (prior ? `<br><small>ค่าล่าสุดที่ยืนยันได้</small> ${prior.html}` : "");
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
  if (key === "knowledge_cutoff") {
    const proofs = model?.provenance?.cutoff_by_kind;
    const evidence = proofs
      ? Object.entries(proofs).map(([kind, proof]) => ({ kind, evidence: proof }))
      : e;
    return cutoffCell(v, evidence, allowedDomains, model?.cutoff_reason);
  }
  if (v?.status && v.status !== "ok") {
    return cell(v.status, null, null, muted(v.status));
  }
  if (key === "reasoning") {
    const levels = Array.isArray(v?.levels) ? v.levels.join(", ") : "";
    return cell(
      levels + (v?.default ? ` · ${v.default} (ค่าเริ่มต้น)` : ""),
      e,
    );
  }
  if (v?.value != null) {
    return cell(
      v.value,
      e,
      (v.approximate ? "≈ " : "") +
        money(v.value) +
        (v.by_mode?.long_decode ? " (long decode)" : ""),
    );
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
    let display = txt(v);
    let html = null;

    if (DATE_FIELDS.includes(k)) display = formatThaiDate(v);
    if ((k === "status" || k === "validation") && typeof v === "string") {
      html = tag(v === "ok" ? "pass" : v);
    }
    if (k === "error" && v === "redirect outside source") {
      display = "หยุดเมื่อเปลี่ยนไปยัง URL นอกขอบเขต";
    }
    if (k === "event" || k === "change") display = label(v);
    if (k === "run_id" && v != null) display = String(v).slice(0, 8);
    if (k === "change_pct" && v != null) {
      const up = Number(v) > 0;
      html = `<span class="${up ? "up" : "down"}">${up ? "+" : ""}${esc(v)}% ${up ? "↑" : "↓"}</span>`;
    }
    if (k.endsWith("_usd") && v != null) display = "$" + money(v);
    if (k === "model_id" && modelsByKey) {
      const meta = modelsByKey.get(refKey(obj));
      if (meta) {
        proofs[k] = meta.provenance?.model_id;
        html = () => detailsLink(obj) + renderEvidenceLink(v, proofs[k], allowedDomains);
      }
    }
    cells[k] = cell(v, proofs[k], display, html);
  }
  return { vendor: obj.vendor, cells };
}
