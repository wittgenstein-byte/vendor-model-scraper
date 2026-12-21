import { DAY_MS, PAGE_NAMES } from "./constants.js";
import { toThaiYmd } from "./format.js";

export function safeDecode(value) {
  try {
    return decodeURIComponent(value || "");
  } catch {
    return "";
  }
}

export function priceWindow(catalog, nowMs) {
  const anchor = catalog?.demo ? Date.parse(catalog.events?.[0]?.detected_at) : nowMs;
  const end = Number.isFinite(anchor) ? anchor : nowMs;
  return { from: toThaiYmd(end - 29 * DAY_MS), to: toThaiYmd(end) };
}

export function parseRouteHash(hash, catalog, nowMs = Date.now()) {
  const raw = String(hash || "").replace(/^#/, "");
  const slashIdx = raw.indexOf("/");
  const rawPage = slashIdx === -1 ? raw : raw.slice(0, slashIdx);
  const rawParam = slashIdx === -1 ? "" : raw.slice(slashIdx + 1);
  const page = Object.hasOwn(PAGE_NAMES, rawPage) ? rawPage : "home";
  const adjustments = page === "events" && rawParam.endsWith("/adjustments");
  const params = safeDecode(adjustments ? rawParam.split("/")[0] : rawParam);
  const filters = {};
  const vendors = catalog?.vendors || {};
  if (Object.hasOwn(vendors, params)) {
    filters.vendor = params;
  }
  if (page === "events") {
    Object.assign(filters, priceWindow(catalog, nowMs));
    if (adjustments) filters.event = "adjustments";
  }
  if (page === "changes") {
    const runs = catalog?.runs || [];
    filters.run_id = runs.find(
      (r) => !filters.vendor || r.vendor === filters.vendor,
    )?.run_id;
  }
  return { page, params, filters };
}

export function createStore() {
  const state = {
    catalog: null,
    page: "home",
    params: "",
    filters: {},
    overviewFilters: {},
    overviewPage: 0,
    detailBack: "models",
    pageIdx: {},
    sorting: {},
    visibleCols: null,
    tables: [],
    loadError: null,
    actionError: null,
    refreshing: false,
  };

  return {
    get: () => state,
    setCatalog(catalog) {
      state.catalog = catalog;
      state.loadError = null;
    },
    setRoute({ page, params, filters }) {
      if (state.page === "home" && page !== "home") {
        state.overviewFilters = { ...state.filters };
        state.overviewPage = state.pageIdx.overview || 0;
      }
      if (page === "detail" && state.page !== "detail") {
        state.detailBack = state.page === "home" ? "home" : "models";
      }
      state.page = page;
      state.params = params;
      state.filters = page === "home" ? { ...state.overviewFilters, ...filters } : { ...filters };
      state.pageIdx = page === "home" && !filters.vendor ? { overview: state.overviewPage } : {};
      state.sorting = {};
    },
    setFilter(key, value) {
      state.filters[key] = value;
      state.pageIdx = {};
    },
    setSearchQuery(value) {
      state.filters.q = value;
      state.pageIdx = {};
    },
    toggleColumnsPanel() {
      state.filters.columns = !state.filters.columns;
    },
    ensureVisibleCols(defaults) {
      if (!state.visibleCols) state.visibleCols = new Set(defaults);
      return state.visibleCols;
    },
    toggleColumn(col, checked) {
      if (!state.visibleCols) return;
      if (checked) state.visibleCols.add(col);
      else state.visibleCols.delete(col);
      state.pageIdx = {};
    },
    toggleSort(tableId, key) {
      const prev = state.sorting[tableId];
      state.sorting[tableId] = {
        k: key,
        dir: prev?.k === key ? -prev.dir : 1,
      };
    },
    stepPage(tableId, delta) {
      state.pageIdx[tableId] = Math.max(0, (state.pageIdx[tableId] || 0) + delta);
    },
    setTables(tables) {
      state.tables = tables;
    },
    setLoadError(message) {
      state.loadError = message;
    },
    setActionError(message) {
      state.actionError = message;
    },
    setRefreshing(flag) {
      state.refreshing = Boolean(flag);
    },
  };
}
