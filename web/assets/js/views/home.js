import { renderIsolated } from "../components/boundary.js";
import { buildRow } from "../components/cells.js";
import { renderTable } from "../components/table.js";
import { DAY_MS } from "../constants.js";
import { esc, explainValidation, formatThaiDate, tag } from "../format.js";

export function renderHomeView(state, ctx) {
  const db = state.catalog;
  const min = ctx.nowMs - 30 * DAY_MS;
  const sections = [];

  for (const [slug, v] of Object.entries(db.vendors)) {
    sections.push(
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
          const summary =
            last?.status === "success" && (last.errors || last.warnings)
              ? `<span class="tag warning">ควรตรวจสอบ ${last.warnings} โมเดล · ข้อผิดพลาด ${last.errors} รายการ</span> `
              : "";
          const header =
            `<section class="panel pad split"><div><h2>${esc(v.name)}</h2>` +
            `<small>สำเร็จล่าสุด · ${formatThaiDate(v.last?.finished)}</small></div>` +
            `<a href="#runs/${esc(slug)}">${summary}${last ? tag(last.status) : "ยังไม่เริ่มงาน"} ดูสถานะ ›</a></section>`;
          const count = [
            ["models", "โมเดลทั้งหมด", models.length, "เปิดตารางโมเดล"],
            ["changes", "การเปลี่ยนแปลง", changed.length, "รอบล่าสุด"],
            ["events", "การปรับราคา", prices.length, "30 วันล่าสุด"],
            [
              "runs",
              "เอกสารที่ดึงได้",
              db.sources.filter(
                (s) =>
                  s.vendor === slug &&
                  s.run_id === last?.run_id &&
                  s.status === 200 &&
                  s.source !== "robots",
              ).length,
              "ดูผลรายแหล่ง",
            ],
          ];
          const stats =
            `<div class="stats">` +
            count
              .map(
                ([dest, title, n, sub]) =>
                  `<a href="#${dest}/${esc(slug)}">${esc(title)}<strong>${n}</strong><span>${esc(sub)} ↗</span></a>`,
              )
              .join("") +
            `</div>`;
          const keys = ["model_id", "display_name", "category", "validation", "messages"];
          const rows = models.map((m) =>
            buildRow(
              {
                ...m,
                validation: m.validation.result,
                messages: explainValidation(m.validation.messages),
              },
              keys,
              m.provenance,
              ctx,
            ),
          );
          return (
            header +
            stats +
            renderTable(
              { id: "overview", title: "ผลตรวจข้อมูล", keys, rows, vendor: slug },
              ctx,
            )
          );
        },
        { onError: ctx.onError },
      ),
    );
  }
  return { bodyHtml: sections.join("") };
}
