import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

import web.app as dashboard
from core.app import database, run
from core.settings import (
    dashboard_origin,
    schedule_enabled,
    snapshot_days,
    validate_clock,
)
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
        payload = client.get("/vms/catalog").json()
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
    assert client.get("/vms/healthz").status_code == 503
    at = "2026-12-20T23:00:00+00:00"
    with database(tmp_path) as db:
        db.execute(
            "INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?)",
            ("interrupted-run", "google", at, None, "running", 0, 0, 0, "manual"),
        )
        db.commit()
    with client:
        assert client.get("/vms/healthz").json() == {"status": "ok"}
        assert (
            client.get("/vms/healthz", headers={"Host": "foreign.invalid"}).status_code
            == 400
        )
        payload = client.get("/vms/catalog").json()
        assert payload["runs"][0]["status"] == "interrupted"
        assert not payload["events"]
    assert not (tmp_path / "raw").exists()


def test_dashboard_redirects_and_legacy_paths(tmp_path):
    with TestClient(dashboard.create_app(tmp_path, schedule=False)) as client:
        for path in ("/", "/vms"):
            response = client.get(f"{path}?view=price%20history", follow_redirects=False)
            assert response.status_code == 308
            assert response.headers["location"] == "/vms/?view=price%20history"
        assert client.get("/vms/").status_code == 200
        assert client.get("/vms/assets/main.js").status_code == 200
        for path in ("catalog", "price-history", "price-candidates", "healthz", "assets/main.js"):
            assert client.get(f"/{path}").status_code == 404
        assert client.post("/run").status_code == 404


def test_manual_run_behind_https_proxy(tmp_path, monkeypatch):
    public_host = "dashboard.example:8443"
    origin = f"https://{public_host}"
    monkeypatch.setenv("VMS_PUBLIC_ORIGIN", origin)
    calls = []
    monkeypatch.setattr(dashboard, "run", lambda *args, **kwargs: calls.append(args[1]))

    with TestClient(dashboard.create_app(tmp_path, schedule=False)) as client:
        headers = {"Host": public_host, "Origin": origin, "X-Local-Run": "1"}
        for other_origin in ("https://elsewhere.example", f"{origin}/vms", f"http://{public_host}"):
            response = client.post("/vms/run", headers={**headers, "Origin": other_origin})
            assert response.status_code == 403
        response = client.post("/vms/run", headers={**headers, "X-Local-Run": "0"})
        assert response.status_code == 403
        response = client.post("/vms/run", headers={**headers, "Host": "dashboard.example"})
        assert response.status_code == 403
        response = client.post("/vms/run", headers={**headers, "Host": "foreign.invalid"})
        assert response.status_code == 400
        response = client.post(
            "/vms/run",
            headers={
                **headers,
                "Host": "127.0.0.1",
                "X-Forwarded-Host": public_host,
                "X-Forwarded-Proto": "https",
            },
        )
        assert response.status_code == 403
        assert client.post("/vms/run", headers=headers).json() == {"started": True}
    assert calls == [None]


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
            assert client.post("/vms/run", headers=headers).status_code == 200
            assert entered.wait(5)
            assert client.post("/vms/run", headers=headers).status_code == 409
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
    monkeypatch.setenv("VMS_PUBLIC_ORIGIN", "https://dashboard.example/vms")
    with pytest.raises(ValueError, match="VMS_PUBLIC_ORIGIN"):
        dashboard_origin()
