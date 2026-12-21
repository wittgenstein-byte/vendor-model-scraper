import { esc } from "../format.js";

export function renderIsolated(title, renderFn, { onError } = {}) {
  try {
    return renderFn();
  } catch (err) {
    if (onError) onError(title, err);
    const detail = err?.message || String(err);
    return (
      `<section class="panel panel-error" role="alert" data-error-boundary="${esc(title)}">` +
      `<div class="bar"><h2>${esc(title)}</h2>` +
      `<button type="button" data-action="retry-load">ลองโหลดใหม่</button></div>` +
      `<div class="pad"><p>แสดงส่วนนี้ไม่ได้เนื่องจากข้อมูลไม่สมบูรณ์</p>` +
      `<small class="panel-error-meta">${esc(detail)}</small></div>` +
      `</section>`
    );
  }
}
