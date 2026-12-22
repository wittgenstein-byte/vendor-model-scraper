import {
  BANGKOK_OFFSET_MS,
  COMPONENT_NAMES,
  CONDITION_KEYS,
  FIELD_NAMES,
  REASONING_CONTROL_NAMES,
  STATUS_NAMES,
  TIER_NAMES,
  TIME_WINDOW_NAMES,
  UNIT_NAMES,
} from "./constants.js";
import { icon } from "./icons.js";

const THAI_DATE = new Intl.DateTimeFormat("th-TH", {
  timeZone: "Asia/Bangkok",
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});
const SHUTDOWN_MONTH = new Intl.DateTimeFormat("th-TH", {
  calendar: "gregory",
  timeZone: "UTC",
  month: "short",
  year: "numeric",
});
const SHUTDOWN_DAY = new Intl.DateTimeFormat("th-TH", {
  calendar: "gregory",
  timeZone: "UTC",
  day: "numeric",
  month: "short",
  year: "numeric",
});
const MONEY = new Intl.NumberFormat("en-US", { maximumFractionDigits: 6 });

const ESC_MAP = Object.freeze({
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
});

export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ESC_MAP[ch]);
}

export function txt(value) {
  if (value == null) return "";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

export function label(key) {
  return Object.hasOwn(STATUS_NAMES, key) ? STATUS_NAMES[key] : key;
}

export function formatThaiDate(input) {
  if (!input) return "—";
  const parsed = new Date(input);
  if (Number.isNaN(parsed.getTime())) return String(input);
  return THAI_DATE.format(parsed) + " น. (ไทย)";
}

export function formatShutdownDate(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}(?:-\d{2})?$/.test(value)) return value;
  const hasDay = value.length === 10;
  const date = new Date((hasDay ? value : value + "-01") + "T00:00:00Z");
  if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, value.length) !== value) {
    return value;
  }
  return (hasDay ? SHUTDOWN_DAY : SHUTDOWN_MONTH).format(date);
}

export function toThaiYmd(input) {
  const ms = typeof input === "number" ? input : Date.parse(input);
  if (!Number.isFinite(ms)) return "";
  return new Date(ms + BANGKOK_OFFSET_MS).toISOString().slice(0, 10);
}

export function money(value) {
  return MONEY.format(Number(value));
}

export function formatUsd(value) {
  if (value == null || value === "") return "—";
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return "$" + money(num);
}

export function formatDeltaPct(value, { decimals = 1, arrow = true } = {}) {
  if (value == null || value === "") return "";
  const num = Number(value);
  if (!Number.isFinite(num)) return "";
  const fixed = Math.abs(num).toFixed(decimals);
  if (num > 0) return `+${fixed}%${arrow ? " ↑" : ""}`;
  if (num < 0) return `-${fixed}%${arrow ? " ↓" : ""}`;
  return `${fixed}%`;
}

export function formatDeltaHtml(value, { decimals = 1 } = {}) {
  const num = value == null || value === "" ? NaN : Number(value);
  if (!Number.isFinite(num)) return "";
  if (num === 0) return `<span class="muted">${esc(formatDeltaPct(0, { decimals, arrow: false }))}</span>`;
  const cls = num > 0 ? "up" : "down";
  return `<span class="${cls}">${esc(formatDeltaPct(num, { decimals, arrow: true }))}</span>`;
}

export function formatShortThaiDate(input) {
  const ymd = typeof input === "string" && /^\d{4}-\d{2}(?:-\d{2})?$/.test(input)
    ? input
    : toThaiYmd(input);
  return ymd ? formatShutdownDate(ymd) : "—";
}

export function tag(status) {
  return `<span class="tag ${esc(status)}">${esc(label(status))}</span>`;
}

export function muted(status) {
  return `<span class="muted">${esc(label(status))}</span>`;
}

export function refKey(model) {
  return `${model.vendor}/${model.model_id}`;
}

export function detailHash(model) {
  return "#detail/" + encodeURIComponent(refKey(model));
}

export function detailsLink(model) {
  return `<a class="detail" href="${detailHash(model)}">ดู ›</a> `;
}

export function explainValidation(messages) {
  if (!Array.isArray(messages)) return "";
  return messages
    .map((message) => {
      const text = String(message ?? "");
      const [first, key, state] = text.split(" ");
      if (first !== "W") return text;
      const name = Object.hasOwn(FIELD_NAMES, key) ? FIELD_NAMES[key] : null;
      if (!name) return text.slice(2);
      if (state === "source_unavailable") return `เข้าถึงแหล่งข้อมูล ${name} ไม่ได้`;
      if (state === "parse_failed") return `ยังยืนยันค่า ${name} ไม่ได้`;
      return `${name} ${text.split(" ").slice(2).join(" ")}`;
    })
    .join(" · ");
}

export function renderEvidenceLink(value, evidence, allowedDomains = [], extraTip = "") {
  if (!evidence || !evidence.source_url) return esc(value);
  let url;
  try {
    url = new URL(evidence.source_url);
  } catch {
    return esc(value);
  }
  const allowed = Array.isArray(allowedDomains) && allowedDomains.includes(url.hostname);
  if (url.protocol !== "https:" || url.username || url.password || url.port || !allowed) {
    return muted("parse_failed");
  }
  if (evidence.anchor) {
    url.hash = evidence.anchor;
  } else if (evidence.excerpt) {
    url.hash = ":~:text=" + encodeURIComponent(String(evidence.excerpt).slice(0, 100));
  }
  const tip = [
    url.hostname,
    evidence.locator,
    evidence.excerpt,
    extraTip,
    formatThaiDate(evidence.fetched_at),
    evidence.method,
  ]
    .filter(Boolean)
    .join("\n");
  const attrs = ' target="_blank" rel="noopener noreferrer"';
  const raw = evidence.raw_sha256
    ? `<a class="raw" title="ดูต้นฉบับที่บันทึกไว้" aria-label="ดูต้นฉบับที่บันทึกไว้" href="/raw/${encodeURIComponent(evidence.raw_sha256)}"${attrs}>${icon("file-text", { size: 13 })}</a>`
    : "";
  return `<a class="ref" data-tip="${esc(tip)}" href="${esc(url.href)}"${attrs}>${esc(value)}</a>${raw}`;
}

export function normalizeEvidenceList(evidence) {
  if (!evidence) return [];
  return (Array.isArray(evidence) ? evidence : [evidence]).filter(
    (item) => item && typeof item === "object",
  );
}

export function formatTimeWindow(value) {
  if (!value) return "";
  return Object.hasOwn(TIME_WINDOW_NAMES, value) ? TIME_WINDOW_NAMES[value] : String(value);
}

export function formatComponent(value) {
  if (!value) return "";
  return Object.hasOwn(COMPONENT_NAMES, value) ? COMPONENT_NAMES[value] : String(value);
}

export function formatTier(value) {
  if (!value) return "";
  return Object.hasOwn(TIER_NAMES, value) ? TIER_NAMES[value] : String(value);
}

export function formatUnit(value) {
  if (!value) return "";
  return Object.hasOwn(UNIT_NAMES, value) ? UNIT_NAMES[value] : String(value);
}

export function formatRegion(value) {
  if (!value) return "";
  const s = String(value);
  return /^[a-z]{2}$/i.test(s) ? s.toUpperCase() : s;
}

export function formatReasoningControl(value) {
  if (!value) return "";
  return Object.hasOwn(REASONING_CONTROL_NAMES, value)
    ? REASONING_CONTROL_NAMES[value]
    : String(value);
}

export function formatBudgetRange(range) {
  if (range == null) return "";
  if (typeof range !== "object") return String(range);
  const parts = [];
  if (range.min != null && range.max != null) {
    parts.push(`${money(range.min)}–${money(range.max)} tokens`);
  } else {
    if (range.min != null) parts.push(`min ${money(range.min)} tokens`);
    if (range.max != null) parts.push(`max ${money(range.max)} tokens`);
  }
  for (const [k, v] of Object.entries(range)) {
    if (k === "min" || k === "max" || v == null) continue;
    parts.push(`${k}: ${typeof v === "number" ? money(v) : String(v)}`);
  }
  return parts.join(" · ");
}

export function formatReasoningAliases(aliases) {
  if (!aliases || typeof aliases !== "object") return "";
  return Object.entries(aliases)
    .map(([from, to]) => `${from} → ${to}`)
    .join(", ");
}

export function formatReasoningSummary(v) {
  if (!v || typeof v !== "object") return "";
  const levels = Array.isArray(v.levels) ? v.levels.filter(Boolean) : [];
  if (levels.length > 0) {
    let out = levels.join(", ");
    if (v.default != null) out += ` · ${v.default} (ค่าเริ่มต้น)`;
    if (v.always_on) out += " · เปิดตลอด";
    return out;
  }
  if (v.supported === false || v.control === "none") return "ไม่รองรับ";
  if (v.control === "toggle") {
    return "เปิด/ปิดได้" + (v.default != null ? ` · ${v.default} (ค่าเริ่มต้น)` : "");
  }
  if (v.control === "always_on") {
    return "เปิดตลอด" + (v.default != null ? ` · ${v.default} (ค่าเริ่มต้น)` : "");
  }
  if (v.control === "budget") {
    const br = formatBudgetRange(v.budget_range);
    return (
      "กำหนด budget" +
      (br ? ` (${br})` : "") +
      (v.default != null ? ` · ${v.default} (ค่าเริ่มต้น)` : "")
    );
  }
  if (v.control) {
    return (
      formatReasoningControl(v.control) +
      (v.default != null ? ` · ${v.default} (ค่าเริ่มต้น)` : "")
    );
  }
  if (v.supported === true) return "รองรับ";
  if (v.raw != null) return String(v.raw);
  return "";
}

export function formatFieldValue(key, val) {
  if (val == null) return "";
  if (key === "reasoning" && typeof val === "object" && !Array.isArray(val)) {
    return formatReasoningSummary(val);
  }
  if (typeof val === "object" && !Array.isArray(val)) {
    if (val.value != null) {
      if (typeof val.value === "number") {
        return (
          (val.approximate ? "≈ " : "") +
          money(val.value) +
          (val.by_mode?.long_decode ? " (long decode)" : "")
        );
      }
      return String(val.value);
    }
    if (val.raw != null) return String(val.raw);
    if (Array.isArray(val.values)) {
      return val.values
        .map((item) => (item && typeof item === "object" && item.value != null ? item.value : String(item)))
        .join(", ");
    }
    if (val.status) return label(val.status);
    return Object.entries(val)
      .filter(([, v]) => v != null)
      .map(([k, v]) => `${k}: ${typeof v === "object" ? formatFieldValue(k, v) : String(v)}`)
      .join(" · ");
  }
  if (Array.isArray(val)) return val.join(", ");
  return String(val);
}

const LONG_CONDITION_KEYS = new Set([
  "time_window_schedule",
  "free_quota",
  "note",
  "promotion",
]);

export function formatConditionParts(cond, { compact = false } = {}) {
  if (!cond || typeof cond !== "object" || Array.isArray(cond)) {
    return { primary: [], notes: [] };
  }
  const entries = Object.entries(cond).filter(([, v]) => v != null && v !== "");
  const hasOtherKeys = entries.some(([k]) => k !== "billing_tier");
  const primary = [];
  const notes = [];

  for (const [k, rawVal] of entries) {
    if (k === "billing_tier" && rawVal === "paid" && (compact || hasOtherKeys)) continue;
    if (compact && k === "time_window_schedule") continue;

    let text;
    if (k === "billing_tier" && rawVal === "paid") {
      text = "Paid";
    } else if (k === "time_window") {
      text = `${CONDITION_KEYS[k]}: ${formatTimeWindow(rawVal)}`;
    } else if (k === "input_has_video") {
      text = `${CONDITION_KEYS[k]}: ${rawVal ? "ใช่" : "ไม่ใช่"}`;
    } else if (k === "session_minutes") {
      text = `ระยะเวลา: ${rawVal} นาที`;
    } else if (k === "size_gb") {
      text = `ขนาด: ${rawVal} GB`;
    } else {
      const keyLabel = Object.hasOwn(CONDITION_KEYS, k) ? CONDITION_KEYS[k] : k;
      text = `${keyLabel}: ${String(rawVal)}`;
    }

    if (LONG_CONDITION_KEYS.has(k)) {
      notes.push({ key: k, text });
    } else {
      primary.push({ key: k, text });
    }
  }
  return { primary, notes };
}

export function formatConditionText(cond, { compact = false } = {}) {
  if (!cond) return "";
  if (typeof cond !== "object") return String(cond);
  const { primary, notes } = formatConditionParts(cond, { compact });
  return [...primary, ...notes].map((item) => item.text).join(" · ");
}

export function formatSeriesLabel(item) {
  if (!item || typeof item !== "object") return "";
  return [
    formatComponent(item.component),
    formatTier(item.service_tier),
    formatUnit(item.unit),
    formatRegion(item.region),
    formatConditionText(item.condition, { compact: true }),
  ]
    .filter(Boolean)
    .join(" · ");
}

export function formatConditionHtml(cond, evidence, allowedDomains = [], basisEvidence = null) {
  if (!cond) return "—";
  if (typeof cond !== "object") return renderEvidenceLink(String(cond), evidence, allowedDomains);
  const { primary, notes } = formatConditionParts(cond);
  if (!primary.length && !notes.length) return "—";

  const blocks = [];
  if (primary.length) {
    const primaryText = primary.map((item) => item.text).join(" · ");
    blocks.push(
      `<div class="cond-primary">${renderEvidenceLink(primaryText, evidence, allowedDomains)}</div>`,
    );
  }
  const basisList = normalizeEvidenceList(basisEvidence);
  const scheduleProof = basisList[0] || evidence;
  for (const note of notes) {
    const proof = note.key === "time_window_schedule" ? scheduleProof : evidence;
    blocks.push(
      `<div class="cond-note">${renderEvidenceLink(note.text, proof, allowedDomains)}</div>`,
    );
  }
  return `<div class="cond-stack">${blocks.join("")}</div>`;
}
