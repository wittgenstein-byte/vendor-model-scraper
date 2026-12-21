import { FIELD_NAMES, PAGE_SIZE } from "../constants.js";
import { esc, txt } from "../format.js";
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
]);

const WRAP_COLS = new Set([
  "condition",
  "basis_evidence",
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
    .map(
      (k) =>
        `<th class="${columnClass(k)}"><button type="button" data-action="sort" data-table="${index}" data-key="${esc(k)}">${esc(FIELD_NAMES[k] || k)}${sort?.k === k ? (sort.dir > 0 ? " ↑" : " ↓") : ""}</button></th>`,
    )
    .join("");

  const body = sorted
    .slice(start, start + PAGE_SIZE)
    .map((r) => {
      const allowed = ctx.domainsOf ? ctx.domainsOf(r.vendor) : [];
      const rowAttr = r.href ? ` data-href="${esc(r.href)}"` : "";
      const tds = keys
        .map(
          (k) =>
            `<td class="${columnClass(k)}${r.href ? " open" : ""}">${showCell(r.cells[k], allowed)}</td>`,
        )
        .join("");
      return `<tr${rowAttr}>${tds}</tr>`;
    })
    .join("");

  const content = total
    ? `<div class="grid"><table class="data-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`
    : `<div class="empty">ไม่มีข้อมูลในช่วงที่เลือก</div>`;

  const pager =
    total > PAGE_SIZE
      ? `<div class="pager split"><button type="button" data-action="prev" data-table="${index}" ${page === 0 ? "disabled" : ""}>ก่อนหน้า</button>หน้า ${page + 1} / ${Math.ceil(total / PAGE_SIZE)}<button type="button" data-action="next" data-table="${index}" ${start + PAGE_SIZE >= total ? "disabled" : ""}>ถัดไป</button></div>`
      : "";

  return (
    `<section class="panel"><div class="bar"><h2>${esc(title)} <small> · ${total.toLocaleString()} รายการ</small></h2>` +
    `<button type="button" data-action="csv" data-table="${index}">↓ Export CSV</button></div>` +
    content +
    pager +
    `</section>`
  );
}
