export class ApiError extends Error {
  constructor(message, { status = 0, cause } = {}) {
    super(message, cause ? { cause } : undefined);
    this.name = "ApiError";
    this.status = status;
  }
}

export function createCatalogApi(fetchFn = (...args) => fetch(...args)) {
  return {
    async fetchCatalog({ signal } = {}) {
      let res;
      try {
        res = await fetchFn("./catalog", signal ? { signal } : undefined);
      } catch (err) {
        if (err?.name === "AbortError") throw err;
        throw new ApiError("เชื่อมต่อเซิร์ฟเวอร์ไม่ได้", { cause: err });
      }
      if (!res.ok) {
        throw new ApiError(`อ่านข้อมูลไม่สำเร็จ (HTTP ${res.status})`, {
          status: res.status,
        });
      }
      try {
        return await res.json();
      } catch (err) {
        throw new ApiError("รูปแบบข้อมูลจากเซิร์ฟเวอร์ไม่ถูกต้อง", {
          status: res.status,
          cause: err,
        });
      }
    },

    async fetchPriceHistory(modelRef, signal, byRound = false) {
      const slash = modelRef.indexOf("/");
      const query = new URLSearchParams({
        vendor: modelRef.slice(0, slash),
        model_id: modelRef.slice(slash + 1),
      });
      if (byRound) query.set("by_round", "true");
      const res = await fetchFn(`./price-history?${query}`, { signal });
      if (!res.ok) throw new ApiError("อ่านประวัติราคาไม่สำเร็จ", { status: res.status });
      return res.json();
    },

    async fetchPriceCandidates(refs, signal) {
      const query = new URLSearchParams(refs.map(ref => ["ref", ref]));
      const res = await fetchFn(`./price-candidates?${query}`, { signal });
      if (!res.ok) throw new ApiError("อ่านรายชื่อโมเดลที่เทียบได้ไม่สำเร็จ", { status: res.status });
      return res.json();
    },

    async triggerRun({ vendor } = {}) {
      const qs = vendor ? `?vendor=${encodeURIComponent(vendor)}` : "";
      let res;
      try {
        res = await fetchFn(`./run${qs}`, {
          method: "POST",
          headers: { "X-Local-Run": "1" },
        });
      } catch (err) {
        throw new ApiError("เริ่มงานไม่ได้ (เชื่อมต่อเซิร์ฟเวอร์ล้มเหลว)", {
          cause: err,
        });
      }
      return {
        ok: res.ok,
        busy: res.status === 409,
        status: res.status,
      };
    },
  };
}
