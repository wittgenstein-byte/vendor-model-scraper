import json
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from core.app import Busy, database, run
from core.history import error_counts, latest, price_history_blocked
from core.models import active, identity
from core.sources import ROOT, read_raw, trusted, vendors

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
            if not active(price, at[:10]):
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

    @app.get("/catalog")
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
                payload["vendors"][slug] = {
                    "name": cfg["display_name"],
                    "domains": cfg["official_domains"],
                    "scope": cfg["pricing_scope"],
                    "last": last,
                }
                payload["models"].extend(models.values())
                source_errors = {}
                for r in db.execute(
                    "SELECT run_id,info FROM source_fetches WHERE vendor=? ORDER BY rowid DESC",
                    (slug,),
                ):
                    info = json.loads(r["info"])
                    if "error" in info:
                        key = r["run_id"]
                        source_errors[key] = source_errors.get(key, 0) + 1
                    if info.get("url") and not trusted(info["url"], cfg):
                        info["url"] = ""
                    payload["sources"].append(
                        dict(run_id=r["run_id"], vendor=slug, **info)
                    )
                for r in db.execute(
                    "SELECT * FROM runs WHERE vendor=? ORDER BY started DESC, rowid DESC",
                    (slug,),
                ):
                    record = dict(r)
                    record.update(
                        error_counts(record, source_errors.get(r["run_id"], 0))
                    )
                    payload["runs"].append(record)
                payload["changes"].extend(
                    json.loads(row[0])
                    for row in db.execute(
                        "SELECT info FROM model_changes WHERE vendor=? ORDER BY rowid DESC",
                        (slug,),
                    )
                )
                payload["events"].extend(
                    dict(json.loads(row["info"]), price_key=row["price_key"])
                    for row in db.execute(
                        "SELECT info,price_key FROM price_events WHERE vendor=? ORDER BY rowid DESC",
                        (slug,),
                    )
                )
                payload["price_checks"].extend(daily_price_checks(db, slug))
        payload["runs"].sort(key=lambda r: r["started"], reverse=True)
        # The catalog already consists entirely of JSON values from SQLite and YAML.
        return JSONResponse(payload)

    return app
