import { BANGKOK_OFFSET_MS, FIELD_NAMES, STATUS_NAMES } from "./constants.js";

const THAI_DATE = new Intl.DateTimeFormat("th-TH", {
  timeZone: "Asia/Bangkok",
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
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

export function toThaiYmd(input) {
  const ms = typeof input === "number" ? input : Date.parse(input);
  if (!Number.isFinite(ms)) return "";
  return new Date(ms + BANGKOK_OFFSET_MS).toISOString().slice(0, 10);
}

export function money(value) {
  return MONEY.format(Number(value));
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

export function renderEvidenceLink(value, evidence, allowedDomains = []) {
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
    formatThaiDate(evidence.fetched_at),
    evidence.method,
  ]
    .filter(Boolean)
    .join("\n");
  const attrs = ' target="_blank" rel="noopener noreferrer"';
  const raw = evidence.raw_sha256
    ? `<a class="raw" title="ดูต้นฉบับที่บันทึกไว้" aria-label="ดูต้นฉบับที่บันทึกไว้" href="/raw/${encodeURIComponent(evidence.raw_sha256)}"${attrs}>▤</a>`
    : "";
  return `<a class="ref" data-tip="${esc(tip)}" href="${esc(url.href)}"${attrs}>${esc(value)}</a>${raw}`;
}
