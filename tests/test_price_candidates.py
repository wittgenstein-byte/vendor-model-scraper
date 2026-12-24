import json

from fastapi.testclient import TestClient

from core.app import database
from web.app import create_app


def test_candidates_require_one_shared_price_and_count_distinct_runs(tmp_path):
    snapshots = {
        "first": {"a": ["input", "output"], "b": ["input", "output"], "c": ["input"]},
        "second": {"a": ["input"], "b": ["output"], "c": ["input", "output"]},
        "third": {"a": ["input"], "b": ["input"], "c": ["output"]},
    }
    with database(tmp_path) as db:
        for rid, models in snapshots.items():
            db.execute(
                "INSERT INTO runs(run_id,vendor,started,status) VALUES(?,?,?,?)",
                (rid, "google", "2026-12-22T09:00:00+00:00", "success"),
            )
            for model_id, components in models.items():
                prices = [
                    {"component": component, "unit": "per_1m_tokens", "status": "ok", "amount_usd": "1"}
                    for component in components
                ]
                model = json.dumps({"prices_status": "ok", "prices": prices})
                db.execute("INSERT INTO snapshots VALUES(?,?,?,?)", (rid, "google", model_id, model))
        db.commit()
    with TestClient(create_app(tmp_path, schedule=False)) as client:
        def candidates(*ids):
            response = client.get("/vms/price-candidates", params=[("ref", "google/" + i) for i in ids])
            assert response.status_code == 200
            return response.json()["counts"]

        assert candidates("a") == {"google/b": 2, "google/c": 2}
        assert candidates("a", "b") == {"google/c": 1}
        assert candidates("a", "b", "c") == {}


def test_daily_prices_can_outlive_their_snapshot(tmp_path):
    price = {"component": "input", "amount_usd": "2", "status": "ok"}
    with database(tmp_path) as db:
        db.execute(
            "INSERT INTO price_observations VALUES(?,?,?,?,?,0)",
            ("google", "older", "input-key", "2026-12-22T17:00:00+00:00", json.dumps(price)),
        )
        db.commit()
    with TestClient(create_app(tmp_path, schedule=False)) as client:
        params = {"vendor": "google", "model_id": "older"}
        history = client.get("/vms/price-history", params=params).json()["series"]
        assert history[0]["key"] == "input-key"
        assert history[0]["days"]["2026-12-23"]["amount_usd"] == "2"
        assert client.get("/vms/price-history", params={**params, "by_round": True}).json() == {
            "series": [],
        }
