import { toThaiYmd } from "./format.js";

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function asObject(value) {
  return value && typeof value === "object" && !Array.isArray(value) ? value : {};
}

function normalizeModelPage(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  if (typeof raw.url !== "string" || !raw.url) return null;
  if (raw.kind !== "page" && raw.kind !== "section") return null;
  return {
    url: raw.url,
    kind: raw.kind,
    basis: typeof raw.basis === "string" ? raw.basis : "",
  };
}

export function normalizeModel(raw) {
  if (!raw || typeof raw !== "object") return null;
  const validation = asObject(raw.validation);
  return {
    ...raw,
    model_page: normalizeModelPage(raw.model_page),
    provenance: asObject(raw.provenance),
    prices: asArray(raw.prices),
    validation: {
      result: typeof validation.result === "string" ? validation.result : "pass",
      messages: asArray(validation.messages),
    },
  };
}

export function normalizeCatalog(raw) {
  const src = asObject(raw);
  const vendors = {};
  for (const [slug, cfg] of Object.entries(asObject(src.vendors))) {
    const entry = asObject(cfg);
    vendors[slug] = {
      ...entry,
      name: typeof entry.name === "string" ? entry.name : slug,
      domains: asArray(entry.domains),
      scope: asObject(entry.scope),
      catalog_page: typeof entry.catalog_page === "string" ? entry.catalog_page : null,
      last: entry.last && typeof entry.last === "object" ? entry.last : null,
    };
  }
  return {
    ...src,
    vendors,
    models: asArray(src.models).map(normalizeModel).filter(Boolean),
    runs: asArray(src.runs),
    sources: asArray(src.sources),
    events: asArray(src.events),
    price_checks: asArray(src.price_checks),
    changes: asArray(src.changes),
    busy: Boolean(src.busy),
    demo: Boolean(src.demo),
  };
}

export function resolveReferenceDay(catalog, nowMs = Date.now()) {
  if (catalog?.demo) {
    const fromRun = catalog.runs?.[0]?.started;
    const fromEvent = catalog.events?.[0]?.detected_at;
    return toThaiYmd(fromRun || fromEvent || "") || "2026-12-18";
  }
  return new Date(nowMs).toISOString().slice(0, 10);
}
