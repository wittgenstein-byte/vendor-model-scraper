import { FIELD_DESCRIPTIONS, FIELD_NAMES, PAGE_SIZE } from "../constants.js";
import { esc, txt } from "../format.js";
import { icon } from "../icons.js";
import { showCell } from "./cells.js";

const NUMERIC_COLS = new Set([
  "input",
  "output",
  "cache_read",
  "amount_usd",
  "old_amount_usd",
  "new_amount_usd",
  "change_pct",
  "context_window",
  "max_input_tokens",
  "max_output_tokens",
  "models",
  "warnings",
  "errors",
  "seconds",
]);

const WRAP_COLS = new Set([
  "condition",
  "basis_evidence",
  "old_basis_evidence",
  "new_basis_evidence",
  "value",
  "raw_value",
  "old_value",
  "new_value",
  "free_tier",
  "messages",
]);

function columnClass(key) {
  if (key === "model_id") return "pin";
  if (NUMERIC_COLS.has(key)) return "num";
  if (WRAP_COLS.has(key)) return "wrap";
  return "";
}

export function renderTable({ id, title, keys, rows, vendor }, ctx) {
  const sort = ctx.sorting?.[id];
  const sorted = [...rows];
  if (sort) {
    sorted.sort(
      (a, b) =>
        sort.dir *
        txt(a.cells[sort.k]?.value).localeCompare(txt(b.cells[sort.k]?.value), "en", {
          numeric: true,
        }),
    );
  }
  const index = ctx.registerTable({ id, keys, rows: sorted, vendor });
  const total = sorted.length;
  const page = ctx.pageIdx?.[id] || 0;
  const start = page * PAGE_SIZE;

  const head = keys
    .map((k) => {
      const colLabel = FIELD_NAMES[k] || k;
      const desc = FIELD_DESCRIPTIONS?.[k] || "";
      const isSorted = sort?.k === k;
      const ariaSort = isSorted ? (sort.dir > 0 ? "ascending" : "descending") : "none";
      const sortIcon = isSorted
        ? icon(sort.dir > 0 ? "arrow-up" : "arrow-down", { size: 13 })
        : icon("arrow-up-down", { size: 13 });
      const hint = desc
        ? `<button type="button" class="th-hint" data-tip="${esc(desc)}" aria-label="${esc(`คำอธิบาย ${colLabel}: ${desc}`)}">${icon("help-circle", { size: 12 })}</button>`
        : "";
      const colCls = columnClass(k);
      const clsAttr = colCls ? ` class="${colCls}"` : "";
      return (
        `<th scope="col"${clsAttr} aria-sort="${ariaSort}">` +
        `<span class="th-wrap">` +
        `<button type="button" class="th-sort" data-action="sort" data-table="${index}" data-key="${esc(k)}">` +
        `<span>${esc(colLabel)}</span>${sortIcon}</button>${hint}` +
        `</span></th>`
      );
    })
    .join("");

  const body = sorted
    .slice(start, start + PAGE_SIZE)
    .map((r) => {
      const allowed = ctx.domainsOf ? ctx.domainsOf(r.vendor) : [];
      const rowAttr = r.href ? ` data-href="${esc(r.href)}"` : "";
      const tds = keys
        .map((k) => {
          const cls = `${columnClass(k)}${r.href ? " open" : ""}`.trim();
          return `<td${cls ? ` class="${cls}"` : ""}>${showCell(r.cells[k], allowed)}</td>`;
        })
        .join("");
      return `<tr${rowAttr}>${tds}</tr>`;
    })
    .join("");

  const content = total
    ? `<div class="grid"><table class="data-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`
    : `<div class="empty">${icon("info", { size: 15 })}<span>ไม่มีข้อมูลในช่วงที่เลือก</span></div>`;

  const totalPages = Math.ceil(total / PAGE_SIZE);
  const pager =
    total > PAGE_SIZE
      ? `<div class="pager split">` +
        `<button type="button" data-action="prev" data-table="${index}" ${page === 0 ? "disabled" : ""}>${icon("chevron-left", { size: 14 })}<span>ก่อนหน้า</span></button>` +
        `<span>หน้า ${page + 1} / ${totalPages} · ${start + 1}–${Math.min(start + PAGE_SIZE, total)} จาก ${total.toLocaleString()}</span>` +
        `<button type="button" data-action="next" data-table="${index}" ${start + PAGE_SIZE >= total ? "disabled" : ""}><span>ถัดไป</span>${icon("chevron-right", { size: 14 })}</button>` +
        `</div>`
      : "";

  return (
    `<section class="panel"><div class="bar"><h2>${esc(title)} <small>· ${total.toLocaleString()} รายการ</small></h2>` +
    `<button type="button" data-action="csv" data-table="${index}">${icon("download", { size: 14 })}<span>Export CSV</span></button></div>` +
    content +
    pager +
    `</section>`
  );
}
