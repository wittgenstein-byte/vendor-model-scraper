import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from .collect import collect
from .history import broken, cleanup, latest, save
from .sources import ROOT, Fetcher, Replay, now, vendors

THAI = ZoneInfo("Asia/Bangkok")


@contextmanager
def database(root):
    root.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(root / "catalog.sqlite", timeout=15)
    db.row_factory = sqlite3.Row
    try:
        if not db.execute("PRAGMA user_version").fetchone()[0]:
            db.executescript((ROOT / "migrations/001.sql").read_text("utf-8"))
            db.execute("PRAGMA user_version=1")
        yield db
    finally:
        db.close()


class Busy(Exception):
    pass


@contextmanager
def exclusive(root):
    """OS locks are released even if the previous process was terminated."""
    with (root / "run.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Busy from exc
        yield


def due(db, local, clock):
    day = local.date()
    if db.execute(
        "SELECT 1 FROM auto_runs WHERE local_day=?", (day.isoformat(),)
    ).fetchone():
        return False
    last = db.execute("SELECT max(local_day) FROM auto_runs").fetchone()[0]
    return local.time() >= time.fromisoformat(clock) or (
        last is not None and last < (day - timedelta(days=1)).isoformat()
    )


def run(
    root,
    selected=None,
    automatic=False,
    clock="06:00",
    fixture=False,
    configs=None,
    factory=None,
):
    configs = vendors() if configs is None else configs
    if selected and selected not in configs:
        raise ValueError("Unknown or disabled vendor")
    result = {}
    with database(root) as db, exclusive(root):
        marker = root / "mode"
        mode = "fixture" if fixture else "live"
        if marker.exists() and marker.read_text() != mode:
            raise ValueError("Use separate folders for demo and live data")
        if not marker.exists():
            marker.write_text(mode)
        local = datetime.now(THAI)
        run_id = uuid.uuid4().hex
        db.execute(
            "UPDATE runs SET status='interrupted', finished=? WHERE status='running'",
            (now(),),
        )
        db.commit()
        if automatic:
            if not due(db, local, clock):
                return {}
            db.execute(
                "INSERT INTO auto_runs VALUES(?,?)", (local.date().isoformat(), run_id)
            )
        db.commit()
        for slug, config in configs.items():
            if selected and selected != slug:
                continue
            start = now()
            trigger = "fixture" if fixture else "daily" if automatic else "manual"
            db.execute(
                "INSERT INTO runs(run_id,vendor,started,status,trigger) VALUES(?,?,?,'running',?)",
                (run_id, slug, start, trigger),
            )
            db.commit()
            logs = []

            def record(info, logs=logs, slug=slug):
                logs.append(info)
                db.execute(
                    "INSERT INTO source_fetches VALUES(?,?,?,?,?)",
                    (
                        run_id,
                        slug,
                        info.get("sha"),
                        info.get("fetched_at", now()),
                        json.dumps(info, ensure_ascii=False),
                    ),
                )
                db.commit()

            fetcher = None
            models = []
            try:
                if factory:
                    fetcher = factory(config, root, record)
                elif fixture:
                    fetcher = Replay(ROOT / "tests/fixtures" / slug, root, record)
                else:
                    fetcher = Fetcher(config, root, record)
                at = max(r["utc"] for r in fetcher.files.values()) if fixture else start
                _, previous = latest(db, slug)
                status, models = collect(config, fetcher, root, at[:10], record)
                if status == "success" and broken(models, len(previous)):
                    status = "adapter_broken"
                if status == "success":
                    save(db, run_id, slug, models, previous, at)
            except Exception as exc:
                db.rollback()
                if os.environ.get("VMS_DEBUG") == "1":
                    raise
                status = "adapter_broken"
                record({"source": "pipeline", "error": type(exc).__name__})
            finally:
                if isinstance(fetcher, Fetcher):
                    fetcher.client.close()
            warnings = sum(m["validation"]["result"] == "warning" for m in models)
            model_errors = sum(m["validation"]["result"] == "error" for m in models)
            source_errors = sum("error" in entry for entry in logs)
            errors = model_errors + source_errors
            finished = now()
            db.execute(
                "UPDATE runs SET status=?,finished=?,models=?,warnings=?,errors=? WHERE run_id=? AND vendor=?",
                (status, finished, len(models), warnings, errors, run_id, slug),
            )
            db.commit()
            result[slug] = {
                "run_id": run_id,
                "vendor": slug,
                "status": status,
                "models": len(models),
                "warnings": warnings,
                "errors": errors,
                "model_errors": model_errors,
                "source_errors": source_errors,
                "started": start,
                "finished": finished,
            }
            with (root / "runs.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(
                    json.dumps({**result[slug], "sources": logs}, ensure_ascii=False)
                    + "\n"
                )
        if not fixture:
            cleanup(
                db,
                root,
                now(),
                int(os.getenv("VMS_SNAPSHOT_DAYS", "365")),
                int(os.getenv("VMS_RAW_DAYS", "90")),
            )
            db.commit()
    return result
