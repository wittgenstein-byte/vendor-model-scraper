import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

import web.app as dashboard
from core.app import database, run
from core.settings import schedule_enabled, snapshot_days, validate_clock
from core.sources import ROOT, Replay, vendors


def test_all_fixture_vendors_keep_metadata_without_writing_documents(tmp_path):
    configs = vendors(include_disabled=True)
    result = run(tmp_path, fixture=True, configs=configs)
    assert all(r["status"] == "success" for r in result.values())
    assert {p.name for p in tmp_path.iterdir()} == {
        "catalog.sqlite",
        "runs.jsonl",
        "mode",
        "run.lock",
    }
    with TestClient(
        dashboard.create_app(tmp_path, configs=configs, schedule=False)
    ) as client:
        payload = client.get("/catalog").json()
        for model in payload["models"]:
            proof = model["provenance"]["model_id"]
            assert proof["source_url"].startswith("https://")
            assert len(proof["raw_sha256"]) == 64
            assert client.get("/raw/" + proof["raw_sha256"]).status_code == 404


def test_failed_replay_keeps_metadata_and_no_document(tmp_path):
    config = vendors()["google"]

    def factory(_, root, record):
        replay = Replay(ROOT / "tests/fixtures/google", root, record)
        models = next(s for s in config["sources"] if s["id"] == "models")
        replay.files[models["url"]]["status"] = 503
        return replay

    result = run(tmp_path, fixture=True, configs={"google": config}, factory=factory)
    assert result["google"]["status"] == "source_unavailable"
    assert not (tmp_path / "raw").exists()
    log = json.loads((tmp_path / "runs.jsonl").read_text("utf-8"))
    assert any(s.get("status") == 503 and s["sha"] for s in log["sources"])


def test_health_and_startup_recover_legacy_data(tmp_path):
    app = dashboard.create_app(tmp_path, schedule=False)
    client = TestClient(app)
    assert client.get("/healthz").status_code == 503
    at = "2026-12-20T23:00:00+00:00"
    with database(tmp_path) as db:
        db.execute(
            "INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?)",
            ("interrupted-run", "google", at, None, "running", 0, 0, 0, "manual"),
        )
        db.commit()
    with client:
        assert client.get("/healthz").json() == {"status": "ok"}
        assert (
            client.get("/healthz", headers={"Host": "foreign.invalid"}).status_code
            == 400
        )
        payload = client.get("/catalog").json()
        assert payload["runs"][0]["status"] == "interrupted"
        assert not payload["events"]
    assert not (tmp_path / "raw").exists()


def test_manual_shutdown_drains_worker_and_disabled_schedule(tmp_path, monkeypatch):
    calls = []
    entered, release = Event(), Event()

    def run_probe(_root, _vendor, automatic, *_args, **_kwargs):
        calls.append(automatic)
        entered.set()
        assert release.wait(10)

    monkeypatch.setattr(dashboard, "run", run_probe)
    client = TestClient(dashboard.create_app(tmp_path, schedule=False))
    with ThreadPoolExecutor(1) as pool:
        client.__enter__()
        try:
            assert calls == []
            headers = {"Origin": "http://testserver", "X-Local-Run": "1"}
            assert client.post("/run", headers=headers).status_code == 200
            assert entered.wait(5)
            assert client.post("/run", headers=headers).status_code == 409
            shutdown = pool.submit(client.__exit__, None, None, None)
            assert not shutdown.done()
        finally:
            release.set()
        shutdown.result(5)
    assert calls == [False]


def test_invalid_settings(monkeypatch):
    monkeypatch.setenv("VMS_SCHEDULE", "yes")
    with pytest.raises(ValueError, match="VMS_SCHEDULE"):
        schedule_enabled()
    monkeypatch.setenv("VMS_SNAPSHOT_DAYS", "-1")
    with pytest.raises(ValueError, match="VMS_SNAPSHOT_DAYS"):
        snapshot_days()
    with pytest.raises(ValueError, match="HH:MM"):
        validate_clock("6:00")
