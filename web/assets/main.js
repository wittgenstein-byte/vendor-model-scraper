import { createCatalogApi } from "./js/api.js";
import { renderIsolated } from "./js/components/boundary.js";
import { renderSkeletonView } from "./js/components/skeleton.js";
import { NAV_ICON_NAMES, NAV_PAGES, PAGE_NAMES, POLL_INTERVAL_MS } from "./js/constants.js";
import { downloadCsv } from "./js/csv.js";
import { esc, formatThaiDate, label, refKey } from "./js/format.js";
import { icon } from "./js/icons.js";
import { normalizeCatalog } from "./js/schema.js";
import { createStore, parseRouteHash } from "./js/store.js";
import { mountTooltip } from "./js/tooltip.js";
import { renderChangesView } from "./js/views/changes.js";
import { renderDetailView } from "./js/views/detail.js";
import { renderEventsView } from "./js/views/events.js";
import { renderHomeView, renderOverviewResults } from "./js/views/home.js";
import { MODEL_COLUMNS, renderModelsTable, renderModelsView } from "./js/views/models.js";
import { renderRunsView } from "./js/views/runs.js";

const VIEWS = Object.freeze({
  home: renderHomeView,
  models: renderModelsView,
  events: renderEventsView,
  detail: renderDetailView,
  runs: renderRunsView,
  changes: renderChangesView,
});

const $ = (id) => document.getElementById(id);

$("nav-toggle").addEventListener("click", event => {
  const sidebar = $("sidebar");
  sidebar.hidden = !sidebar.hidden;
  event.currentTarget.setAttribute("aria-expanded", String(!sidebar.hidden));
  const label = sidebar.hidden ? "แสดงเมนู" : "ซ่อนเมนู";
  event.currentTarget.setAttribute("aria-label", label);
  event.currentTarget.title = label;
});

const store = createStore();
const api = createCatalogApi();
mountTooltip($("tooltip"));

let pollTimer = null;
let loadController = null;

function logBoundaryError(section, err) {
  console.error(`[UI boundary] ${section}`, err);
}

function buildRenderContext(catalog, tableList) {
  const modelsByKey = new Map();
  for (const m of catalog.models) {
    modelsByKey.set(refKey(m), m);
  }
  const state = store.get();
  return {
    nowMs: Date.now(),
    sorting: state.sorting,
    pageIdx: state.pageIdx,
    modelsByKey,
    domainsOf: (vendor) => catalog.vendors[vendor]?.domains || [],
    catalogPageOf: (vendor) => catalog.vendors[vendor]?.catalog_page || null,
    vendorName: (vendor) => catalog.vendors[vendor]?.name || vendor,
    registerTable(table) {
      const idx = tableList.length;
      tableList.push(table);
      return idx;
    },
    onError: logBoundaryError,
  };
}

function renderAlerts(state) {
  const notices = [];
  if (state.actionError) {
    notices.push(
      `<div class="notice notice-error">${icon("x-circle", { size: 15 })}<span>${esc(state.actionError)}</span></div>`,
    );
  }
  if (state.loadError) {
    notices.push(
      `<div class="notice notice-error">${icon("x-circle", { size: 15 })}<span>${esc(state.loadError)}</span></div>`,
    );
  }
  const db = state.catalog;
  if (db) {
    const entries = Object.entries(db.vendors);
    const missing = [];
    for (const [slug, v] of entries) {
      const last = db.runs.find((r) => r.vendor === slug);
      if (!v.last && (!last || last.status === "running" || last.status === "success")) {
        missing.push(v.name);
      } else if (last && last.status !== "success" && last.status !== "running") {
        notices.push(
          `<div class="notice">${icon("alert-triangle", { size: 15 })}<span>${esc(v.name)} · ${esc(label(last.status))}` +
            (v.last
              ? ` · ใช้ข้อมูลเก่า ณ ${esc(formatThaiDate(v.last.finished))}`
              : " · ยังไม่มีข้อมูลที่อ่านได้") +
            "</span></div>",
        );
      }
    }
    if (missing.length === entries.length && entries.length > 0) {
      notices.push(
        `<div class="notice">${icon("info", { size: 15 })}<span>ยังไม่มีข้อมูล กดดึงข้อมูลทั้งหมดเพื่อเริ่มต้น</span></div>`,
      );
    } else if (missing.length > 0) {
      notices.push(
        `<div class="notice">${icon("info", { size: 15 })}<span>ยังไม่มีข้อมูลสำหรับ ${esc(missing.join(", "))} · กดดึงข้อมูลเพื่อเริ่มต้น</span></div>`,
      );
    }
  }
  return notices.join("");
}

function renderNav(page) {
  const nav = $("nav");
  if (!nav) return;
  nav.innerHTML = NAV_PAGES.map((p, i) => {
    const selected = p === page || (page === "detail" && p === "models");
    const attrs = selected ? ' class="selected" aria-current="page"' : "";
    return (
      `<a href="#${p}"${attrs}>` +
      icon(NAV_ICON_NAMES[i], { size: 17 }) +
      `<span>${esc(PAGE_NAMES[p])}</span></a>`
    );
  }).join("");
}

function renderChrome(state) {
  const db = state.catalog;
  const titleEl = $("title");
  const eyebrowEl = $("eyebrow");
  const refreshEl = $("refresh");
  const freshnessEl = $("freshness");
  const alertEl = $("alert");

  renderNav(state.page);
  if (titleEl) titleEl.textContent = PAGE_NAMES[state.page] || PAGE_NAMES.home;
  if (eyebrowEl && db) {
    const vendorNames = Object.values(db.vendors).map((v) => v.name);
    eyebrowEl.textContent = db.demo
      ? `ข้อมูลทดสอบ · Phase 0${vendorNames.length > 1 ? ` · ${vendorNames.length} ผู้ให้บริการ` : ""}`
      : vendorNames.length > 1
        ? `ทะเบียนโมเดล · เปิดใช้งาน ${vendorNames.length} ผู้ให้บริการ`
        : "ทะเบียนโมเดล · " + vendorNames.join(", ");
  }
  const busy = Boolean(
    state.refreshing || db?.busy || db?.runs?.some((r) => r.status === "running"),
  );
  if (refreshEl) {
    const inactive = Boolean(state.filters.vendor && db && !db.vendors?.[state.filters.vendor]);
    refreshEl.disabled = Boolean(busy || inactive);
    const refreshIcon = inactive
      ? icon("ban", { size: 15 })
      : icon("refresh-cw", { size: 15, className: busy ? "is-spinning" : "" });
    const refreshLabel = busy
      ? "กำลังดึงข้อมูล…"
      : inactive
        ? "ปิดการดึงข้อมูล"
        : db?.demo
          ? "รันชุดทดสอบ"
          : state.filters.vendor
            ? "ดึงข้อมูลรายนี้"
            : "ดึงข้อมูลทั้งหมด";
    refreshEl.innerHTML = `${refreshIcon}<span>${esc(refreshLabel)}</span>`;
  }
  if (freshnessEl) {
    freshnessEl.innerHTML = db?.runs?.length
      ? `${icon("clock", { size: 13 })}<span>รอบล่าสุด ${esc(formatThaiDate(db.runs[0].started))}</span>`
      : "";
  }
  if (alertEl) alertEl.innerHTML = renderAlerts(state);
}

let historyRequest;

function syncPriceHistory(state, refs) {
  const key = JSON.stringify([state.page, refs]);
  if (historyRequest?.key === key && historyRequest.catalog === state.catalog) {
    return historyRequest.result;
  }
  historyRequest?.controller.abort();
  historyRequest = null;
  if (!refs.length) return null;

  const request = {
    key, catalog: state.catalog, controller: new AbortController(), result: null,
  };
  historyRequest = request;
  const signal = request.controller.signal;
  if (state.page === "events") {
    api.fetchPriceCandidates(refs, signal).then(
      result => {
        if (historyRequest !== request) return;
        request.candidates = result;
        renderApp();
      },
      error => {
        if (historyRequest !== request || error?.name === "AbortError") return;
        request.candidates = { error: true };
        renderApp();
      },
    );
  }
  const response = refs.length === 1 ? api.fetchPriceHistory(refs[0], signal) :
    Promise.all(refs.map(ref => api.fetchPriceHistory(ref, signal, true)));
  response.then(
    (result) => {
      if (historyRequest !== request) return;
      request.result = result;
      renderApp();
    },
    (error) => {
      if (historyRequest !== request || error?.name === "AbortError") return;
      request.result = { error: true };
      renderApp();
    },
  );
  return null;
}

function renderApp() {
  const state = store.get();
  renderChrome(state);
  const viewEl = $("view");
  if (!viewEl) return;
  if (!state.catalog) {
    viewEl.innerHTML = state.loadError
      ? renderIsolated(
          PAGE_NAMES[state.page] || PAGE_NAMES.home,
          () => {
            throw new Error(state.loadError);
          },
          { onError: logBoundaryError },
        )
      : renderSkeletonView(state.page);
    return;
  }

  store.ensureVisibleCols(MODEL_COLUMNS);
  const tableList = [];
  const ctx = buildRenderContext(state.catalog, tableList);
  const refs = state.page === "detail" ? [state.params] :
    state.page === "events" ? state.filters.historyModels || [] : [];
  ctx.historyRefs = refs.filter(ref => ctx.modelsByKey.has(ref));
  ctx.priceHistory = syncPriceHistory(state, ctx.historyRefs);
  ctx.candidates = historyRequest?.candidates;
  const viewFn = VIEWS[state.page] || VIEWS.home;

  let result;
  try {
    result = viewFn(state, ctx);
  } catch (err) {
    logBoundaryError(PAGE_NAMES[state.page] || state.page, err);
    result = {
      bodyHtml: renderIsolated(
        PAGE_NAMES[state.page] || state.page,
        () => {
          throw err;
        },
        { onError: logBoundaryError },
      ),
    };
  }

  store.setTables(tableList);
  if (result.titleHtml != null && $("title")) $("title").innerHTML = result.titleHtml;
  if (result.eyebrowHtml != null && $("eyebrow")) $("eyebrow").innerHTML = result.eyebrowHtml;
  viewEl.innerHTML = result.bodyHtml;
}

function patchOverviewResults() {
  const state = store.get();
  const slot = document.querySelector('[data-slot="overview-results"]');
  if (!slot || !state.catalog) return;
  renderChrome(state);
  const ctx = buildRenderContext(state.catalog, []);
  slot.innerHTML = renderIsolated("ภาพรวม", () => renderOverviewResults(state, ctx), {
    onError: logBoundaryError,
  });
}

function patchModelsTable() {
  const slot = document.querySelector('[data-slot="models-table"]');
  const state = store.get();
  if (!slot || !state.catalog || state.page !== "models") {
    renderApp();
    return;
  }
  const tableList = [];
  const ctx = buildRenderContext(state.catalog, tableList);
  slot.innerHTML = renderIsolated("ตารางโมเดล", () => renderModelsTable(state, ctx), {
    onError: logBoundaryError,
  });
  store.setTables(tableList);
}

function applyRoute() {
  const state = store.get();
  const prevPage = state.page;
  const nextRoute = parseRouteHash(location.hash, state.catalog);
  store.setRoute(nextRoute, window.scrollY || 0);
  renderApp();
  const restoreY = store.consumeRestoreScroll();
  if (restoreY != null) window.scrollTo(0, restoreY);
  else if (prevPage !== nextRoute.page) window.scrollTo(0, 0);
}

async function load() {
  clearTimeout(pollTimer);
  if (loadController) loadController.abort();
  loadController = new AbortController();
  const signal = loadController.signal;

  try {
    const raw = await api.fetchCatalog({ signal });
    const first = !store.get().catalog;
    store.setCatalog(normalizeCatalog(raw));
    if (first) applyRoute();
    else renderApp();
    const db = store.get().catalog;
    if (db.busy || db.runs.some((r) => r.status === "running")) {
      pollTimer = setTimeout(load, POLL_INTERVAL_MS);
    }
  } catch (err) {
    if (err?.name === "AbortError") return;
    store.setLoadError(err?.message || "อ่านข้อมูลไม่สำเร็จ โปรดลองอีกครั้ง");
    renderApp();
    console.error(err);
  } finally {
    if (loadController?.signal === signal) loadController = null;
  }
}

async function handleRefresh() {
  const state = store.get();
  if (state.filters.vendor && !state.catalog?.vendors?.[state.filters.vendor]) return;
  store.setRefreshing(true);
  store.setActionError(null);
  renderChrome(store.get());
  try {
    const outcome = await api.triggerRun({ vendor: state.filters.vendor });
    await load();
    if (!outcome.ok && !outcome.busy) {
      store.setActionError("เริ่มงานไม่ได้");
      renderChrome(store.get());
    }
  } catch (err) {
    store.setActionError(err?.message || "เริ่มงานไม่ได้");
    console.error(err);
  } finally {
    store.setRefreshing(false);
    renderChrome(store.get());
  }
}

function openPriceDay(point) {
  const groups = point.closest(".chart-panel").querySelectorAll(".price-change-group");
  let first;
  for (const group of groups) {
    group.open = group.dataset.day === point.dataset.day;
    if (group.open && !first) first = group.querySelector("summary");
  }
  first?.focus({ preventScroll: true });
  first?.scrollIntoView({ block: "start" });
}

document.addEventListener("keydown", ev => {
  if (ev.key !== "Enter" && ev.key !== " ") return;
  const point = ev.target.closest?.('[data-action="open-price-day"]');
  if (point) {
    ev.preventDefault();
    openPriceDay(point);
  }
});

document.addEventListener("click", (ev) => {
  const target = ev.target instanceof Element ? ev.target : ev.target?.parentElement;
  const btn = target?.closest?.("[data-action]");
  if (!btn) {
    const tr = target?.closest?.("tr[data-href]");
    if (tr && !target?.closest?.("a, button, input, select, label, summary, [tabindex]")) {
      location.hash = tr.dataset.href;
    }
    return;
  }
  const { action, key } = btn.dataset;
  if (action === "open-price-day") {
    openPriceDay(btn);
    return;
  }
  if (action === "retry-load") {
    store.setActionError(null);
    store.setLoadError(null);
    if (!store.get().catalog) renderApp();
    load();
    return;
  }
  const state = store.get();
  if (action === "remove-history-model") {
    store.setFilter("historyModels", state.filters.historyModels.filter(ref => ref !== key));
    renderApp();
    return;
  }
  if (action === "overview-insight" || action === "overview-page") {
    if (action === "overview-insight") {
      store.setFilter("insight", state.filters.insight === key ? "" : key);
    } else {
      store.stepPage("overview", key === "next" ? 1 : -1);
    }
    patchOverviewResults();
    const replacement = document.querySelector(`[data-action="${action}"][data-key="${key}"]`);
    if (replacement?.disabled || !replacement) $("query")?.focus();
    else replacement.focus();
    return;
  }
  const table = state.tables[btn.dataset.table];
  if (action === "csv") {
    if (table) downloadCsv(table, { vendor: state.filters.vendor });
    return;
  }
  if (action === "columns") store.toggleColumnsPanel();
  if (action === "sort" && table) store.toggleSort(table.id, key);
  if ((action === "next" || action === "prev") && table) {
    store.stepPage(table.id, action === "next" ? 1 : -1);
  }
  renderApp();
});

document.addEventListener("change", (ev) => {
  const el = ev.target;
  if (el.dataset?.filter) {
    if (el.dataset.filter === "historyModel") {
      if (!el.value) return;
      const refs = store.get().filters.historyModels || [];
      store.setFilter("historyModels", [...new Set([...refs, el.value])]);
    } else {
      store.setFilter(el.dataset.filter, el.value);
      const state = store.get();
      if (state.page === "events" && el.dataset.filter === "vendor" && el.value && state.filters.model_id &&
          !state.catalog.events.some(e => e.vendor === el.value && e.model_id === state.filters.model_id)) {
        store.setFilter("model_id", "");
      }
    }
    if (store.get().page === "home") {
      if (el.dataset.filter === "vendor") renderChrome(store.get());
      patchOverviewResults();
      return;
    }
  } else if (el.dataset?.col) store.toggleColumn(el.dataset.col, el.checked);
  else return;
  renderApp();
});

document.addEventListener("input", (ev) => {
  if (ev.target?.id !== "query") return;
  store.setSearchQuery(ev.target.value);
  if (store.get().page === "home") patchOverviewResults();
  else patchModelsTable();
});

const refreshBtn = $("refresh");
if (refreshBtn) refreshBtn.addEventListener("click", handleRefresh);
window.addEventListener("hashchange", applyRoute);

// Minimal compatibility facade for existing Playwright browser checks.
Object.defineProperty(globalThis, "db", {
  configurable: true,
  get: () => store.get().catalog,
  set: (value) => store.setCatalog(normalizeCatalog(value)),
});
Object.defineProperty(globalThis, "tables", {
  configurable: true,
  get: () => store.get().tables,
});
globalThis.render = renderApp;
globalThis.saveCSV = (table) => downloadCsv(table, { vendor: store.get().filters.vendor });

store.setRoute(parseRouteHash(location.hash, null));
renderApp();
load();
