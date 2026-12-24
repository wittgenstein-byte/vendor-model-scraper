import json
import logging
import sqlite3
import threading
from asyncio import to_thread
from collections import Counter
from contextlib import asynccontextmanager, closing
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryFile
from typing import Annotated

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from core.app import Busy, database, exclusive, recover_interrupted, run
from core.history import error_counts, latest, price_history_blocked
from core.links import model_index, resolve_vendor_links, validate_catalog_page
from core.models import active, identity
from core.settings import (
    LOCAL_DASHBOARD_HOSTS,
    dashboard_origin,
    snapshot_days,
    validate_clock,
)
from core.sources import ROOT, trusted, vendors

LOGGER = logging.getLogger(__name__)
DASHBOARD_PREFIX = "/vms"


def sanitize_source_urls(value, config):
    """Remove unsafe URLs from response copies, including legacy evidence."""
    if isinstance(value, dict):
        for key in ("source_url", "url"):
            if key in value and not trusted(value[key], config):
                value[key] = ""
        for item in value.values():
            sanitize_source_urls(item, config)
    elif isinstance(value, list):
        for item in value:
            sanitize_source_urls(item, config)


def check_schema(db):
    if db.execute("PRAGMA user_version").fetchone()[0] != 1:
        raise sqlite3.DatabaseError("Unsupported catalog schema")
    for table in ("runs", "snapshots", "source_fetches", "price_events",
                  "model_changes", "price_observations", "auto_runs"):
        db.execute(f"SELECT * FROM {table} LIMIT 0")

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
    if price_history_blocked(model):
        return
    seen = set()
    for price in sorted(model["prices"], key=lambda p: p.get("effective_from") or ""):
        if price.get("status") == "ok" and active(price, at[:10]):
            key = identity(price)
            if key not in seen:
                seen.add(key)
                yield key, price

BANGKOK = timezone(timedelta(hours=7))


def daily_price_checks(db, vendor):
    checks = {}

    def record(model_id, price_key, at, price):
        day = datetime.fromisoformat(at).astimezone(BANGKOK).date()
        key = (model_id, price_key, day)
        existing = checks.get(key)
        if existing and existing["detected_at"] >= at:
            return
        checks[key] = dict(
            vendor=vendor,
            model_id=model_id,
            price_key=price_key,
            detected_at=at,
            new_amount_usd=price["amount_usd"],
            event="observed",
            **{
                field: price.get(field)
                for field in ("component", "condition", "service_tier", "unit", "region")
            },
        )

    # Live price history uses the run start as the observation timestamp.
    # Replaying a fixture uses the fixture timestamp, not the replay date.
    for row in db.execute(
        """
        SELECT s.model_id, r.started, s.model
        FROM runs r JOIN snapshots s ON r.run_id=s.run_id AND r.vendor=s.vendor
        WHERE r.vendor=? AND r.status='success' AND r.trigger IN ('daily', 'manual')
        ORDER BY r.started
        """,
        (vendor,),
    ):
        model = json.loads(row["model"])
        if price_history_blocked(model):
            continue
        at = row["started"]
        selected = set()
        for price in sorted(model["prices"], key=lambda p: p.get("effective_from") or ""):
            if price.get("status") != "ok" or not active(price, at[:10]):
                continue
            key = identity(price)
            if key not in selected:
                selected.add(key)
                record(row["model_id"], key, at, price)

    # The latest observation can outlive its snapshot after retention cleanup.
    for row in db.execute(
        "SELECT model_id,price_key,last_seen,price FROM price_observations "
        "WHERE vendor=? AND removed=0",
        (vendor,),
    ):
        record(row["model_id"], row["price_key"], row["last_seen"], json.loads(row["price"]))
    return checks.values()


def create_app(root, demo=False, clock="06:00", configs=None, schedule=True):
    validate_clock(clock)
    snapshot_days()
    public_origin = dashboard_origin()
    allowed_hosts = list(LOCAL_DASHBOARD_HOSTS)
    if public_origin:
        allowed_hosts.append(public_origin.hostname)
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
    lifecycle = threading.Lock()
    worker_thread = None

    def launch(slug=None, automatic=False):
        def worker():
            try:
                run(root, slug, automatic, clock, fixture=demo, configs=configs)
            except Busy:
                pass
            except Exception as exc:  # noqa: BLE001 - isolate background run failures
                LOGGER.error("Run failed (%s)", type(exc).__name__)
            finally:
                pending.release()

        nonlocal worker_thread
        with lifecycle:
            if stop.is_set() or not pending.acquire(blocking=False):
                return False
            worker_thread = threading.Thread(target=worker, daemon=True)
            try:
                worker_thread.start()
            except RuntimeError:
                pending.release()
                raise
            return True

    def scheduled():
        while not stop.is_set():
            launch(automatic=True)
            stop.wait(60)

    @asynccontextmanager
    async def lifespan(app):
        root.mkdir(parents=True, exist_ok=True)
        with TemporaryFile(dir=root), database(root) as db:
            check_schema(db)
            try:
                with exclusive(root):
                    recover_interrupted(db)
            except Busy:
                pass
        stop.clear()
        scheduler = None
        if schedule and not demo:
            scheduler = threading.Thread(target=scheduled, daemon=True)
            scheduler.start()
        try:
            yield
        finally:
            with lifecycle:
                stop.set()
            if scheduler:
                await to_thread(scheduler.join)
            if worker_thread:
                await to_thread(worker_thread.join)

    app = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan, redirect_slashes=False
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
    app.mount(
        f"{DASHBOARD_PREFIX}/assets", StaticFiles(directory=ROOT / "web" / "assets"), name="assets"
    )
    dashboard = APIRouter(prefix=DASHBOARD_PREFIX)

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

    @app.get("/")
    @app.get(DASHBOARD_PREFIX)
    def dashboard_redirect(request: Request):
        location = f"{DASHBOARD_PREFIX}/"
        if request.url.query:
            location += f"?{request.url.query}"
        return RedirectResponse(location, status_code=308)

    @dashboard.get("/", response_class=HTMLResponse)
    def home(request: Request):
        return templates.TemplateResponse(
            request=request, name="index.html", context={"demo": demo, "clock": clock}
        )

    @dashboard.post("/run")
    def manual(request: Request, vendor: str | None = None):
        origin = request.headers.get("origin")
        if request.headers.get("x-local-run") != "1" or not origin:
            raise HTTPException(403)
        if request.url.hostname in LOCAL_DASHBOARD_HOSTS:
            expected_origin = f"{request.url.scheme}://{request.url.netloc}"
        elif public_origin and request.headers.get("host") == public_origin.netloc:
            expected_origin = public_origin.geturl()
        else:
            raise HTTPException(403)
        if origin != expected_origin:
            raise HTTPException(403)
        if vendor and vendor not in configs:
            raise HTTPException(404)
        if not launch(vendor):
            raise HTTPException(409)
        return {"started": True}

    @dashboard.get("/healthz")
    def health():
        try:
            uri = (root / "catalog.sqlite").resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
                check_schema(db)
        except (OSError, sqlite3.Error):
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ok"}

    @dashboard.get("/price-history")
    def price_history(vendor: str, model_id: str, by_round: bool = False):
        if vendor not in configs:
            raise HTTPException(404)
        series = {}
        with database(root) as db:
            for row in db.execute(
                PRICE_SNAPSHOTS + " AND s.vendor=? AND s.model_id=? ORDER BY observed_at, r.started",
                (vendor, model_id),
            ):
                at = row["observed_at"]
                if not at:
                    continue
                day = datetime.fromisoformat(at).astimezone(BANGKOK).date().isoformat()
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
            if not by_round:
                for row in db.execute(
                    "SELECT price_key,last_seen,price FROM price_observations "
                    "WHERE vendor=? AND model_id=? AND removed=0",
                    (vendor, model_id),
                ):
                    price = json.loads(row["price"])
                    key = row["price_key"]
                    day = datetime.fromisoformat(row["last_seen"]).astimezone(BANGKOK).date().isoformat()
                    entry = series.setdefault(key, dict(key=key, **{
                        field: price.get(field)
                        for field in ("component", "service_tier", "unit", "region", "condition")
                    }))
                    entry.setdefault("days", {})[day] = {
                        "amount_usd": price["amount_usd"],
                        "evidence": price.get("evidence"),
                    }
        payload = {"series": list(series.values())}
        sanitize_source_urls(payload, configs[vendor])
        return payload

    @dashboard.get("/price-candidates")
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

    @dashboard.get("/catalog")
    def catalog():
        payload = {
            "directory": directory,
            "vendors": {},
            "models": [],
            "runs": [],
            "sources": [],
            "events": [],
            "price_checks": [],
            "changes": [],
            "busy": pending.locked(),
            "demo": demo,
        }
        with database(root) as db:
            db.execute("BEGIN")
            for slug, cfg in configs.items():
                last, models = latest(db, slug)
                fetches_by_run = {}
                source_errors = Counter()
                for r in db.execute(
                    "SELECT run_id,info FROM source_fetches WHERE vendor=? ORDER BY rowid DESC",
                    (slug,),
                ):
                    info = json.loads(r["info"])
                    if "error" in info:
                        source_errors[r["run_id"]] += 1
                    if info.get("url") and not trusted(info["url"], cfg):
                        info["url"] = ""
                    source_entry = dict(run_id=r["run_id"], vendor=slug, **info)
                    payload["sources"].append(source_entry)
                    if last and r["run_id"] == last["run_id"]:
                        fetches_by_run.setdefault(r["run_id"], []).append(source_entry)
                run_sources = fetches_by_run.get(last["run_id"], []) if last else []
                links = resolve_vendor_links(cfg, models, run_sources) if last else {}
                for model in models.values():
                    sanitize_source_urls(model, cfg)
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
                    "SELECT * FROM runs WHERE vendor=? ORDER BY started DESC, rowid DESC", (slug,)
                ):
                    record = dict(r)
                    payload["runs"].append({
                        **record, **error_counts(record, source_errors[record["run_id"]]),
                    })
                for table, key in (
                    ("model_changes", "changes"),
                    ("price_events", "events"),
                ):
                    columns = "info,price_key" if key == "events" else "info"
                    for r in db.execute(
                        f"SELECT {columns} FROM {table} WHERE vendor=? ORDER BY rowid DESC",
                        (slug,),
                    ):
                        item = json.loads(r[0])
                        if key == "events":
                            item["price_key"] = r["price_key"]
                        sanitize_source_urls(item, cfg)
                        payload[key].append(item)
                payload["price_checks"].extend(daily_price_checks(db, slug))
        payload["runs"].sort(key=lambda r: r["started"], reverse=True)
        # The catalog already consists entirely of JSON values from SQLite and YAML.
        return JSONResponse(payload)

    app.include_router(dashboard)
    return app
