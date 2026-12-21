import json

from core.app import database, run
from core.history import latest
from core.sources import ROOT, Replay, Unavailable, read_raw, vendors
from scripts.acceptance import build, csv_read

OPUS = "claude-opus-5-5"
HAIKU = "claude-haiku-5-5"
SONNET = "claude-sonnet-4-20250514"


def test_anthropic_replay_and_evidence(tmp_path):
    assert "anthropic" not in vendors()
    cfg = vendors(include_disabled=True)["anthropic"]
    configs = {**vendors(), "anthropic": {**cfg, "enabled": True}}
    root = tmp_path / "data"
    result = run(root, configs=configs, fixture=True)
    assert {r["status"] for r in result.values()} == {"success"}
    rid = result["anthropic"]["run_id"]
    with database(root) as db:
        _, models = latest(db, "anthropic")
        assert set(models) == {OPUS, HAIKU, SONNET}
        opus = models[OPUS]
        assert opus["context_window"] == {
            "status": "ok",
            "value": 1000000,
            "approximate": True,
        }
        assert opus["max_input_tokens"] == {"status": "not_published"}
        assert opus["max_output_tokens_by_mode"] == {
            "synchronous": 128000,
            "batch_beta": 300000,
        }
        assert {
            (v["kind"], v["value"]) for v in opus["knowledge_cutoff"]["values"]
        } == {("reliable", "2026-06"), ("training", "2026-06")}
        for kind, proof in opus["provenance"]["cutoff_by_kind"].items():
            assert kind in proof["locator"]
            assert proof["excerpt"] in read_raw(root, proof["raw_sha256"])
        assert opus["reasoning"]["always_on"] is True
        assert opus["reasoning"]["default"] == "high"
        assert models[HAIKU]["reasoning"]["default"] is None
        assert models[HAIKU]["max_output_tokens"]["status"] == "ok"
        assert models[SONNET]["aliases"] == ["claude-sonnet-4-0"]
        assert models[SONNET]["lifecycle"] == "retired"
        assert result["anthropic"]["model_errors"] == 1
        assert any(
            msg.startswith("V-13") for msg in models[SONNET]["validation"]["messages"]
        )
        assert not db.execute(
            "SELECT 1 FROM price_events WHERE vendor='anthropic' AND model_id=?",
            (SONNET,),
        ).fetchone()
        assert models[SONNET]["replacement_models"]["values"] == [OPUS]
        assert models[SONNET]["confirmed_shutdown_date"]["value"] == "2026-11-30"
        prices = {p["component"]: p for p in opus["prices"]}
        assert prices["input"]["amount_usd"] == "4.00"
        assert prices["output"]["amount_usd"] == "20.00"
        assert prices["tool_call"]["amount_usd"] == "0.010"
        assert prices["other"]["raw_unit"] == "per_container_hour"
        assert prices["other"]["condition"]["free_quota"] == "50 free hours per day"
        haiku = models[HAIKU]["prices"]
        for count, expected in ((100000, "1.00"), (100001, "2.00")):
            step = "<=100000" if count <= 100000 else ">100000"
            assert (
                next(
                    p["amount_usd"]
                    for p in haiku
                    if p["component"] == "input"
                    and p["condition"]["prompt_tokens"] == step
                )
                == expected
            )
        assert {
            (p["condition"]["cache_ttl"], p["condition"]["prompt_tokens"])
            for p in haiku
            if p["component"] == "cache_write"
        } == {
            ("5m", "<=100000"),
            ("1h", "<=100000"),
            ("5m", ">100000"),
            ("1h", ">100000"),
        }
        cache_events = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT info FROM price_events WHERE vendor='anthropic' AND model_id=?",
                (HAIKU,),
            )
            if json.loads(r[0])["component"] == "cache_write"
        ]
        assert len(cache_events) == 4
        requested = [
            json.loads(r[0]).get("url", "")
            for r in db.execute(
                "SELECT info FROM source_fetches WHERE vendor='anthropic'"
            )
        ]
        assert not any("opus-9-9" in url for url in requested)
    pack = tmp_path / "acceptance"
    build(root, rid, 6006, pack, vendor="anthropic")
    assert {
        r["model_id"]
        for r in csv_read(pack / "catalog.csv")
        if r["automatic"] == "present"
    } == set(models)


def test_anthropic_optional_failure_and_required_table(tmp_path):
    cfg = vendors(include_disabled=True)["anthropic"]
    configs = {"anthropic": cfg}
    first = run(tmp_path, configs=configs, fixture=True)["anthropic"]
    folder = ROOT / "tests/fixtures/anthropic"

    class ReplayFailure(Replay):
        def get(self, source, url, ids=()):
            if source["id"] == "effort":
                raise Unavailable("simulated DNS failure")
            doc = super().get(source, url, ids)
            if broken and source["id"] == "pricing":
                doc.text = "# Empty pricing"
            return doc

    def factory(config, root, record):
        return ReplayFailure(folder, root, record)

    broken = False
    second = run(tmp_path, configs=configs, fixture=True, factory=factory)["anthropic"]
    assert first["status"] == second["status"] == "success"
    with database(tmp_path) as db:
        assert (
            latest(db, "anthropic")[1][HAIKU]["reasoning"]["status"]
            == "source_unavailable"
        )
        assert latest(db, "anthropic")[1][OPUS]["knowledge_cutoff"]["status"] == "ok"
    broken = True
    failure = run(tmp_path, configs=configs, fixture=True, factory=factory)["anthropic"]
    assert failure["status"] == "adapter_broken"
    with database(tmp_path) as db:
        assert latest(db, "anthropic")[0]["run_id"] == second["run_id"]
        assert not db.execute(
            "SELECT 1 FROM price_events WHERE event='removed'"
        ).fetchone()


def test_three_vendor_failure_keeps_last_snapshot(tmp_path):
    registry = vendors(include_disabled=True)
    configs = {vendor: registry[vendor] for vendor in ("google", "openai", "anthropic")}
    initial = run(tmp_path, configs=configs, fixture=True)
    for target, message in zip(
        configs, ("DNS", "HTTP 429", "robots denied"), strict=True
    ):

        class Offline(Replay):
            def get(self, source, url, ids=(), *, failing_vendor=target, error=message):
                if source["id"] == "models" and self.folder.name == failing_vendor:
                    raise Unavailable(error)
                return super().get(source, url, ids)

        def factory(config, root, record):
            return Offline(ROOT / "tests/fixtures" / config["vendor"], root, record)

        before = {}
        with database(tmp_path) as db:
            for vendor in configs:
                before[vendor] = latest(db, vendor)[0]["run_id"]
        checked = run(tmp_path, configs=configs, fixture=True, factory=factory)
        assert checked[target]["status"] == "source_unavailable"
        assert all(checked[v]["status"] == "success" for v in configs if v != target)
        assert checked[target]["run_id"] != initial[target]["run_id"]
        with database(tmp_path) as db:
            assert latest(db, target)[0]["run_id"] == before[target]
