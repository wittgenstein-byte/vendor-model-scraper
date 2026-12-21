import { esc, formatComponent, label, toThaiYmd } from "../format.js";

export function vendorStatus(mode) {
  if (mode === "reference_only") return "เอกสารอ้างอิงเท่านั้น";
  return mode === "enabled" ? "เปิดใช้งาน" : "ปิดการดึงข้อมูล";
}

function vendorLabel(vendor, slug) {
  return vendor?.mode ? `${vendor.name} · ${vendorStatus(vendor.mode)}` : vendor?.name || slug;
}

export function renderSelect(key, title, values, { filters = {}, vendors = {} } = {}) {
  const unique = [...new Set(values)];
  const options = unique
    .map((v) => {
      const display =
        key === "vendor"
          ? vendorLabel(vendors[v], v)
          : key === "run_id"
            ? String(v).slice(0, 8)
            : key === "component"
              ? formatComponent(v)
              : label(v);
      const selected = filters[key] === v ? "selected" : "";
      return `<option value="${esc(v)}" ${selected}>${esc(display)}</option>`;
    })
    .join("");
  return `<select aria-label="${esc(title)}" data-filter="${esc(key)}"><option value="">${esc(title)}</option>${options}</select>`;
}

export function renderFilterBar(extra = "", dates = false, { filters = {}, vendors = {} } = {}) {
  const period = dates
    ? ["from", "to"]
        .map(
          (k, i) =>
            `<label>${i ? "ถึง" : "ตั้งแต่"} <input type="date" data-filter="${k}" value="${esc(filters[k] || "")}"></label>`,
        )
        .join("")
    : "";
  return `<div class="filters">${renderSelect("vendor", "ทุกผู้ให้บริการ", Object.keys(vendors), { filters, vendors })}${extra}${period}</div>`;
}

export function matchesFilters(item, keys, dateField, filters = {}) {
  for (const key of keys) {
    if (!filters[key]) continue;
    if (key === "event" && filters.event === "adjustments") {
      if (!["increase", "decrease"].includes(item.event)) return false;
    } else if (filters[key] !== item[key]) return false;
  }
  if (!dateField) return true;
  const day = toThaiYmd(item[dateField]);
  if (!day) return false;
  return (!filters.from || day >= filters.from) && (!filters.to || day <= filters.to);
}
