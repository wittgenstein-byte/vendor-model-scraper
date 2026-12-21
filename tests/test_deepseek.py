import gzip
import hashlib
import json
from dataclasses import replace

from fastapi.testclient import TestClient

from adapters.deepseek import parse
from core.app import database, run
from core.collect import collect
from core.history import latest
from core.models import merge
from core.sources import (
    ROOT,
    SECRET,
    Document,
    Replay,
    Unavailable,
    archive,
    read_raw,
    vendors,
)
from web.app import create_app

FLASH = "deepseek-flash"
PRO = "deepseek-v4-pro"
FIXTURE_DIR = ROOT / "tests/fixtures/deepseek"


def enabled_config():
    cfg = vendors(include_disabled=True)["deepseek"]
    return {**cfg, "enabled": True}


def test_deepseek_disabled_by_default_and_fixtures_clean():
    assert "deepseek" not in vendors()
    cfg = vendors(include_disabled=True)["deepseek"]
    assert cfg["enabled"] is False
    assert cfg["official_domains"] == ["api-docs.deepseek.com"]
    assert cfg["token_abbrev_base"] == 1024
    assert cfg["not_published"] == ["max_input_tokens", "knowledge_cutoff"]
    urls = [src["url"] for src in cfg["sources"]]
    assert all(url.startswith("https://api-docs.deepseek.com/") for url in urls)
    assert not any("llms.txt" in url or "/zh-cn/" in url for url in urls)

    manifest = json.loads((FIXTURE_DIR / "manifest.json").read_text("utf-8"))
    assert {entry["url"] for entry in manifest} == set(urls)
    for entry in manifest:
        path = FIXTURE_DIR / entry["file"]
        assert path.exists() and entry["file"].endswith(".gz")
        raw = gzip.decompress(path.read_bytes())
        assert hashlib.sha256(raw).hexdigest() == entry["sha256"]
        assert not SECRET.search(raw)


def test_deepseek_replay_ac04_specs_prices_reasoning_and_provenance(tmp_path):
    cfg = enabled_config()
    root = tmp_path / "data"
    result = run(root, configs={"deepseek": cfg}, fixture=True)
    assert result["deepseek"]["status"] == "success"
    assert result["deepseek"]["models"] == 2
    assert result["deepseek"]["warnings"] == 0
    assert result["deepseek"]["errors"] == 0

    with database(root) as db:
        _, models = latest(db, "deepseek")
        assert set(models) == {FLASH, PRO}

        flash = models[FLASH]
        pro = models[PRO]

        # Display names (checkpoint mapping), category, lifecycle, aliases
        assert flash["display_name"] == "DeepSeek-V4.1-Flash-1214"
        assert pro["display_name"] == "DeepSeek-V4-Pro-0813"
        assert flash["aliases"] == ["deepseek-v4-flash", "deepseek-v4-flash-vision-exp"]
        assert pro["aliases"] == []
        for model in (flash, pro):
            assert model["vendor"] == "deepseek"
            assert model["category"] == "text"
            assert model["lifecycle"] == "ga"
            assert model["validation"] == {"result": "pass", "messages": []}

            # AC-04: Base 1,024 tokens (1M == 1048576, 384K == 393216, approximate == False)
            assert model["context_window"] == {
                "status": "ok",
                "value": 1048576,
                "approximate": False,
            }
            assert model["max_output_tokens"]["status"] == "ok"
            assert model["max_output_tokens"]["value"] == 393216
            assert model["max_output_tokens"]["approximate"] is False
            assert model["max_output_tokens"]["default"] == 65536
            assert model["max_output_tokens_default"] == 65536
            assert model["max_output_tokens_by_mode"] == {
                "non_thinking_default": 8192,
                "thinking_default": 65536,
                "thinking_max_effort_default": 131072,
            }
            assert (
                model["provenance"]["max_output_tokens_default"]["source_url"]
                == "https://api-docs.deepseek.com/api/create-chat-completion.md"
            )

            # Unpublished fields
            assert model["max_input_tokens"] == {"status": "not_published"}
            assert model["knowledge_cutoff"] == {"status": "not_published"}

            # Reasoning effort levels, default, toggle, and documented aliases
            reasoning = model["reasoning"]
            assert reasoning["status"] == "ok"
            assert reasoning["supported"] is True
            assert reasoning["control"] == "effort"
            assert reasoning["levels"] == ["low", "high", "max"]
            assert reasoning["default"] == "high"
            assert reasoning["toggle_supported"] is True
            assert reasoning["aliases"] == {
                "minimal": "low",
                "medium": "high",
                "xhigh": "high",
                "ultra": "max",
            }

            # KR-01 / V-14 / V-15: Every provenance record verifies verbatim in raw archive
            for key, proof in model["provenance"].items():
                assert proof["source_url"].startswith("https://api-docs.deepseek.com/"), key
                assert 0 < len(proof["excerpt"]) <= 300, key
                assert proof["excerpt"] in read_raw(root, proof["raw_sha256"]), key

            assert len(model["prices"]) == 6
            schedules = set()
            for price in model["prices"]:
                assert price["status"] == "ok"
                assert price["currency"] == "USD"
                assert price["unit"] == "per_1m_tokens"
                assert price["service_tier"] == "standard"
                assert price["region"] is None
                cond = price["condition"]
                assert cond["billing_tier"] == "paid"
                assert cond["time_window"] in {"off_peak", "peak"}
                schedule = cond["time_window_schedule"]
                assert "01:00-04:00" in schedule and "06:00-10:00" in schedule
                assert "UTC" in schedule and "Chinese public holidays" in schedule
                schedules.add(schedule)
                for pkey in ("evidence", "basis_evidence"):
                    proof = price[pkey]
                    assert proof["source_url"] == "https://api-docs.deepseek.com/quick_start/pricing.md"
                    assert 0 < len(proof["excerpt"]) <= 300
                    assert proof["excerpt"] in read_raw(root, proof["raw_sha256"])
                assert "Chinese public holidays" in price["basis_evidence"]["excerpt"]
            # Identical non-time_window schedule string on off_peak & peak so V-05 pairs them
            assert len(schedules) == 1

        def price_map(model):
            return {
                (p["component"], p["condition"]["time_window"]): p["amount_usd"]
                for p in model["prices"]
            }

        assert price_map(flash) == {
            ("cache_read", "off_peak"): "0.003",
            ("cache_read", "peak"): "0.006",
            ("input", "off_peak"): "0.15",
            ("input", "peak"): "0.3",
            ("output", "off_peak"): "0.6",
            ("output", "peak"): "1.2",
        }
        assert price_map(pro) == {
            ("cache_read", "off_peak"): "0.022",
            ("cache_read", "peak"): "0.044",
            ("input", "off_peak"): "0.66",
            ("input", "peak"): "1.32",
            ("output", "off_peak"): "1.98",
            ("output", "peak"): "3.96",
        }

    # Verify FastAPI catalog endpoint serves DeepSeek models cleanly
    with TestClient(create_app(root, configs={"deepseek": cfg}, schedule=False)) as client:
        payload = client.get("/catalog").json()
        assert "deepseek" in payload["vendors"]
        assert payload["vendors"]["deepseek"]["scope"] == {
            "tier": "standard",
            "billing_tier": "paid",
            "region": None,
        }
        assert {m["model_id"] for m in payload["models"]} == {FLASH, PRO}


def test_deepseek_v05_peak_below_off_peak_warning(tmp_path):
    cfg = enabled_config()
    root = tmp_path / "data"

    class InvertedPeakReplay(Replay):
        def get(self, source, url, ids=()):
            doc = super().get(source, url, ids)
            if source["id"] != "pricing":
                return doc
            # Make peak input ($0.10) lower than off-peak input ($0.15) for deepseek-flash
            mutated = doc.text.replace("| $0.3 ", "| $0.10", 1)
            sha, text, _ = archive(self.root, mutated.encode("utf-8"))
            return replace(doc, sha=sha, text=text)

    status, models = collect(
        cfg,
        InvertedPeakReplay(FIXTURE_DIR, root, lambda _: None),
        root,
        "2026-12-18",
        lambda _: None,
    )
    assert status == "success"
    flash = next(m for m in models if m["model_id"] == FLASH)
    assert any(msg.startswith("V-05 ") for msg in flash["validation"]["messages"])
    assert flash["validation"]["result"] == "warning"


def test_deepseek_non_usd_currency_rejected_v12(tmp_path):
    cfg = enabled_config()
    root = tmp_path / "mixed"

    # Case 1: Single non-USD price cell -> V-12 error & parse_failed on that price
    class MixedCurrencyReplay(Replay):
        def get(self, source, url, ids=()):
            doc = super().get(source, url, ids)
            if source["id"] != "pricing":
                return doc
            mutated = doc.text.replace("$0.003", "¥0.02 ", 1)
            sha, text, _ = archive(self.root, mutated.encode("utf-8"))
            return replace(doc, sha=sha, text=text)

    status, models = collect(
        cfg,
        MixedCurrencyReplay(FIXTURE_DIR, root, lambda _: None),
        root,
        "2026-12-18",
        lambda _: None,
    )
    assert status == "success"
    flash = next(m for m in models if m["model_id"] == FLASH)
    bad = next(
        p
        for p in flash["prices"]
        if p["component"] == "cache_read" and p["condition"]["time_window"] == "off_peak"
    )
    assert bad["currency"] == "CNY"
    assert bad["status"] == "parse_failed"
    assert flash["prices_status"] == "parse_failed"
    assert any(msg.startswith("V-12 ") for msg in flash["validation"]["messages"])
    assert flash["validation"]["result"] == "error"

    # Case 2: All prices in CNY (e.g., accidental Chinese page) -> every price parse_failed
    # and run() blocks saving as adapter_broken, preserving prior USD snapshot
    db_root = tmp_path / "all_cny"
    first = run(db_root, configs={"deepseek": cfg}, fixture=True)["deepseek"]
    assert first["status"] == "success"

    class AllCnyReplay(Replay):
        def get(self, source, url, ids=()):
            doc = super().get(source, url, ids)
            if source["id"] != "pricing":
                return doc
            mutated = doc.text.replace("$", "¥")
            sha, text, _ = archive(self.root, mutated.encode("utf-8"))
            return replace(doc, sha=sha, text=text)

    def factory(config, dest, record):
        return AllCnyReplay(FIXTURE_DIR, dest, record)

    second = run(db_root, configs={"deepseek": cfg}, fixture=True, factory=factory)["deepseek"]
    assert second["status"] == "adapter_broken"
    with database(db_root) as db:
        last_run, models = latest(db, "deepseek")
        assert last_run["run_id"] == first["run_id"]
        assert all(p["currency"] == "USD" for p in models[PRO]["prices"])


def test_deepseek_html_transposed_colspan_rowspan_table(tmp_path):
    html = """
    <table>
      <tr><th colspan="3">MODEL</th><th>deepseek-flash(1)</th><th>deepseek-v4-pro</th></tr>
      <tr><td colspan="3">MODEL VERSION</td><td>DeepSeek-V4.1-Flash-1214</td><td>DeepSeek-V4-Pro-0813</td></tr>
      <tr><td colspan="3">CONTEXT LENGTH</td><td>1M</td><td>1M</td></tr>
      <tr><td colspan="3">MAX OUTPUT</td><td>MAXIMUM: 384K</td><td>MAXIMUM: 384K</td></tr>
      <tr><td rowspan="4">PRICING(2)</td><td rowspan="2">1M INPUT TOKENS / (CACHE MISS)</td><td>OFF-PEAK</td><td>$0.15</td><td>$0.66</td></tr>
      <tr><td>PEAK</td><td>$0.3</td><td>$1.32</td></tr>
      <tr><td rowspan="2">1M OUTPUT TOKENS</td><td>OFF-PEAK</td><td>$0.6</td><td>$1.98</td></tr>
      <tr><td>PEAK</td><td>$1.2</td><td>$3.96</td></tr>
    </table>
    <p>(2) Off-peak rates are half of the peak rates. Peak hours are 01:00 - 04:00 and 06:00 - 10:00 UTC, Monday through Friday, excluding Chinese public holidays. All other hours are off-peak, including weekends and Chinese public holidays in full.</p>
    """
    sha, text, _ = archive(tmp_path, html.encode("utf-8"))
    url = "https://api-docs.deepseek.com/quick_start/pricing.md"
    doc = Document(url, "http_markdown", text, "2026-12-18T04:13:14Z", sha)
    rows = parse("pricing", doc)
    assert {r["model_id"] for r in rows} == {FLASH, PRO}
    pro = next(r for r in rows if r["model_id"] == PRO)
    assert pro["values"]["context_window"] == {"value": 1048576, "approximate": False}
    assert pro["values"]["max_output_tokens"] == {"value": 393216, "approximate": False}
    assert {
        (p["component"], p["condition"]["time_window"]): p["amount_usd"]
        for p in pro["prices"]
    } == {
        ("input", "off_peak"): "0.66",
        ("input", "peak"): "1.32",
        ("output", "off_peak"): "1.98",
        ("output", "peak"): "3.96",
    }
    for price in pro["prices"]:
        assert len(price["evidence"]["excerpt"]) <= 300
        assert price["evidence"]["excerpt"] in text


def test_deepseek_fr09_evidence_check(tmp_path):
    cfg = enabled_config()
    body = b"MODEL | deepseek-v4-pro\nCONTEXT LENGTH | 1M\nOFF-PEAK | $0.66\n"
    sha, _, _ = archive(tmp_path, body)
    url = "https://api-docs.deepseek.com/quick_start/pricing.md"
    good = {
        "source_url": url,
        "raw_sha256": sha,
        "excerpt": "MODEL | deepseek-v4-pro",
        "method": "http_markdown",
        "fetched_at": "2026-12-18T04:13:14Z",
        "locator": "Model Details / deepseek-v4-pro",
    }
    docs = {(sha, url, "2026-12-18T04:13:14Z", "http_markdown")}

    for bad_proof in (
        None,
        {**good, "source_url": "https://untrusted.deepseek.invalid/pricing.md"},
        {**good, "excerpt": "FABRICATED EXCERPT NOT IN RAW"},
    ):
        item = {
            "model_id": PRO,
            "catalog": True,
            "values": {
                "display_name": "DeepSeek-V4-Pro-0813",
                "category": "text",
                "context_window": {"value": 1048576, "approximate": False},
            },
            "proof": {
                "model_id": good,
                "display_name": good,
                "category": good,
                "context_window": bad_proof,
            },
            "prices": [
                {
                    "status": "ok",
                    "component": "input",
                    "amount_usd": "0.66",
                    "currency": "USD",
                    "unit": "per_1m_tokens",
                    "service_tier": "standard",
                    "region": None,
                    "condition": {"billing_tier": "paid", "time_window": "off_peak"},
                    "evidence": good,
                    "basis_evidence": bad_proof,
                }
            ],
        }
        merged = merge(cfg, [item], {}, tmp_path, docs, "2026-12-18")[0]
        assert merged["context_window"] == {"status": "parse_failed"}
        assert merged["prices"][0]["status"] == "parse_failed"
        assert "amount_usd" not in merged["prices"][0]
        assert merged["validation"]["result"] == "error"


def test_deepseek_fr15_broken_pricing_and_optional_source_failure(tmp_path):
    cfg = enabled_config()
    root = tmp_path / "data"
    first = run(root, configs={"deepseek": cfg}, fixture=True)["deepseek"]
    assert first["status"] == "success"

    broken_pricing = False
    fail_thinking = True

    class FaultReplay(Replay):
        def get(self, source, url, ids=()):
            if fail_thinking and source["id"] == "thinking":
                raise Unavailable("simulated timeout")
            doc = super().get(source, url, ids)
            if broken_pricing and source["id"] == "pricing":
                doc.text = "# Models & Pricing\n\n(table removed)\n"
            return doc

    def factory(config, dest, record):
        return FaultReplay(FIXTURE_DIR, dest, record)

    # Optional source unavailable: run succeeds, reasoning -> source_unavailable, specs stay ok
    second = run(root, configs={"deepseek": cfg}, fixture=True, factory=factory)["deepseek"]
    assert second["status"] == "success"
    with database(root) as db:
        _, models = latest(db, "deepseek")
        assert models[PRO]["reasoning"] == {"status": "source_unavailable"}
        assert models[PRO]["context_window"]["value"] == 1048576
        assert models[PRO]["max_output_tokens_default"] == 65536

    # FR-15: Required pricing table broken -> adapter_broken, no fake removed events
    fail_thinking = False
    broken_pricing = True
    third = run(root, configs={"deepseek": cfg}, fixture=True, factory=factory)["deepseek"]
    assert third["status"] == "adapter_broken"
    with database(root) as db:
        last_run, models = latest(db, "deepseek")
        assert last_run["run_id"] == second["run_id"]
        assert set(models) == {FLASH, PRO}
        assert not db.execute(
            "SELECT 1 FROM price_events WHERE vendor='deepseek' AND event='removed'"
        ).fetchone()


def test_deepseek_kr02_price_history_replay(tmp_path):
    cfg = enabled_config()
    root = tmp_path / "history"

    # Run 1: Initial baseline -> 12 added events (6 per model)
    r1 = run(root, configs={"deepseek": cfg}, fixture=True)["deepseek"]
    assert r1["status"] == "success"
    with database(root) as db:
        events1 = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT info FROM price_events WHERE vendor='deepseek' ORDER BY rowid"
            )
        ]
        assert len(events1) == 12
        assert all(e["event"] == "added" for e in events1)

    # Run 2: Identical replay -> zero duplicate events
    r2 = run(root, configs={"deepseek": cfg}, fixture=True)["deepseek"]
    assert r2["status"] == "success"
    with database(root) as db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM price_events WHERE vendor='deepseek' AND run_id=?",
                (r2["run_id"],),
            ).fetchone()[0]
            == 0
        )

    # Run 3: Price change on deepseek-v4-pro input off-peak ($0.66 -> $0.80) and peak ($1.32 -> $1.60)
    class UpdatedPriceReplay(Replay):
        def __init__(self, folder, dest, record):
            super().__init__(folder, dest, record)
            self.files = {
                url: {**meta, "utc": "2026-12-20T04:13:14.000000Z"}
                for url, meta in self.files.items()
            }

        def get(self, source, url, ids=()):
            doc = super().get(source, url, ids)
            if source["id"] != "pricing":
                return doc
            mutated = doc.text.replace("$0.66", "$0.80", 1).replace("$1.32", "$1.60", 1)
            sha, text, _ = archive(self.root, mutated.encode("utf-8"))
            return replace(doc, sha=sha, text=text, at="2026-12-20T04:13:14.000000Z")

    def factory(config, dest, record):
        return UpdatedPriceReplay(FIXTURE_DIR, dest, record)

    r3 = run(root, configs={"deepseek": cfg}, fixture=True, factory=factory)["deepseek"]
    assert r3["status"] == "success"
    with database(root) as db:
        events3 = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT info FROM price_events WHERE vendor='deepseek' AND run_id=? ORDER BY rowid",
                (r3["run_id"],),
            )
        ]
        assert len(events3) == 2
        by_window = {e["condition"]["time_window"]: e for e in events3}
        assert set(by_window) == {"off_peak", "peak"}
        assert by_window["off_peak"]["event"] == "increase"
        assert by_window["off_peak"]["model_id"] == PRO
        assert by_window["off_peak"]["component"] == "input"
        assert by_window["off_peak"]["old_amount_usd"] == "0.66"
        assert by_window["off_peak"]["new_amount_usd"] == "0.80"
        assert by_window["off_peak"]["change_pct"] == "21.21"
        assert by_window["peak"]["event"] == "increase"
        assert by_window["peak"]["old_amount_usd"] == "1.32"
        assert by_window["peak"]["new_amount_usd"] == "1.60"
        assert by_window["peak"]["change_pct"] == "21.21"
        for ev in events3:
            assert ev["old_evidence"]["excerpt"] in read_raw(
                root, ev["old_evidence"]["raw_sha256"]
            )
            assert ev["new_evidence"]["excerpt"] in read_raw(
                root, ev["new_evidence"]["raw_sha256"]
            )

    # Run 4: Replay modified prices again -> zero duplicate events
    r4 = run(root, configs={"deepseek": cfg}, fixture=True, factory=factory)["deepseek"]
    assert r4["status"] == "success"
    with database(root) as db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM price_events WHERE vendor='deepseek' AND run_id=?",
                (r4["run_id"],),
            ).fetchone()[0]
            == 0
        )


def test_deepseek_updates_aliases_and_no_fabricated_shutdown_dates():
    manifest = {
        m["file"]: m
        for m in json.loads((FIXTURE_DIR / "manifest.json").read_text("utf-8"))
    }
    meta = manifest["updates.md.gz"]
    text = gzip.decompress((FIXTURE_DIR / "updates.md.gz").read_bytes()).decode("utf-8")
    doc = Document(meta["url"], "http_markdown", text, meta["utc"], meta["sha256"])
    rows = parse("updates", doc)
    flash_row = next(r for r in rows if r["model_id"] == FLASH)
    assert flash_row["values"]["aliases"] == [
        "deepseek-v4-flash",
        "deepseek-v4-flash-vision-exp",
    ]
    proof = flash_row["proof"]["aliases"]
    assert 0 < len(proof["excerpt"]) <= 300
    assert proof["excerpt"] in text
    assert all(not r.get("catalog") for r in rows)
    assert all("deprecation" not in r for r in rows)
    assert all(
        r["model_id"] not in {"deepseek-v4-flash", "deepseek-chat", "deepseek-reasoner"}
        for r in rows
    )
