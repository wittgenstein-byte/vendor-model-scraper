function repeat(count, fn) {
  let out = "";
  for (let i = 0; i < count; i += 1) out += fn(i);
  return out;
}

function skelStrip(count = 4) {
  return (
    '<div class="skel-strip" aria-hidden="true">' +
    repeat(
      count,
      () =>
        '<div class="skel-cell">' +
        '<div class="skel-bar skel-bar-sm"></div>' +
        '<div class="skel-bar skel-bar-lg"></div>' +
        '<div class="skel-bar skel-bar-sm"></div>' +
        "</div>",
    ) +
    "</div>"
  );
}

function skelGrid(count = 8) {
  return (
    '<div class="skel-grid" aria-hidden="true">' +
    repeat(
      count,
      () =>
        '<div class="skel-cell">' +
        '<div class="skel-bar"></div>' +
        '<div class="skel-bar skel-bar-sm"></div>' +
        "</div>",
    ) +
    "</div>"
  );
}

function skelChart() {
  return (
    '<div class="skel-chart" aria-hidden="true">' +
    '<div class="skel-bar skel-bar-sm"></div>' +
    '<div class="skel-bar skel-bar-lg"></div>' +
    "</div>"
  );
}

function skelRow(cols = 5, header = false) {
  return (
    `<div class="skel-row${header ? " skel-row-head" : ""}">` +
    repeat(cols, (idx) => {
      const mod =
        idx === 0
          ? " skel-bar-lg"
          : idx === cols - 1
            ? " skel-bar-num"
            : idx % 2 === 1
              ? " skel-bar-sm"
              : "";
      return `<div class="skel-bar${mod}"></div>`;
    }) +
    "</div>"
  );
}

function skelTable(rows = 8, cols = 5) {
  return (
    '<div class="skel-table" aria-hidden="true">' +
    skelRow(cols, true) +
    repeat(rows, () => skelRow(cols, false)) +
    "</div>"
  );
}

function skelFilterBar(items = 4) {
  return (
    '<div class="skel-strip" aria-hidden="true">' +
    repeat(
      items,
      (idx) =>
        `<div class="skel-cell"><div class="skel-bar${idx === 0 ? " skel-bar-lg" : " skel-bar-sm"}"></div></div>`,
    ) +
    "</div>"
  );
}

export function renderSkeletonView(page = "home") {
  let inner;
  switch (page) {
    case "models":
      inner = skelFilterBar(4) + skelTable(10, 6);
      break;
    case "events":
      inner = skelStrip(4) + skelChart() + skelTable(8, 6);
      break;
    case "changes":
      inner = skelStrip(4) + skelTable(8, 5);
      break;
    case "runs":
      inner = skelStrip(4) + skelTable(4, 6) + skelTable(6, 6);
      break;
    case "detail":
      inner = skelStrip(4) + skelTable(8, 3) + skelChart() + skelTable(5, 5);
      break;
    case "home":
    default:
      inner = skelStrip(4) + skelGrid(8) + skelTable(8, 5);
      break;
  }
  return `<div class="skeleton-shell" role="status" aria-busy="true" aria-label="กำลังโหลดข้อมูล">${inner}</div>`;
}
