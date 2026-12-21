import { BANGKOK_OFFSET_MS } from "./constants.js";
import { txt } from "./format.js";

const NUMERIC_CSV_KEYS = new Set(["change_pct", "old_value", "new_value"]);

function encodeCsvCell(value, isNumber = false) {
  let s = txt(value);
  if (!isNumber && /^[=+\-@\t\r]/.test(s)) s = "'" + s;
  return `"${s.replaceAll('"', '""')}"`;
}

export function buildCsv(table) {
  const keys = table.keys;
  const provenance = ["source_url", "fetched_at"].filter((k) => !keys.includes(k));
  const lines = [[...keys, ...provenance].join(",")];
  for (const row of table.rows) {
    const sources = Object.values(row.cells)
      .flatMap((c) => c.sources || [c.e])
      .filter(Boolean);
    const unique = (k) =>
      [...new Set(sources.map((e) => e[k]).filter(Boolean))].join(" | ");
    const values = keys.map((k) => {
      const v = row.cells[k]?.value;
      const isNumber =
        typeof v === "number" ||
        (/^-?\d+(\.\d+)?$/.test(txt(v)) && NUMERIC_CSV_KEYS.has(k));
      return encodeCsvCell(v, isNumber);
    });
    lines.push([...values, ...provenance.map((k) => encodeCsvCell(unique(k)))].join(","));
  }
  return "\ufeff" + lines.join("\r\n") + "\r\n";
}

export function downloadCsv(table, { vendor = "", nowMs = Date.now() } = {}) {
  const csv = buildCsv(table);
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  try {
    const a = document.createElement("a");
    a.href = url;
    const stamp = new Date(nowMs + BANGKOK_OFFSET_MS)
      .toISOString()
      .slice(0, 16)
      .replace(/[-:]/g, "")
      .replace("T", "-");
    a.download = `${table.id}_${vendor || table.vendor || "all"}_${stamp}.csv`;
    a.click();
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }
}
