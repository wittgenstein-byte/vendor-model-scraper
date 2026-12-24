import json
from dataclasses import replace

from fastapi.testclient import TestClient
from source_bodies import capture_body

from adapters.openai import parse
from core.app import database, run
from core.history import latest
from core.sources import ROOT, Document, Replay, vendors
from scripts.acceptance import build, csv_read
from web.app import create_app


def test_openai_replay_and_multi_vendor_acceptance(tmp_path):
    root = tmp_path / "data"
    results = run(root, fixture=True)
    rid = results["openai"]["run_id"]
    assert results["openai"]["status"] == results["google"]["status"] == "success"
    assert results["google"]["run_id"] == rid
    with database(root) as db:
        _, models = latest(db, "openai")
        assert len(models) == 36
        assert "gpt-5" not in models
        assert "gpt-realtime-2" not in models
        luna = models["gpt-6-luna"]
        assert luna["context_window"]["value"] == 1050000
        assert luna["max_input_tokens"]["value"] == 922000
        assert luna["max_output_tokens"]["value"] == 128000
        assert luna["knowledge_cutoff"]["values"][0]["value"] == "2026-05-18"
        assert luna["reasoning"]["default"] == "medium"
        sol = models["gpt-6.2-sol"]
        assert sol["reasoning"]["supported"] is True
        assert sol["reasoning"]["control"] is None
        assert sol["reasoning"]["levels"] == []
        assert sol["reasoning"]["default"] is None
        assert sol["provenance"]["reasoning"]["excerpt"] == "- Reasoning token support"
        assert models["gpt-6.3-astra"]["reasoning"]["default"] is None
        joint = [
            p
            for p in models["gpt-6.3-astra"]["prices"]
            if p["condition"].get("endpoint") == "data_residency+fedramp"
            and p["component"] == "input"
        ]
        assert {p["amount_usd"] for p in joint} == {"8.80", "17.60"}
        assert all("when both apply" in p["evidence"]["excerpt"] for p in joint)
        assert all("background_window_hours" not in p["condition"] for p in joint)
        assert models["gpt-image-2"]["context_window"]["status"] == "not_applicable"
        assert (
            models["gpt-5.4-nano"]["confirmed_shutdown_date"]["value"] == "2027-04-01"
        )
        assert models["gpt-5.4-nano"]["replacement_models"]["values"] == ["gpt-6-luna"]
        standard = [
            p
            for p in luna["prices"]
            if p["service_tier"] == "standard"
            and "background_window_hours" not in p["condition"]
        ]
        discounted = [
            p for p in luna["prices"] if "background_window_hours" in p["condition"]
        ]
        assert {
            (
                p["condition"]["background_window_hours"],
                p["condition"]["prompt_tokens"],
            ): p["amount_usd"]
            for p in discounted
            if p["component"] == "input"
        } == {
            (2, "<=272000"): "0.07",
            (8, "<=272000"): "0.06",
            (2, ">272000"): "0.14",
            (8, ">272000"): "0.12",
        }
        assert all(
            p["basis_evidence"] and p["service_tier"] == "standard" for p in discounted
        )
        assert not any(
            "background_window_hours" in p["condition"]
            for p in models["gpt-6-cyber"]["prices"]
        )
        assert {
            p["condition"]["prompt_tokens"]: p["amount_usd"]
            for p in standard
            if p["component"] == "input"
        } == {"<=272000": "0.10", ">272000": "0.20"}
        assert {
            p["condition"]["cache_ttl"]
            for p in standard
            if p["component"] == "cache_write"
        } == {"30m", "12h"}
        assert {p["service_tier"] for p in luna["prices"]} == {
            "standard",
            "fast",
            "batch",
            "flex",
        }
        assert any(
            p["condition"].get("tool") == "web_search"
            and float(p["amount_usd"]) == 0.01
            for p in standard
        )
        assert any(
            p["effective_from"] == "2027-03-01" and p["basis_evidence"]
            for p in models["gpt-6.2-sol"]["prices"]
        )
        assert all(m["vendor"] == "openai" for m in models.values())
    run(root, selected="openai", fixture=True)
    with database(root) as db:
        assert not db.execute(
            "SELECT 1 FROM price_events WHERE vendor='openai' AND run_id<>?", (rid,)
        ).fetchone()
    folder = tmp_path / "review"
    manifest = build(root, rid, 5005, folder, vendor="openai")
    assert manifest["vendor"] == "openai"
    assert len(manifest["samples"]["AC-08"]) == 20
    assert all(r["model_id"] in models for r in csv_read(folder / "sample20.csv"))
    assert "gemini" not in json.dumps(manifest["populations"])
    with TestClient(create_app(root, schedule=False)) as client:
        data = client.get("/vms/catalog").json()
        assert set(data["vendors"]) == set(results) == set(vendors())
        assert next(m for m in data["models"] if m["model_id"] == "gpt-4.1")[
            "model_page"
        ]["url"] == "https://developers.openai.com/api/docs/models/gpt-4.1"
        assert any(m["model_id"] == "gpt-6-luna" for m in data["models"])


def test_openai_reasoning_requires_positive_model_specific_evidence():
    text = (
        "Model ID: `test-model`\n\n## Model details\n"
        "- No reasoning token support\n\n## Examples\n- Reasoning token support\n"
    )
    doc = Document(
        "https://docs.invalid/model",
        "http_markdown",
        text,
        "2026-12-18T12:00:00Z",
        "synthetic",
        ("test-model",),
    )
    (row,) = parse("detail", doc)
    assert "reasoning" not in row["values"]


def test_missing_adjustment_basis_blocks_price_history(tmp_path, monkeypatch):
    from adapters import openai

    combine = openai.combine

    def drop_basis(fragments):
        combine(fragments)
        for row in fragments:
            if row["model_id"] == "gpt-6-luna":
                for price in row.get("prices", []):
                    if price.get("raw_unit") == "discount_from_standard":
                        del price["basis_evidence"]

    monkeypatch.setattr(openai, "combine", drop_basis)
    run(tmp_path, selected="openai", fixture=True)
    with database(tmp_path) as db:
        _, models = latest(db, "openai")
        luna = models["gpt-6-luna"]
        assert any(m.startswith("V-14") for m in luna["validation"]["messages"])
        discounts = [
            p for p in luna["prices"] if "background_window_hours" in p["condition"]
        ]
        assert discounts and all(
            p["status"] == "parse_failed" and "amount_usd" not in p for p in discounts
        )
        assert not db.execute(
            "SELECT 1 FROM price_events WHERE model_id='gpt-6-luna'"
        ).fetchone()


def test_openai_wrong_detail_and_missing_prices(tmp_path):
    config = vendors()["openai"]
    src = next(s for s in config["sources"] if s["id"] == "detail")
    doc = Document(
        src["url"].format(slug="gpt-6-luna"),
        src["method"],
        "Model ID: `gpt-6-sol`\n- 123,456 context window",
        "2026-12-21T00:00:00Z",
        "x",
        ("gpt-6-luna",),
    )
    assert not parse("detail", doc)

    class MissingRates(Replay):
        def get(self, source, url, ids=()):
            doc = super().get(source, url, ids)
            if source["id"] == "pricing":
                doc.text = "# Pricing\n"
            return doc

    def factory(config, root, record):
        return MissingRates(ROOT / "tests/fixtures/openai", root, record)

    result = run(tmp_path, selected="openai", fixture=True, factory=factory)
    assert result["openai"]["status"] == "adapter_broken"


def test_daybreak_price_gap_never_removes_prices(tmp_path):
    mid = "gpt-daybreak-red-latest"
    has_prices = True

    class DaybreakReplay(Replay):
        def get(self, source, url, ids=()):
            doc = super().get(source, url, ids)
            if source["id"] != "pricing" or not has_prices:
                return doc
            extra = (
                '\n<a id="text-tokens"></a>\nStandard\n'
                "| Model | Input | Output |\n| --- | --- | --- |\n"
                f"| {mid} | $2.00 | $8.00 |\n"
            )
            sha, text, _ = capture_body((doc.text + extra).encode())
            return replace(doc, sha=sha, text=text)

    def factory(config, root, record):
        return DaybreakReplay(ROOT / "tests/fixtures/openai", root, record)

    baseline = None
    for has_prices in (True, False, True):
        result = run(tmp_path, selected="openai", fixture=True, factory=factory)[
            "openai"
        ]
        assert result["status"] == "success"
        with database(tmp_path) as db:
            model = latest(db, "openai")[1][mid]
            if has_prices:
                assert "price_reason" not in model
            else:
                assert "input, output" in model["price_reason"]
            events = db.execute(
                "SELECT event FROM price_events WHERE vendor='openai' AND model_id=? ORDER BY rowid",
                (mid,),
            )
            observed = [r[0] for r in events]
            if baseline is None:
                baseline = observed
                assert len(baseline) >= 2 and set(baseline) == {"added"}
            assert observed == baseline
