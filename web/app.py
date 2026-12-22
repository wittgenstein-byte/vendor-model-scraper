import json
import threading
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from core.app import Busy, database, run
from core.history import latest
from core.links import model_index, resolve_vendor_links, validate_catalog_page
from core.models import active, identity
from core.sources import ROOT, read_raw, trusted, vendors

PRICE_SNAPSHOTS = """
    SELECT s.model, s.vendor, s.model_id, r.run_id, r.started, CASE WHEN r.trigger='fixture' THEN (
        SELECT MAX(f.fetched_at) FROM source_fetches f
        WHERE f.run_id=r.run_id AND f.vendor=r.vendor AND f.sha IS NOT NULL
    ) ELSE r.started END AS observed_at
    FROM snapshots s JOIN runs r USING (run_id,vendor)
    WHERE r.status='success'
"""


def observed_prices(row):
    at = row["observed_at"]
    if not at:
        return
    model = json.loads(row["model"])
    if model.get("prices_status") != "ok" or any(
        message.startswith(("V-01 ", "V-02 ", "V-13 ", "V-12 "))
        for message in model.get("validation", {}).get("messages", [])
    ):
        return
    seen = set()
    for price in sorted(model["prices"], key=lambda p: p.get("effective_from") or ""):
        if price.get("status") == "ok" and active(price, at[:10]):
            key = identity(price)
            if key not in seen:
                seen.add(key)
                yield key, price


def create_app(root, demo=False, clock="06:00", configs=None, schedule=True):
    configs = vendors() if configs is None else configs
    # The directory is display-only. Only configs can be passed to run().
    directory = {
        slug: {"name": cfg["display_name"], "mode": "disabled"}
        for slug, cfg in vendors(include_disabled=True).items()
    }
    references = json.loads((ROOT / "web/references.json").read_text("utf-8"))
    for slug, entry in references.items():
        directory[slug] = {**entry, "mode": "reference_only"}
    for slug, cfg in configs.items():
        directory[slug] = {"name": cfg["display_name"], "mode": "enabled"}
    templates = Jinja2Templates(directory=ROOT / "web")
    stop = threading.Event()
    pending = threading.Lock()

    def launch(slug=None, automatic=False):
        if not pending.acquire(blocking=False):
            return False

        def worker():
            try:
                run(root, slug, automatic, clock, fixture=demo, configs=configs)
            except Busy:
                pass
            finally:
                pending.release()

        threading.Thread(target=worker, daemon=True).start()
        return True

    def scheduled():
        while not stop.is_set():
            try:
                run(root, automatic=True, clock=clock, configs=configs)
            except Busy:
                pass
            stop.wait(60)

    @asynccontextmanager
    async def lifespan(app):
        if schedule and not demo:
            threading.Thread(target=scheduled, daemon=True).start()
        yield
        stop.set()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    )
    app.mount("/assets", StaticFiles(directory=ROOT / "web" / "assets"), name="assets")

    @app.middleware("http")
    async def security(request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        return templates.TemplateResponse(
            request=request, name="index.html", context={"demo": demo, "clock": clock}
        )

    @app.post("/run")
    def manual(request: Request, vendor: str | None = None):
        if request.headers.get("x-local-run") != "1" or request.headers.get(
            "origin"
        ) != str(request.base_url).rstrip("/"):
            raise HTTPException(403)
        if vendor and vendor not in configs:
            raise HTTPException(404)
        if not launch(vendor):
            raise HTTPException(409)
        return {"started": True}

    @app.get("/raw/{sha}", response_class=PlainTextResponse)
    def raw(sha: str):
        with database(root) as db:
            if not db.execute(
                "SELECT 1 FROM source_fetches WHERE sha=?", (sha,)
            ).fetchone():
                raise HTTPException(404)
        try:
            return read_raw(root, sha)
        except (OSError, ValueError, EOFError):
            raise HTTPException(404, "ต้นฉบับหมดอายุหรือไม่ผ่านการตรวจสอบ")

    @app.get("/price-history")
    def price_history(vendor: str, model_id: str, by_round: bool = False):
        if vendor not in configs:
            raise HTTPException(404)
        series = {}
        bangkok = timezone(timedelta(hours=7))
        with database(root) as db:
            for row in db.execute(
                PRICE_SNAPSHOTS + " AND s.vendor=? AND s.model_id=? ORDER BY observed_at, r.started",
                (vendor, model_id),
            ):
                at = row["observed_at"]
                if not at:
                    continue
                day = datetime.fromisoformat(at).astimezone(bangkok).date().isoformat()
                for key, price in observed_prices(row):
                    entry = series.setdefault(
                        key,
                        dict(
                            key=key,
                            **{
                                field: price.get(field)
                                for field in ("component", "service_tier", "unit", "region", "condition")
                            },
                        ),
                    )
                    if by_round:
                        entry.setdefault("rounds", {})[row["run_id"]] = price["amount_usd"]
                    else:
                        entry.setdefault("days", {})[day] = {
                            "amount_usd": price["amount_usd"],
                            "evidence": price.get("evidence"),
                        }
        return {"series": list(series.values())}

    @app.get("/price-candidates")
    def price_candidates(ref: Annotated[list[str], Query()]):
        selected = set(ref)
        common = None
        counts = Counter()
        with database(root) as db:
            db.execute("BEGIN")
            for model_ref in sorted(selected):
                vendor, _, model_id = model_ref.partition("/")
                if vendor not in configs or not model_id:
                    raise HTTPException(404)
                rows = db.execute(PRICE_SNAPSHOTS + " AND s.vendor=? AND s.model_id=?", (vendor, model_id))
                matched = {}
                for row in rows:
                    rid = row["run_id"]
                    if common is not None and rid not in common:
                        continue
                    keys = {key for key, _ in observed_prices(row)}
                    if common is not None:
                        keys &= common[rid]
                    if keys:
                        matched[rid] = keys
                common = matched
                if not common:
                    return {"counts": {}}
            for rid, keys in (common or {}).items():
                for row in db.execute(PRICE_SNAPSHOTS + " AND s.run_id=?", (rid,)):
                    candidate = f"{row['vendor']}/{row['model_id']}"
                    if row["vendor"] in configs and candidate not in selected and any(
                        key in keys for key, _ in observed_prices(row)
                    ):
                        counts[candidate] += 1
        return {"counts": counts}

    @app.get("/catalog")
    def catalog():
        payload = {
            "directory": directory,
            "vendors": {},
            "models": [],
            "runs": [],
            "sources": [],
            "events": [],
            "changes": [],
            "busy": pending.locked(),
            "demo": demo,
        }
        with database(root) as db:
            db.execute("BEGIN")
            for slug, cfg in configs.items():
                last, models = latest(db, slug)
                fetches_by_run = {}
                for r in db.execute(
                    "SELECT run_id,info FROM source_fetches WHERE vendor=? ORDER BY rowid DESC",
                    (slug,),
                ):
                    info = json.loads(r["info"])
                    if info.get("url") and not trusted(info["url"], cfg):
                        info["url"] = ""
                    source_entry = dict(run_id=r["run_id"], vendor=slug, **info)
                    payload["sources"].append(source_entry)
                    if last and r["run_id"] == last["run_id"]:
                        fetches_by_run.setdefault(r["run_id"], []).append(source_entry)
                run_sources = fetches_by_run.get(last["run_id"], []) if last else []
                links = resolve_vendor_links(root, cfg, models, run_sources) if last else {}
                payload["vendors"][slug] = {
                    "name": cfg["display_name"],
                    "domains": cfg["official_domains"],
                    "scope": cfg["pricing_scope"],
                    "catalog_page": validate_catalog_page(cfg),
                    "last": last,
                }
                payload["models"].extend(
                    {
                        **model,
                        "model_page": links.get(mid),
                        "model_index": None if links.get(mid) else model_index(cfg, model),
                    }
                    for mid, model in models.items()
                )
                for r in db.execute(
                    "SELECT * FROM runs WHERE vendor=? ORDER BY started DESC", (slug,)
                ):
                    payload["runs"].append(dict(r))
                for table, key in (
                    ("model_changes", "changes"),
                    ("price_events", "events"),
                ):
                    payload[key].extend(
                        json.loads(r[0])
                        for r in db.execute(
                            f"SELECT info FROM {table} WHERE vendor=? ORDER BY rowid DESC",
                            (slug,),
                        )
                    )
        payload["runs"].sort(key=lambda r: r["started"], reverse=True)
        return payload

    return app
