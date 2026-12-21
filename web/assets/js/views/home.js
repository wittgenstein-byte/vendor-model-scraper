import { renderFilterBar, vendorStatus } from "../components/filters.js";
import { renderIsolated } from "../components/boundary.js";
import { buildRow } from "../components/cells.js";
import { renderTable } from "../components/table.js";
import { DAY_MS } from "../constants.js";
import { detailHash, esc, explainValidation, formatThaiDate, tag } from "../format.js";

function renderDirectory(directory) {
  if (!directory) return "";
  const providers = Object.values(directory);
  const items = providers.map((provider) => {
    const reference = provider.mode === "reference_only";
    const status = vendorStatus(provider.mode);
    const links = reference ? [["models", "โมเดล"], ["pricing", "ราคา"]].map(([key, title]) =>
      `<a href="${esc(provider[key])}" target="_blank" rel="noopener noreferrer"
        aria-label="${esc(provider.name)} · ${title}">${title} ↗</a>`,
    ).join(" · ") : "";
    return `<li data-mode="${esc(provider.mode)}"><strong>${esc(provider.name)}</strong>
      <small class="overview-note">${status}</small>${links}</li>`;
  }).join("");
  return `<section class="panel provider-directory" aria-label="รายชื่อผู้ให้บริการ">
    <h2>ผู้ให้บริการทั้งหมด ${providers.length} ราย</h2><ul>${items}</ul></section>`;
}

export function renderHomeView(state, ctx) {
  const db = state.catalog;
  const min = ctx.nowMs - 30 * DAY_MS;
  const { filters } = state;
  const bar = renderFilterBar("", false, { filters, vendors: db.directory ?? db.vendors });
  const vendorEntries = Object.entries(db.vendors).filter(
    ([slug]) => !filters.vendor || filters.vendor === slug,
  );
  const cards = [];

  for (const [slug, v] of vendorEntries) {
    cards.push(
      renderIsolated(
        v.name,
        () => {
          const last = db.runs.find((r) => r.vendor === slug);
          const models = db.models.filter((m) => m.vendor === slug);
          const changed = db.changes.filter(
            (r) => r.run_id === last?.run_id && r.vendor === slug,
          );
          const prices = db.events.filter(
            (e) =>
              e.vendor === slug &&
              Date.parse(e.detected_at) >= min &&
              (e.event === "increase" || e.event === "decrease"),
          );
          const docsOk = db.sources.filter(
            (s) =>
              s.vendor === slug &&
              s.run_id === last?.run_id &&
              s.status === 200 &&
              s.source !== "robots",
          ).length;
          const issueParts = [];
          if (last?.status === "success") {
            if (last.warnings) issueParts.push(`เตือน ${last.warnings}`);
            if (last.errors) issueParts.push(`ผิดพลาด ${last.errors}`);
          }
          const summary = issueParts.length
            ? `<span class="tag warning">${esc(issueParts.join(" · "))}</span>`
            : "";
          const metrics = [
            ["models", "โมเดลทั้งหมด", models.length, "ตารางโมเดล"],
            ["changes", "การเปลี่ยนแปลง", changed.length, "รอบล่าสุด"],
            ["events", "การปรับราคา", prices.length, "30 วันล่าสุด"],
            ["runs", "เอกสารที่ดึงได้", docsOk, "ผลรายแหล่ง"],
          ];
          return (
            `<article class="panel vendor-card">` +
            `<div class="vendor-card-head">` +
            `<div class="vendor-card-top"><h2>${esc(v.name)}</h2>` +
            `${last ? tag(last.status) : '<span class="tag warning">ยังไม่เริ่มงาน</span>'}</div>` +
            `<div class="vendor-card-meta"><small>สำเร็จล่าสุด · ${formatThaiDate(v.last?.finished)}</small>${summary}</div>` +
            `</div>` +
            `<div class="vendor-metrics">` +
            metrics
              .map(
                ([dest, title, n, sub]) =>
                  `<a class="vendor-metric" href="#${dest}/${esc(slug)}">` +
                  `<span class="vendor-metric-label">${esc(title)}</span>` +
                  `<strong>${n.toLocaleString()}</strong>` +
                  `<span class="vendor-metric-sub">${esc(sub)} ↗</span></a>`,
              )
              .join("") +
            `</div>` +
            `<div class="vendor-card-foot">` +
            `<a href="#models/${esc(slug)}">เปิดตารางโมเดล ›</a>` +
            `<a href="#runs/${esc(slug)}">ดูสถานะการทำงาน ›</a>` +
            `</div></article>`
          );
        },
        { onError: ctx.onError },
      ),
    );
  }

  const overviewTable = renderIsolated(
    "ผลตรวจข้อมูล",
    () => {
      const keys =
        vendorEntries.length > 1
          ? ["model_id", "vendor", "display_name", "category", "validation", "messages"]
          : ["model_id", "display_name", "category", "validation", "messages"];
      const models = db.models.filter((m) => !filters.vendor || m.vendor === filters.vendor);
      const rows = models.map((m) => {
        const row = buildRow(
          {
            ...m,
            validation: m.validation.result,
            messages: explainValidation(m.validation.messages),
          },
          keys,
          m.provenance,
          ctx,
        );
        row.href = detailHash(m);
        return row;
      });
      return renderTable(
        {
          id: "overview",
          title:
            vendorEntries.length > 1
              ? `ผลตรวจข้อมูล (${vendorEntries.length} ผู้ให้บริการ)`
              : "ผลตรวจข้อมูล",
          keys,
          rows,
          vendor: vendorEntries.length === 1 ? vendorEntries[0][0] : undefined,
        },
        ctx,
      );
    },
    { onError: ctx.onError },
  );

  return {
    bodyHtml: `${renderDirectory(db.directory)}${bar}<section class="vendor-grid" aria-label="สรุปรายผู้ให้บริการ">${cards.join("")}</section>${overviewTable}`,
  };
}
