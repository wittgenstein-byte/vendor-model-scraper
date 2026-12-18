"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;"
} [c]));
const txt = v => v == null ? "" : typeof v === "object" ? JSON.stringify(v) : String(v);
const statusNames = {
  success: "สำเร็จ",
  running: "กำลังดึงข้อมูล",
  adapter_broken: "ตัวอ่านผิดปกติ",
  source_unavailable: "เข้าถึงไม่ได้",
  interrupted: "หยุดกลางคัน",
  pass: "ผ่าน",
  warning: "ควรตรวจสอบ",
  error: "ผิดพลาด",
  parse_failed: "อ่านค่าไม่ได้",
  not_published: "ไม่ประกาศ",
  not_applicable: "ไม่เกี่ยวข้อง",
  conflict: "ข้อมูลขัดกัน",
  added: "เพิ่มราคาใหม่",
  increase: "ราคาขึ้น",
  decrease: "ราคาลง",
  scheduled: "ประกาศล่วงหน้า",
  removed: "ราคาหาย",
  restored: "ราคากลับมา",
  new_model: "โมเดลใหม่",
  removed_model: "โมเดลหาย",
  lifecycle_changed: "เปลี่ยนสถานะ",
  field_changed: "ข้อมูลเปลี่ยน",
  price_changed: "ราคาเปลี่ยน"
};
const label = k => statusNames[k] || k;
const pageNames = {
  home: "ภาพรวม",
  models: "ตารางโมเดล",
  events: "ประวัติราคา",
  changes: "การเปลี่ยนแปลง",
  runs: "สถานะการทำงาน",
  detail: "รายละเอียดโมเดล"
};
const icons = ["M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z", "M3 4h18v16H3zM3 10h18M3 15h18M10 4v16",
  "M3 3v17h18M6 15l5-5 4 3 6-8M16 5h5v5", "M3 7h17l-4-4M21 17H4l4 4", "M2 12h5l3-9 4 18 3-9h5"
];
const date = d => d ? new Date(d).toLocaleString("th-TH", {
  timeZone: "Asia/Bangkok",
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit"
}) + " น. (ไทย)" : "—";
const ymd = d => new Date(new Date(d).getTime() + 25200000).toISOString().slice(0, 10);
const money = n => Number(n).toLocaleString("en-US", {
  maximumFractionDigits: 6
});
const tag = s => `<span class="tag ${esc(s)}">${esc(label(s))}</span>`;
const muted = s => '<span class="muted">' + esc(label(s)) + '</span>';
const refKey = m => m.vendor + "/" + m.model_id;
const detail = m => "#detail/" + encodeURIComponent(refKey(m));
const detailsLink = m => '<a class="detail" href="' + detail(m) + '">ดู ›</a> ';
let db, page, params, filters = {},
  tables = [],
  pageIdx = {},
  sorting = {},
  visible = null;
const names = {
  model_ids:"รหัสโมเดล", redirect_to:"ปลายทาง redirect", cutoff_status:"สถานะ cutoff",
  precision:"ความละเอียด",kind:"ชนิด",reason:"เหตุผล",
  model_id: "Model ID",
  vendor: "ผู้ให้บริการ",
  display_name: "ชื่อโมเดล",
  category: "ประเภท",
  lifecycle: "สถานะรุ่น",
  earliest_shutdown_date: "วันที่อาจปิดเร็วที่สุด",
  confirmed_shutdown_date: "วันปิดที่ยืนยันแล้ว",
  replacement_models: "รุ่นทดแทน",
  context_window: "Context",
  max_input_tokens: "Max input",
  max_output_tokens: "Max output",
  knowledge_cutoff: "Knowledge cutoff",
  reasoning: "Thinking",
  validation: "ผลตรวจ",
  input: "Input",
  output: "Output",
  cache_read: "Cache read",
  field: "รายการ",
  value: "ค่า",
  event: "เหตุการณ์",
  old_amount_usd: "เดิม (USD)",
  new_amount_usd: "ใหม่ (USD)",
  change_pct: "เปลี่ยนแปลง",
  component: "ส่วนประกอบ",
  condition: "เงื่อนไข",
  amount_usd: "ราคา (USD)",
  unit: "หน่วย",
  service_tier: "Tier",
  effective_from: "เริ่มใช้",
  effective_to: "สิ้นสุด",
  region: "ภูมิภาค",
  detected_at: "ตรวจพบ",
  vendor_effective_date: "วันที่มีผล",
  last_seen_old_at: "พบราคาเดิมล่าสุด",
  change: "ประเภท",
  old_value: "ค่าเดิม",
  new_value: "ค่าใหม่",
  started: "เริ่มงาน",
  finished: "เสร็จสิ้น",
  status: "สถานะ",
  source: "แหล่งข้อมูล",
  url: "URL",
  seconds: "วินาที",
  warnings: "คำเตือน",
  errors: "ข้อผิดพลาด",
  models: "โมเดล",
  error: "รายละเอียด",
  fetched_at: "เวลาดึง",
  trigger: "วิธีเริ่ม",
  redacted: "ปิดบังข้อมูล",
  raw_value: "ข้อความราคา",
  free_tier: "Free Tier",
  aliases: "Alias",
  raw_unit: "หน่วยเดิม",
  raw_label: "หัวข้อเดิม",
  run_id: "รอบการทำงาน",
  messages: "ผลตรวจโดยละเอียด",
  price_scope: "ขอบเขตราคา"
};
const deprecationFields = ["earliest_shutdown_date", "confirmed_shutdown_date", "replacement_models"];

function link(value, e, vendor) {
  if (!e || !e.source_url) return esc(value);
  let url;
  try {
    url = new URL(e.source_url)
  } catch {
    return esc(value)
  }
  if (url.protocol !== "https:" || url.username || url.password || url.port || !db.vendors[vendor]?.domains
    .includes(url.hostname)) return muted("parse_failed");
  if (e.anchor) url.hash = e.anchor;
  else if (e.excerpt) url.hash = ":~:text=" + encodeURIComponent(e.excerpt.slice(0, 100));
  const tip = [url.hostname, e.locator, e.excerpt, date(e.fetched_at), e.method].filter(Boolean).join("\n");
  const attrs = ' target="_blank" rel="noopener noreferrer"';
  let raw = e.raw_sha256 ?
    '<a class="raw" title="ดูต้นฉบับที่บันทึกไว้" aria-label="ดูต้นฉบับที่บันทึกไว้" href="/raw/' +
    encodeURIComponent(e.raw_sha256) + '"' + attrs + '>▤</a>' : "";
  return '<a class="ref" data-tip="' + esc(tip) + '" href="' + esc(url.href) + '"' + attrs + '>' + esc(
    value) + '</a>' + raw;
}

function cell(value, e, display = value, html = null) {
  return {
    value,
    e,
    display,
    html
  }
}

function deprecationCell(field, value, evidence, vendor) {
  if (!value) return cell(null, null, null, muted("ไม่มีข้อมูลในรอบนี้"));
  if (value.status === "conflict") {
    const choices = value.choices.map(choice => deprecationCell(field,
      {...choice.value, status: "ok"}, choice.evidence, vendor));
    return {
      ...cell(choices.map(choice => choice.value).join(" | "), null, null,
        muted(value.status) + "<br>" + choices.map(choice => choice.html).join("<br>")),
      sources: choices.flatMap(choice => choice.sources || [choice.e]).filter(Boolean)
    };
  }
  if (value.status !== "ok") {
    const text = label(value.status);
    return cell(value.status, evidence, text, evidence ? link(text, evidence, vendor) : muted(value.status));
  }
  if (field === "replacement_models") {
    const sources = evidence || [];
    const refs = value.values.map(id => link(id, sources.find(item => item.model_id === id)?.evidence, vendor));
    return {
      ...cell(value.values.join(", "), null, null, refs.join(", ")),
      sources: sources.map(item => item.evidence)
    };
  }
  return cell(value.value, evidence, value.value, link(value.value, evidence, vendor));
}

function explain(messages) {
  return messages.map(message => {
    const [first, key, state] = message.split(" ");
    if (first !== "W") return message;
    if (!names[key]) return message.slice(2);
    if (state === "source_unavailable") return "เข้าถึงแหล่งข้อมูล " + names[key] + " ไม่ได้";
    if (state === "parse_failed") return "ยังยืนยันค่า " + names[key] + " ไม่ได้";
    return names[key] + " " + message.split(" ").slice(2).join(" ")
  }).join(" · ")
}

function show(c, vendor) {
  return c.html ?? (c.display == null || c.display === "" ? "—" : link(c.display, c.e, vendor))
}

function rowOf(obj, keys, proof = {}) {
  let cells = {};
  for (const k of keys) {
    let v = obj[k],
      display = txt(v),
      html = null;
    if (["started", "finished", "fetched_at", "detected_at", "last_seen_old_at"].includes(k)) display = date(
      v);
    if (["status", "validation"].includes(k) && typeof v === "string") html = tag(v === "ok" ? "pass" : v);
    if (k === "error" && v === "redirect outside source") display = "หยุดเมื่อเปลี่ยนไปยัง URL นอกขอบเขต";
    if (["event", "change"].includes(k)) display = label(v);
    if (k === "run_id") display = String(v).slice(0, 8);
    if (k === "change_pct" && v != null) html = '<span class="' + (v > 0 ? "up" : "down") + '">' + (v > 0 ?
      "+" : "") + esc(v) + "% " + (v > 0 ? "↑" : "↓") + "</span>";
    if (k.endsWith("_usd") && v != null) display = "$" + money(v);
    if (k === "model_id" && db.models.some(m => refKey(m) === refKey(obj))) {
      const meta = db.models.find(m => refKey(m) === refKey(obj));
      proof[k] = meta.provenance.model_id;
      html = detailsLink(obj) + link(v, proof[k], obj.vendor)
    }
    cells[k] = cell(v, proof[k], display, html)
  }
  return {
    vendor: obj.vendor,
    cells
  }
}

function field(m, k) {
  let v = m[k],
    e = m.provenance[k];
  if (k === "knowledge_cutoff") {
    const proofs = m.provenance.cutoff_by_kind;
    const evidence = proofs ? Object.entries(proofs).map(([kind, evidence]) => ({kind, evidence})) : e;
    return cutoffCell(v, evidence, m.vendor, m.cutoff_reason);
  }
  if (v?.status && v.status !== "ok") {
    return cell(v.status, null, null, muted(v.status));
  }
  if (k === "reasoning") return cell(v.levels.join(", ") + (v.default ? " · " + v.default+" (ค่าเริ่มต้น)" :
    ""), e);
  if (v?.value != null) return cell(v.value, e, (v.approximate ? "≈ " : "") + money(v.value) + (v.by_mode
    ?.long_decode ? " (long decode)" : ""));
  return cell(Array.isArray(v) ? v.join(", ") : v, e)
}

function cutoffCell(value, evidence, vendor, reason, previous) {
  if (!value) return cell(null);
  let entries = [];
  if (value.status === "ok") {
    entries = value.values.map(item => ({
      item, proof: Array.isArray(evidence) ? evidence.find(p => p.kind === item.kind)?.evidence : evidence
    }));
  } else if (value.status === "conflict") {
    entries = value.choices.flatMap(choice => choice.value.values.map(item => ({item, proof: choice.evidence})));
  }
  const state = reason ? '<span tabindex="0" data-tip="' + esc(reason) + '">' + muted(value.status) + '</span>' : muted(value.status);
  const refs = entries.map(({item, proof}) => link(item.value, proof, vendor)).join(" · ");
  const text = entries.map(({item}) => item.value).join(" | ");
  const prior = previous && cutoffCell(previous.value, previous.evidence, vendor);
  const html = (value.status === "ok" ? refs : [state, refs].filter(Boolean).join("<br>")) +
    (prior ? '<br><small>ค่าล่าสุดที่ยืนยันได้</small> ' + prior.html : "");
  const csvValue = value.status === "ok" ? text : [value.status, text, prior?.value].filter(Boolean).join(" | ");
  return {
    ...cell(csvValue, null, null, html),
    sources: [...entries.map(({proof}) => proof).filter(Boolean), ...(prior?.sources || [])]
  };
}

function saveCSV(table) {
  const encode = (v, number = false) => {
    let s = txt(v);
    if (!number && /^[=+\-@\t\r]/.test(s)) s = "'" + s;
    return '"' + s.replaceAll('"', '""') + '"'
  };
  const keys = table.keys;
  const provenance = ["source_url", "fetched_at"].filter(k => !keys.includes(k));
  const lines = [
    [...keys, ...provenance].join(",")
  ];
  for (const row of table.rows) {
    const sources = Object.values(row.cells).flatMap(c => c.sources || [c.e]).filter(Boolean);
    const unique = k => [...new Set(sources.map(e => e[k]).filter(Boolean))].join(" | ");
    const values = keys.map(k => {
      const v = row.cells[k]?.value;
      return encode(v, typeof v === "number" || (/^-?\d+(\.\d+)?$/.test(txt(v)) && ["change_pct",
        "old_value", "new_value"
      ].includes(k)))
    });
    lines.push([...values, ...provenance.map(k => encode(unique(k)))].join(","))
  }
  const blob = new Blob(["\ufeff" + lines.join("\r\n") + "\r\n"], {
    type: "text/csv;charset=utf-8"
  });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  const stamp = new Date(Date.now() + 25200000).toISOString().slice(0, 16).replace(/[-:]/g, "").replace("T",
    "-");
  a.download = table.id + "_" + (filters.vendor || table.vendor || "all") + "_" + stamp + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000)
}

function table(id, title, keys, rows, vendor) {
  const index = tables.length,
    sort = sorting[id],
    total = rows.length;
  if (sort) rows.sort((a, b) => sort.dir * txt(a.cells[sort.k]?.value).localeCompare(txt(b.cells[sort.k]
    ?.value), "en", {
    numeric: true
  }));
  tables.push({
    id,
    keys,
    rows,
    vendor
  });
  const n = pageIdx[id] || 0;
  const css = k => k === "model_id" ? "pin" : ["input", "output", "cache_read", "context_window",
    "max_input_tokens", "max_output_tokens"
  ].includes(k) ? "num" : ["condition", "value", "raw_value", "old_value", "new_value", "free_tier",
    "messages"
  ].includes(k) ? "wrap" : "";
  let head = keys.map(k => '<th class="' + css(k) + '"><button data-action="sort" data-table="' + index +
    '" data-key="' + k + '">' + esc(names[k] || k) + (sort?.k === k ? (sort.dir > 0 ? " ↑" : " ↓") : "") +
    '</button></th>').join("");
  let body = rows.slice(n * 50, n * 50 + 50).map(r => '<tr' + (r.href ? ' data-href="' + r.href + '"' : '') +
    '>' + keys.map(k => '<td class="' + css(k) + (r.href ? " open" : "") + '">' + show(r.cells[k], r
      .vendor) + '</td>').join("") + '</tr>').join("");
  return '<section class="panel"><div class="bar"><h2>' + esc(title) + ' <small> · ' + total
  .toLocaleString() + ' รายการ</small></h2><button data-action="csv" data-table="' + index +
    '">↓ Export CSV</button></div>' + (total ? '<div class="grid"><table><thead><tr>' + head +
      '</tr></thead><tbody>' + body + '</tbody></table></div>' :
      '<div class="empty">ไม่มีข้อมูลในช่วงที่เลือก</div>') + (total > 50 ?
      '<div class="pager split"><button data-action="prev" data-table="' + index + '" ' + (n === 0 ?
        "disabled" : "") + '>ก่อนหน้า</button>หน้า ' + (n + 1) + ' / ' + Math.ceil(total / 50) +
      '<button data-action="next" data-table="' + index + '" ' + ((n + 1) * 50 >= total ? "disabled" : "") +
      '>ถัดไป</button></div>' : "") + '</section>'
}

function select(key, title, values) {
  return '<select aria-label="' + title + '" data-filter="' + key + '"><option value="">' + title +
    '</option>' + [...new Set(values)].map(v => '<option value="' + esc(v) + '" ' + (filters[key] === v ?
      "selected" : "") + '>' + esc(key === "vendor" ? db.vendors[v].name : key === "run_id" ? v.slice(0,
      8) : label(v)) + '</option>').join("") + '</select>'
}

function filterBar(extra = "", dates = false) {
  let period = dates ? ["from", "to"].map((k, i) => '<label>' + (i ? "ถึง" : "ตั้งแต่") +
      ' <input type="date" data-filter="' + k + '" value="' + esc(filters[k] || "") + '"></label>').join("") :
    "";
  return '<div class="filters">' + select("vendor", "ทุกผู้ให้บริการ", Object.keys(db.vendors)) + extra +
    period + "</div>"
}

function matches(x, keys, when) {
  if (!keys.every(k => !filters[k] || filters[k] === x[k])) return false;
  if (!when) return true;
  const day = ymd(x[when]);
  return (!filters.from || day >= filters.from) && (!filters.to || day <= filters.to)
}

function modelsPage() {
  const all = db.models;
  let html = filterBar('<input type="search" id="query" placeholder="ค้นหา Model ID หรือชื่อ" value="' + esc(
    filters.q) + '">' + select("category", "ทุกประเภท", all.map(m => m.category)) + select("lifecycle",
    "ทุกสถานะรุ่น", all.map(m => m.lifecycle)) + select("validation", "ทุกผลตรวจ", ["pass", "warning",
    "error"
  ]) + '<button data-action="columns">คอลัมน์</button>');
  const keys = ["model_id", "vendor", "display_name", "category", "lifecycle", "context_window",
    "max_input_tokens", "max_output_tokens", "knowledge_cutoff", "reasoning", "input", "output",
    "cache_read", "validation"
  ];
  if (!visible) visible = new Set(keys);
  if (filters.columns) html += '<div class="columns">' + keys.map(k =>
    '<label><input type="checkbox" data-col="' + k + '" ' + (visible.has(k) ? "checked" : "") + (k ===
      "model_id" ? " disabled" : "") + '>' + names[k] + '</label>').join("") + '</div>';
  const rows = all.filter(m => matches({
      ...m,
      validation: m.validation.result
    }, ["vendor", "category", "lifecycle", "validation"]) &&
    (m.model_id + " " + m.display_name).toLowerCase().includes((filters.q || "").toLowerCase())).map(m => {
    const row = rowOf(m, ["model_id", "vendor"], {});
    row.href = detail(m);
    for (const k of keys.slice(2, 10)) row.cells[k] = field(m, k);
    const scope = db.vendors[m.vendor].scope;
    const day = db.demo ? "2026-12-18" : new Date().toISOString().slice(0, 10);
    for (const k of keys.slice(10, 13)) {
      const p = m.prices.filter(p => p.component === k && p.service_tier === scope.tier && p.region ===
        scope.region &&
        (!scope.billing_tier || p.condition?.billing_tier === scope.billing_tier) && !p.condition
        ?.promotion && !p.condition?.modality &&
        (!p.effective_from || p.effective_from <= day) && (!p.effective_to || p.effective_to >= day));
      const good = p.filter(a => a.status === "ok");
      const refs = good.map(a => link("$" + money(a.amount_usd) + (a.condition?.prompt_tokens ? " (" + a
        .condition.prompt_tokens + ")" : ""), a.evidence, m.vendor)).join("<br>");
      row.cells[k] = cell(good.map(a => a.amount_usd).join(" | "), good[0]?.evidence, null, refs || muted(
        p.length ? p[0].status : "—"))
    }
    row.cells.validation = cell(m.validation.result, null, null, tag(m.validation.result));
    return row
  });
  return html + table("models", "โมเดล · Standard Paid / ล้าน token", keys.filter(k => visible.has(k)), rows)
}

function eventsTable(events, vendor) {
  const keys = ["model_id", "detected_at", "vendor", "event", "component", "old_amount_usd", "new_amount_usd",
    "change_pct", "service_tier", "unit", "region", "condition", "last_seen_old_at",
    "vendor_effective_date", "run_id"
  ];
  return table("events", "เหตุการณ์ราคา", keys, events.map(e => {
    const proof = e.new_evidence || e.old_evidence;
    return rowOf(e, keys, {
      old_amount_usd: e.old_evidence,
      new_amount_usd: e.new_evidence,
      component: proof,
      condition: proof,
      service_tier: proof,
      unit: proof,
      region: proof,
      vendor_effective_date: proof
    })
  }), vendor)
}

function eventsPage() {
  let bar = filterBar(["model_id", "component", "event"].map(k => select(k, "ทุก" + names[k], db.events.map(
    e => e[k]))).join(""), true);
  return bar + eventsTable(db.events.filter(e => matches(e, ["vendor", "model_id", "component", "event"],
    "detected_at")))
}

function chart(events) {
  const groups = new Map();
  for (const e of events.filter(e => e.event !== "scheduled").reverse()) {
    const key = [e.component, e.service_tier, e.unit, e.region, txt(e.condition)].filter(Boolean).join(" · ");
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(e)
  }
  if (!groups.size) return "";
  const keys = [...groups.keys()].sort();
  const values = groups.get(filters.series) || groups.get(keys[0]);
  const start = Date.parse(values[0].detected_at);
  const end = Math.max(Date.parse(values.at(-1).detected_at), start + 1);
  const top = Math.max(...values.map(v => Number(v.new_amount_usd)), 0.000001);
  let plot = "",
    line = "",
    prev;
  for (const v of values) {
    const x = 88 + (Date.parse(v.detected_at) - start) / (end - start) * 640;
    const y = 145 - Number(v.new_amount_usd) / top * 110;
    if (prev != null) line += " H" + x;
    if (v.new_amount_usd != null) {
      line += prev == null ? " M" + x + " " + y : " V" + y;
      plot += '<circle fill="#116356" r="5" cx="' + x + '" cy="' + y + '"><title>' + esc(date(v.detected_at) +
        " · $" + v.new_amount_usd) + '</title></circle>'
    }
    prev = v.new_amount_usd
  }
  return '<section class="panel pad"><div class="split"><h2>ประวัติราคา (USD)</h2>' + select("series",
      "เลือกรายการราคา", keys) +
    '</div><svg class="plot" viewBox="0 0 800 185"><path d="M88 15V145H740" fill="none" stroke="#ccdcd8"/><text x="8" y="39">$' +
    money(top) + '</text><text x="8" y="148">$0</text><path d="' + line +
    '" fill="none" stroke="#177864" stroke-width="2.5"/>' + plot + '<text x="88" y="169">' + ymd(start) +
    '</text><text x="740" y="169" text-anchor="end">' + (values.length > 1 ? ymd(end) : "พบราคาครั้งแรก") +
    '</text></svg></section>'
}

function detailPage() {
  const m = db.models.find(m => refKey(m) === params);
  if (!m) return '<p>ไม่พบโมเดลนี้ในข้อมูลล่าสุด</p>';
  $("title").innerHTML = link(m.display_name, m.provenance.display_name, m.vendor);
  $("eyebrow").innerHTML = '<a href="#models">← ตารางโมเดล</a>';
  const entries = ["model_id", "display_name", "aliases", "category", "lifecycle", "context_window",
    "max_input_tokens", "max_output_tokens", "knowledge_cutoff", "reasoning"
  ].map(k => [names[k], field(m, k)]);
  if (deprecationFields.some(k => m[k])) {
    for (const key of deprecationFields) {
      entries.push([names[key], deprecationCell(key, m[key], m.provenance[key], m.vendor)]);
    }
  }
  if (m.reasoning.status === "ok") entries.push(["Thinking control", cell(m.reasoning.control, m.provenance
    .reasoning)]);
  if (m.reasoning.budget_range) entries.push(["Thinking budget", cell(txt(m.reasoning.budget_range), m
    .provenance.reasoning)]);
  for (const [mode, v] of Object.entries(m.max_output_tokens_by_mode || {})) {
    entries.push([mode, cell(v, m.provenance["max_output_tokens_by_mode." + mode] || m.provenance
      .max_output_tokens, money(v))])
  }
  for (const k of ["context_window", "max_input_tokens", "max_output_tokens", "reasoning"]) {
    for (const c of m[k].choices || []) entries.push([names[k] + " · หลักฐาน", cell(txt(c.value), c
      .evidence)])
  }
  const cutoff=m.knowledge_cutoff;
  const audits = (m.cutoff_checks || []).map(s => ({
    source: s.source, reason: s.reason,
    proof: s.evidence || {source_url:s.url,raw_sha256:s.sha,fetched_at:s.fetched_at,locator:s.locator}
  }));
  const details = entries.map(([k, v]) => ({
    vendor: m.vendor,
    cells: {
      field: cell(k),
      value: v,
      cutoff_status:cell(k===names.knowledge_cutoff?cutoff.status:null),
      precision:cell(k===names.knowledge_cutoff?cutoff.values?.map(x=>x.precision).join(", "):null),
      kind:cell(k===names.knowledge_cutoff?cutoff.values?.map(x=>x.kind).join(", "):null),
      reason:k===names.knowledge_cutoff ?
        {...cell(m.cutoff_reason), sources: audits.map(s => s.proof)} : cell(null)
    }
  }));
  const checks=audits.map(s=>link(s.reason ? s.source + " · " + s.reason : s.source,
    s.proof,m.vendor)).join("<br>");
  const pkeys = ["component", "service_tier", "amount_usd", "unit", "condition", "region", "effective_from",
    "effective_to", "raw_label", "raw_unit", "raw_value", "free_tier", "status"
  ];
  const prices = m.prices.flatMap(p => [p, ...(p.choices || [])]).map(p => {
    const r = rowOf({
      ...p,
      vendor: m.vendor
    }, pkeys, Object.fromEntries(pkeys.filter(k => k !== "status").map(k => [k, p.evidence])));
    if (p.status !== "ok") r.cells.amount_usd = cell(p.status, null, null, muted(p.status));
    return r
  });
  const events = db.events.filter(e => refKey(e) === params);
  return (m.validation.messages.length ? '<div class="notice">' + esc(explain(m.validation.messages)) +
      '</div>' : "") +
    (checks&&m.category==="text"?'<div class="panel pad">เอกสารที่ตรวจสำหรับ Knowledge cutoff · '+checks+'</div>':"")+
    table("detail", "ข้อมูลโมเดล", ["field", "value","cutoff_status","precision","kind","reason"], details, m.vendor) + table("prices", "ราคาและเงื่อนไข",
      pkeys, prices, m.vendor) + chart(events) + eventsTable(events, m.vendor)
}

function changesPage() {
  const keys = ["model_id", "vendor", "change", "field", "old_value", "new_value", "change_pct", "validation",
    "run_id"
  ];
  const rows = db.changes.filter(r => matches(r, ["vendor", "run_id", "change"])).map(r => {
    if (r.field === "knowledge_cutoff") {
      const row = rowOf(r, keys);
      row.cells.field = cell(r.field, null, names[r.field]);
      row.cells.old_value = cutoffCell(r.old_value, r.old_evidence, r.vendor, null, r.previous_observation);
      row.cells.new_value = cutoffCell(r.new_value, r.new_evidence || r.evidence, r.vendor);
      return row;
    }
    if (!deprecationFields.includes(r.field)) return rowOf(r, keys, {
      old_value:r.old_evidence || (r.new_value==null?r.evidence:null), new_value: r.new_value==null?null:r.new_evidence || r.evidence
    });
    const row = rowOf(r, keys);
    row.cells.field = cell(r.field, null, names[r.field]);
    row.cells.old_value = deprecationCell(r.field, r.old_value, r.old_evidence, r.vendor);
    row.cells.new_value = deprecationCell(r.field, r.new_value, r.new_evidence, r.vendor);
    return row;
  });
  return filterBar(select("run_id", "ทุกรอบ", db.runs.map(r => r.run_id)) + select("change",
      "ทุกการเปลี่ยนแปลง", db.changes.map(r => r.change))) +
    table("changes", "รายการที่เปลี่ยน", keys, rows);
}

function runsPage() {
  const keys = ["run_id", "vendor", "status", "started", "finished", "trigger", "models", "warnings",
    "errors"];
  const sourceKeys = ["run_id", "source", "model_ids","status", "fetched_at", "seconds", "error", "redacted", "url","redirect_to"];
  const runs = db.runs.filter(r => matches(r, ["vendor", "run_id"], "started"));
  const ids = new Set(runs.map(r => r.run_id + "/" + r.vendor));
  const rows = db.sources.filter(r => ids.has(r.run_id + "/" + r.vendor)).map(r => {
    const e = {
      source_url: r.url,
      raw_sha256: r.sha,
      fetched_at: r.fetched_at
    };
    return rowOf(r, sourceKeys, {
      url: e
    })
  });
  return filterBar(select("run_id", "ทุกรอบ", db.runs.map(r => r.run_id)), true) + table("runs",
    "ประวัติการทำงาน", keys, runs.map(r => rowOf(r, keys))) + table("sources", "ผลรายแหล่งข้อมูล",
    sourceKeys, rows)
}

function home() {
  const min = Date.now() - 30 * 86400000;
  let html = "";
  for (const [slug, v] of Object.entries(db.vendors)) {
    const last = db.runs.find(r => r.vendor === slug);
    const models = db.models.filter(m => m.vendor === slug);
    const changed = db.changes.filter(r => r.run_id === last?.run_id && r.vendor === slug);
    const prices = db.events.filter(e => e.vendor === slug && Date.parse(e.detected_at) >= min && ["increase",
      "decrease"
    ].includes(e.event));
    const summary = last?.status === "success" && (last.errors || last.warnings) ?
      '<span class="tag warning">ควรตรวจสอบ ' + last.warnings + ' โมเดล · ข้อผิดพลาด ' + last.errors +
      ' รายการ</span> ' : "";
    html += '<section class="panel pad split"><div><h2>' + esc(v.name) + '</h2><small>สำเร็จล่าสุด · ' + date(
      v.last?.finished) + '</small></div><a href="#runs/' + slug + '">' + summary + (last ? tag(last
      .status) : "ยังไม่เริ่มงาน") + ' ดูสถานะ ›</a></section>';
    const count = [
      ["models", "โมเดลทั้งหมด", models.length, "เปิดตารางโมเดล"],
      ["changes", "การเปลี่ยนแปลง", changed.length, "รอบล่าสุด"],
      ["events", "การปรับราคา", prices.length, "30 วันล่าสุด"],
      ["runs", "เอกสารที่ดึงได้", db.sources.filter(s => s.vendor === slug && s.run_id === last?.run_id && s
        .status === 200 && s.source !== "robots").length, "ดูผลรายแหล่ง"]
    ];
    html += '<div class="stats">' + count.map(([dest, title, n, sub]) => '<a href="#' + dest + '/' + slug +
      '">' + title + '<strong>' + n + '</strong><span>' + sub + ' ↗</span></a>').join("") + '</div>';
    const keys = ["model_id", "display_name", "category", "validation", "messages"];
    const rows = models.map(m => rowOf({
      ...m,
      validation: m.validation.result,
      messages: explain(m.validation.messages)
    }, keys, {
      ...m.provenance
    }));
    html += table("overview", "ผลตรวจข้อมูล", keys, rows, slug)
  }
  return html
}

function render() {
  tables = [];
  $("title").textContent = pageNames[page];
  $("eyebrow").textContent = db.demo ? "ข้อมูลทดสอบ · Phase 0" : "ทะเบียนโมเดล / " + Object.values(db.vendors)
    .map(v => v.name).join(", ");
  $("nav").innerHTML = Object.keys(pageNames).slice(0, 5).map((p, i) => '<a href="#' + p + '" class="' + (
      p === page || (page === "detail" && p === "models") ? "selected" : "") +
    '"><svg viewBox="0 0 24 24"><path d="' + icons[i] + '"/></svg>' + pageNames[p] + '</a>').join("");
  const busy = db.busy || db.runs.some(r => r.status === "running");
  $("refresh").disabled = busy;
  $("refresh").textContent = busy ? "กำลังดึงข้อมูล…" : db.demo ? "รันชุดทดสอบ" : filters.vendor ?
    "↻ ดึงข้อมูลรายนี้" : "↻ ดึงข้อมูลทั้งหมด";
  $("freshness").textContent = db.runs.length ? "รอบล่าสุด " + date(db.runs[0].started) : "";
  $("alert").innerHTML = Object.entries(db.vendors).map(([slug, v]) => {
    const last = db.runs.find(r => r.vendor === slug);
    if (!last) return '<div class="notice">ยังไม่มีข้อมูล กดดึงข้อมูลทั้งหมดเพื่อเริ่มต้น</div>';
    if (["success", "running"].includes(last.status)) return "";
    return '<div class="notice">' + esc(v.name) + " · " + esc(label(last.status)) + (v.last ?
      " · ใช้ข้อมูลเก่า ณ " + date(v.last.finished) : " · ยังไม่มีข้อมูลที่อ่านได้") + '</div>'
  }).join("");
  $("view").innerHTML = ({
    home,
    models: modelsPage,
    events: eventsPage,
    detail: detailPage,
    runs: runsPage,
    changes: changesPage
  })[page]()
}

function route() {
  const parts = location.hash.slice(1).split("/");
  page = Object.hasOwn(pageNames, parts[0]) ? parts[0] : "home";
  params = decodeURIComponent(parts[1] || "");
  filters = {};
  pageIdx = {};
  sorting = {};
  if (Object.hasOwn(db.vendors, params)) filters.vendor = params;
  if (page === "events") filters.from = ymd((db.demo && db.events.length ? Date.parse(db.events[0]
    .detected_at) : Date.now()) - 30 * 86400000);
  if (page === "changes") filters.run_id = db.runs.find(r => !filters.vendor || r.vendor === filters.vendor)
    ?.run_id;
  render()
}

function tooltip(e) {
  const tip = $("tooltip"),
    a = e.target.closest?.("[data-tip]");
  tip.hidden = !a;
  if (!a) return;
  tip.textContent = a.dataset.tip;
  const box = a.getBoundingClientRect();
  tip.style.left = Math.min(box.left, innerWidth - tip.offsetWidth - 10) + "px";
  tip.style.top = Math.max(5, Math.min(box.bottom + 6, innerHeight - tip.offsetHeight - 8)) + "px"
}
for (const name of ["focusin", "mouseover"]) document.addEventListener(name, tooltip);
for (const name of ["focusout", "mouseout", "scroll"]) document.addEventListener(name, () => $("tooltip")
  .hidden = true, true);
document.addEventListener("click", ev => {
  const btn = ev.target.closest("[data-action]");
  if (!btn) {
    const tr = ev.target.closest("tr[data-href]");
    if (tr && !ev.target.closest("a")) location.hash = tr.dataset.href;
    return
  }
  const {
    action,
    key
  } = btn.dataset, t = tables[btn.dataset.table];
  if (action === "csv") return saveCSV(t);
  if (action === "columns") filters.columns = !filters.columns;
  if (action === "sort") sorting[t.id] = {
    k: key,
    dir: sorting[t.id]?.k === key ? -sorting[t.id].dir : 1
  };
  if (action === "next" || action === "prev") pageIdx[t.id] = (pageIdx[t.id] || 0) + (action === "next" ?
    1 : -1);
  render()
});
document.addEventListener("change", e => {
  const el = e.target;
  if (el.dataset.filter) filters[el.dataset.filter] = el.value;
  else if (el.dataset.col) el.checked ? visible.add(el.dataset.col) : visible.delete(el.dataset.col);
  else return;
  pageIdx = {};
  render()
});
document.addEventListener("input", e => {
  if (e.target.id !== "query") return;
  filters.q = e.target.value;
  pageIdx = {};
  const pos = e.target.selectionStart;
  render();
  $("query").focus();
  $("query").setSelectionRange(pos, pos)
});
let poll;
async function load() {
  clearTimeout(poll);
  try {
    const res = await fetch("/catalog");
    const first = !db;
    db = await res.json();
    if (first) route();
    else render();
    if (db.busy || db.runs.some(r => r.status === "running")) poll = setTimeout(load, 2200)
  } catch (err) {
    $("alert").textContent = "อ่านข้อมูลไม่สำเร็จ โปรดลองอีกครั้ง";
    console.error(err)
  }
}
$("refresh").onclick = async () => {
  $("refresh").disabled = true;
  const res = await fetch("/run" + (filters.vendor ? "?vendor=" + encodeURIComponent(filters.vendor) :
    ""), {
      method: "POST",
      headers: {
        "X-Local-Run": "1"
      }
    });
  await load();
  if (!res.ok && res.status !== 409) $("alert").textContent = "เริ่มงานไม่ได้"
};
window.addEventListener("hashchange", route);
load();
