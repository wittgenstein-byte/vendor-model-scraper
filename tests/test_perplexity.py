import gzip
import hashlib
import json
from copy import deepcopy
from decimal import Decimal

from fastapi.testclient import TestClient

from adapters.perplexity import parse
from core.app import database, run
from core.evidence import PROOF_FIELDS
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
    trusted,
    vendors,
)
from web.app import create_app

FIXTURE_DIR = ROOT / "tests/fixtures/perplexity"

EXPECTED_MODELS = {
    # Anthropic (4)
    "anthropic/claude-fable-5-2",
    "anthropic/claude-opus-5-5",
    "anthropic/claude-sonnet-5-5",
    "anthropic/claude-haiku-5-5",
    # OpenAI (11)
    "openai/gpt-6.3-astra",
    "openai/gpt-6.2-sol",
    "openai/gpt-6.2-astra",
    "openai/gpt-6.1-sol",
    "openai/gpt-6-astra",
    "openai/gpt-6-sol",
    "openai/gpt-6-luna",
    "openai/gpt-5.6-sol",
    "openai/gpt-5.6-terra",
    "openai/gpt-5.6-luna",
    "openai/gpt-5.5",
    # Google (7)
    "google/gemini-4-argon",
    "google/gemini-4-carbon",
    "google/gemini-4-hydrogen",
    "google/gemini-4-neon",
    "google/gemini-3.8-flash",
    "google/gemini-3.7-flash",
    "google/gemini-3.6-flash",
    # xAI (3)
    "xai/grok-4.7",
    "xai/grok-4.6",
    "xai/grok-4.5",
    # Z.AI (2)
    "perplexity/glm-5.3",
    "perplexity/glm-5.3-flash",
    # DeepSeek (1)
    "perplexity/deepseek-v4-pro-0813",
    # Moonshot AI (1)
    "perplexity/kimi-k3",
    # NVIDIA (1)
    "perplexity/nemotron-3.5-super-120b-a12b",
    # Perplexity (2)
    "perplexity/hydra-1-flash",
    "perplexity/sonar",
}


def enabled_config():
    cfg = vendors(include_disabled=True)["perplexity"]
    return {"perplexity": {**cfg, "enabled": True}}


def verify_proof(proof, cfg, root):
    assert isinstance(proof, dict)
    for key in PROOF_FIELDS:
        assert isinstance(proof.get(key), str) and proof[key].strip(), key
    assert trusted(proof["source_url"], cfg)
    assert len(proof["excerpt"]) <= 300
    raw = read_raw(root, proof["raw_sha256"])
    assert proof["excerpt"] in raw


def test_perplexity_config_disabled_and_fixtures_sanitized():
    # SRS §11: disabled by default pending live Terms/AUP approval.
    assert "perplexity" not in vendors()
    cfg = vendors(include_disabled=True)["perplexity"]
    assert cfg["enabled"] is False
    assert cfg["official_domains"] == ["docs.perplexity.ai"]
    assert cfg["token_abbrev_base"] is None
    assert cfg["not_published"] == ["max_input_tokens", "knowledge_cutoff"]
    assert cfg["pricing_scope"] == {
        "tier": "standard",
        "billing_tier": "paid",
        "region": None,
    }
    urls = [s["url"] for s in cfg["sources"]]
    assert urls == [
        "https://docs.perplexity.ai/docs/agent-api/models.md",
        "https://docs.perplexity.ai/docs/getting-started/pricing.md",
    ]

    # SRS §4.6: never reference legacy Sonar or Orchestrator API paths.
    for path in (
        ROOT / "vendors/perplexity.yaml",
        ROOT / "adapters/perplexity.py",
        FIXTURE_DIR / "manifest.json",
    ):
        text = path.read_text("utf-8")
        assert "/docs/legacy/sonar" not in text
        assert "/docs/orchestrator" not in text
        assert not SECRET.search(text.encode("utf-8"))

    # AC-05 / C-05: zero secret matches in compressed or uncompressed fixtures.
    manifest = json.loads((FIXTURE_DIR / "manifest.json").read_text("utf-8"))
    assert len(manifest) == 2
    by_url = {entry["url"]: entry for entry in manifest}
    assert set(by_url) == set(urls)
    assert by_url[urls[1]]["redacted"] is True
    for entry in manifest:
        raw_bytes = (FIXTURE_DIR / entry["file"]).read_bytes()
        assert not SECRET.search(raw_bytes)
        plain = gzip.decompress(raw_bytes)
        assert not SECRET.search(plain)
        assert hashlib.sha256(plain).hexdigest() == entry["sha256"]


def test_perplexity_replay_all_models_specs_prices_and_provenance(tmp_path):
    configs = enabled_config()
    cfg = configs["perplexity"]
    root = tmp_path / "data"
    result = run(root, configs=configs, fixture=True)
    assert result["perplexity"]["status"] == "success"
    assert result["perplexity"]["models"] == 32
    assert result["perplexity"]["warnings"] == 0
    assert result["perplexity"]["errors"] == 0

    with database(root) as db:
        _, models = latest(db, "perplexity")
        assert set(models) == EXPECTED_MODELS
        # Ensure non-Agent API models from pricing.md never leak into catalog.
        assert not any(
            mid.startswith(("pplx-embed", "pplx-decider", "guardian-"))
            or mid == "perplexity/auto"
            for mid in models
        )

        # Every model passes V-01..V-15 and satisfies KR-01 / V-14 / V-15.
        for mid, model in models.items():
            assert model["vendor"] == "perplexity"
            assert "/" in mid
            assert model["category"] == "text"
            assert model["lifecycle"] == "ga"
            assert model["validation"] == {"result": "pass", "messages": []}
            for key in ("model_id", "display_name", "category", "lifecycle"):
                verify_proof(model["provenance"][key], cfg, root)
            assert model["display_name"] in model["provenance"]["display_name"]["excerpt"]
            for field in (
                "context_window",
                "max_input_tokens",
                "max_output_tokens",
                "knowledge_cutoff",
                "reasoning",
            ):
                if model[field]["status"] == "ok":
                    verify_proof(model["provenance"][field], cfg, root)
            for price in model["prices"]:
                assert price["status"] == "ok"
                assert price["currency"] == "USD"
                verify_proof(price["evidence"], cfg, root)
                if "basis_evidence" in price or price["raw_unit"] in (
                    "multiple_of_input",
                    "multiple_of_standard",
                ):
                    verify_proof(price["basis_evidence"], cfg, root)

        # Per-model specs: hydra-1-flash and nemotron publish limits; sonar does not.
        sonar = models["perplexity/sonar"]
        assert sonar["display_name"] == "Sonar"
        for field in (
            "context_window",
            "max_input_tokens",
            "max_output_tokens",
            "knowledge_cutoff",
            "reasoning",
        ):
            assert sonar[field] == {"status": "not_published"}
        sonar_std = {
            p["component"]: p["amount_usd"]
            for p in sonar["prices"]
            if p["service_tier"] == "standard" and p["unit"] == "per_1m_tokens"
        }
        assert sonar_std == {
            "input": "0.25",
            "output": "2.50",
            "cache_read": "0.0625",
        }

        hydra = models["perplexity/hydra-1-flash"]
        assert hydra["display_name"] == "Perplexity Hydra 1 Flash"
        assert hydra["context_window"] == {"status": "ok", "value": 1048576}
        assert hydra["max_output_tokens"] == {"status": "ok", "value": 32768}
        assert hydra["max_input_tokens"] == {"status": "not_published"}
        assert hydra["knowledge_cutoff"] == {"status": "not_published"}
        assert hydra["reasoning"] == {"status": "not_published"}

        nemotron = models["perplexity/nemotron-3.5-super-120b-a12b"]
        assert nemotron["display_name"] == "Nemotron 3.5 Super"
        assert nemotron["context_window"] == {"status": "ok", "value": 1048576}
        assert nemotron["max_output_tokens"] == {"status": "ok", "value": 131072}
        assert nemotron["max_input_tokens"] == {"status": "not_published"}
        assert nemotron["knowledge_cutoff"] == {"status": "not_published"}
        assert nemotron["reasoning"] == {"status": "not_published"}

        kimi = models["perplexity/kimi-k3"]
        assert kimi["display_name"] == "Kimi K3"
        assert kimi["reasoning"]["status"] == "ok"
        assert kimi["reasoning"]["supported"] is True
        assert kimi["reasoning"]["control"] == "effort"
        assert kimi["reasoning"]["levels"] == [
            "minimal",
            "low",
            "medium",
            "high",
            "xhigh",
            "max",
        ]
        assert kimi["reasoning"]["default"] is None
        assert kimi["context_window"] == {"status": "not_published"}
        assert kimi["max_output_tokens"] == {"status": "not_published"}

        # Multi-bracket prompt pricing + % off input + service tiers.
        astra = models["openai/gpt-6.3-astra"]
        astra_std = {
            (p["component"], p["condition"].get("prompt_tokens")): Decimal(
                p["amount_usd"]
            )
            for p in astra["prices"]
            if p["service_tier"] == "standard" and p["unit"] == "per_1m_tokens"
        }
        assert astra_std == {
            ("input", "<=272000"): Decimal("8.00"),
            ("input", ">272000"): Decimal("16.00"),
            ("output", "<=272000"): Decimal("40.00"),
            ("output", ">272000"): Decimal("60.00"),
            ("cache_read", "<=272000"): Decimal("0.40"),
            ("cache_read", ">272000"): Decimal("0.80"),
            ("cache_write", "<=272000"): Decimal("10.00"),
            ("cache_write", ">272000"): Decimal("20.00"),
        }
        astra_priority = {
            (p["component"], p["condition"].get("prompt_tokens")): Decimal(
                p["amount_usd"]
            )
            for p in astra["prices"]
            if p["service_tier"] == "priority"
        }
        assert astra_priority[("input", "<=272000")] == Decimal(16)
        assert astra_priority[("output", ">272000")] == Decimal(120)
        astra_flex = [p for p in astra["prices"] if p["service_tier"] == "flex"]
        assert len(astra_flex) == 8
        assert all("HTTP 400" in p["condition"].get("note", "") for p in astra_flex)

        luna = models["openai/gpt-6-luna"]
        luna_flex = {
            (p["component"], p["condition"].get("prompt_tokens")): Decimal(
                p["amount_usd"]
            )
            for p in luna["prices"]
            if p["service_tier"] == "flex"
        }
        assert luna_flex == {
            ("input", "<=272000"): Decimal("0.05"),
            ("input", ">272000"): Decimal("0.10"),
            ("output", "<=272000"): Decimal("0.25"),
            ("output", ">272000"): Decimal("0.375"),
            ("cache_read", "<=272000"): Decimal("0.005"),
            ("cache_read", ">272000"): Decimal("0.01"),
            ("cache_write", "<=272000"): Decimal("0.0625"),
            ("cache_write", ">272000"): Decimal("0.125"),
        }
        assert all(
            "note" not in p["condition"]
            for p in luna["prices"]
            if p["service_tier"] == "flex"
        )
        # openai/gpt-5.5 shows "—" for cache write -> no cache_write rate fabricated.
        assert not any(
            p["component"] == "cache_write" for p in models["openai/gpt-5.5"]["prices"]
        )

        # Anthropic multi-bracket (<=100k / >100k) and standard-only tier.
        haiku = models["anthropic/claude-haiku-5-5"]
        assert {p["service_tier"] for p in haiku["prices"]} == {"standard"}
        haiku_tokens = {
            (p["component"], p["condition"].get("prompt_tokens")): Decimal(
                p["amount_usd"]
            )
            for p in haiku["prices"]
            if p["unit"] == "per_1m_tokens"
        }
        assert haiku_tokens == {
            ("input", "<=100000"): Decimal("0.10"),
            ("input", ">100000"): Decimal("0.50"),
            ("output", "<=100000"): Decimal("0.50"),
            ("output", ">100000"): Decimal("2.50"),
            ("cache_read", "<=100000"): Decimal("0.01"),
            ("cache_read", ">100000"): Decimal("0.05"),
            ("cache_write", "<=100000"): Decimal("0.125"),
            ("cache_write", ">100000"): Decimal("0.625"),
        }

        # xAI multi-bracket (<200k / >=200k) with escaped \< in markdown.
        grok = models["xai/grok-4.7"]
        grok_tokens = {
            (p["component"], p["condition"].get("prompt_tokens")): Decimal(
                p["amount_usd"]
            )
            for p in grok["prices"]
            if p["unit"] == "per_1m_tokens"
        }
        assert grok_tokens == {
            ("input", "<200000"): Decimal("2.00"),
            ("input", ">=200000"): Decimal("4.00"),
            ("output", "<200000"): Decimal("6.00"),
            ("output", ">=200000"): Decimal("12.00"),
            ("cache_read", "<200000"): Decimal("0.50"),
            ("cache_read", ">=200000"): Decimal("1.00"),
            ("cache_write", "<200000"): Decimal("2.00"),
            ("cache_write", ">=200000"): Decimal("4.00"),
        }

        # Google effective_to on Gemini 3.7 Flash & 3.8 Flash.
        for gmid in ("google/gemini-3.7-flash", "google/gemini-3.8-flash"):
            token_rates = [
                p for p in models[gmid]["prices"] if p["unit"] == "per_1m_tokens"
            ]
            assert len(token_rates) == 3
            assert all(p["effective_to"] == "2026-12-31" for p in token_rates)

        # Agent API tool pricing (8 tools from pricing.md).
        tool_rates = {
            (p["condition"]["tool"], p["condition"].get("search_type")): (
                p["component"],
                p["unit"],
                Decimal(p["amount_usd"]),
            )
            for p in sonar["prices"]
            if "tool" in (p.get("condition") or {})
        }
        assert tool_rates == {
            ("web_search", "web"): ("tool_call", "per_call", Decimal("0.0025")),
            ("web_search", "fast"): ("tool_call", "per_call", Decimal("0.001")),
            ("image_search", None): ("tool_call", "per_call", Decimal("0.0025")),
            ("fetch_url", None): ("tool_call", "per_call", Decimal("0.0005")),
            ("people_search", None): ("tool_call", "per_call", Decimal("0.005")),
            ("finance_search", None): ("tool_call", "per_call", Decimal("0.005")),
            ("sandbox", None): ("other", "per_20m_block", Decimal("0.03")),
            ("sandbox_sdk_web_search", None): (
                "tool_call",
                "per_call",
                Decimal("0.001"),
            ),
        }

    # Dashboard catalog API integration smoke test.
    with TestClient(create_app(root, configs=configs, schedule=False)) as client:
        data = client.get("/catalog").json()
        assert "perplexity" in data["vendors"]
        assert len(data["models"]) == 32


def test_perplexity_fr09_evidence_and_v12_currency_downgrade(tmp_path):
    cfg = enabled_config()["perplexity"]
    url = cfg["sources"][0]["url"]
    body = (
        b"## Available Models\n\n"
        b"> [tab] Perplexity\n>\n"
        b"> > Perplexity Hydra 1 Flash has a 1,048,576-token context window "
        b"and returns up to 32,768 output tokens.\n>\n"
        b"> | Model | Input (\\$/1M) | Output (\\$/1M) |\n"
        b"> | - | - | - |\n"
        b"> | `perplexity/hydra-1-flash` | 0.15 | 0.50 |\n"
    )
    sha, text, _ = archive(tmp_path, body)
    doc = Document(url, "http_markdown", text, "2026-12-18T04:13:11Z", sha)
    rows = parse("models", doc)
    assert len(rows) == 1
    docs = {(sha, url, doc.at, doc.method)}

    # FR-09 / V-14 / V-15: missing, untrusted domain, or mismatched excerpt -> parse_failed.
    for tamper in (
        lambda r: r["proof"].update(context_window=None),
        lambda r: r["proof"]["context_window"].update(
            source_url="https://untrusted.invalid/docs/agent-api/models.md"
        ),
        lambda r: r["proof"]["context_window"].update(excerpt="fabricated excerpt"),
    ):
        copy = deepcopy(rows)
        tamper(copy[0])
        merged = merge(cfg, copy, {}, tmp_path, docs, "2026-12-18")[0]
        assert merged["context_window"] == {"status": "parse_failed"}
        assert merged["validation"]["result"] == "error"

    # Bad price evidence -> price downgraded to parse_failed + V-13/V-14 error.
    bad_price = deepcopy(rows)
    bad_price[0]["prices"][0]["evidence"]["excerpt"] = "not in raw document"
    merged_price = merge(cfg, bad_price, {}, tmp_path, docs, "2026-12-18")[0]
    assert merged_price["prices"][0]["status"] == "parse_failed"
    assert merged_price["prices_status"] == "parse_failed"
    assert merged_price["validation"]["result"] == "error"

    # V-12: non-USD currency rejected with parse_failed + error.
    eur_body = (
        "## Available Models\n\n"
        "> [tab] Perplexity\n>\n"
        "> | Model | Input (€/1M) | Output (€/1M) |\n"
        "> | - | - | - |\n"
        "> | `perplexity/sonar` | €0.25 | €2.50 |\n"
    ).encode()
    eur_sha, eur_text, _ = archive(tmp_path, eur_body)
    eur_doc = Document(url, "http_markdown", eur_text, "2026-12-18T04:13:11Z", eur_sha)
    eur_rows = parse("models", eur_doc)
    eur_model = merge(
        cfg,
        eur_rows,
        {},
        tmp_path,
        {(eur_sha, url, eur_doc.at, eur_doc.method)},
        "2026-12-18",
    )[0]
    assert eur_model["prices_status"] == "parse_failed"
    assert any(m.startswith("V-12 ") for m in eur_model["validation"]["messages"])
    assert eur_model["validation"]["result"] == "error"


def test_perplexity_fr15_broken_tables_and_source_unavailable(tmp_path):
    configs = enabled_config()
    root = tmp_path / "data"
    first = run(root, configs=configs, fixture=True)["perplexity"]
    assert first["status"] == "success"

    mode = {"case": "broken_pricing"}

    class FaultReplay(Replay):
        def get(self, source, url, ids=()):
            if mode["case"] == "unavailable_pricing" and source["id"] == "pricing":
                raise Unavailable("simulated network failure")
            doc = super().get(source, url, ids)
            if mode["case"] == "broken_pricing" and source["id"] == "pricing":
                doc.text = "# Pricing\n\n## Agent API Pricing\n\nNo table here.\n"
            elif mode["case"] == "broken_models" and source["id"] == "models":
                doc.text = "# Agent API Models\n\nLayout changed.\n"
            elif mode["case"] == "broken_model_prices" and source["id"] == "models":
                doc.text = (
                    "## Available Models\n\n"
                    "> [tab] Perplexity\n>\n"
                    "> | Model | Input (\\$/1M) | Output (\\$/1M) |\n"
                    "> | - | - | - |\n"
                    "> | `perplexity/sonar` | TBD | TBD |\n"
                )
            return doc

    def factory(config, dest, record):
        return FaultReplay(FIXTURE_DIR, dest, record)

    for case, expected_status in (
        ("broken_pricing", "adapter_broken"),
        ("broken_models", "adapter_broken"),
        ("broken_model_prices", "adapter_broken"),
        ("unavailable_pricing", "source_unavailable"),
    ):
        mode["case"] = case
        res = run(root, configs=configs, fixture=True, factory=factory)["perplexity"]
        assert res["status"] == expected_status, case

    with database(root) as db:
        last_run, models = latest(db, "perplexity")
        assert last_run["run_id"] == first["run_id"]
        assert len(models) == 32
        assert not db.execute(
            "SELECT 1 FROM price_events WHERE vendor='perplexity' AND event='removed'"
        ).fetchone()


def test_perplexity_kr02_price_history_replay(tmp_path):
    configs = enabled_config()
    root = tmp_path / "data"
    run1 = run(root, configs=configs, fixture=True)["perplexity"]
    assert run1["status"] == "success"

    with database(root) as db:
        added_events = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT info FROM price_events WHERE vendor='perplexity' ORDER BY rowid"
            )
        ]
        assert len(added_events) == 596
        assert all(e["event"] == "added" for e in added_events)

    # Run 2: sonar input increases 0.25 -> 0.30 (+20.00%) and web_search standard increases $0.0025 -> $0.003 (+20.00%).
    step = {"utc": "2026-12-19T04:13:13Z"}

    class UpdatedReplay(Replay):
        def __init__(self, folder, dest, record):
            super().__init__(folder, dest, record)
            for meta in self.files.values():
                meta["utc"] = step["utc"]

        def get(self, source, url, ids=()):
            meta = self.files[url]
            raw = gzip.decompress((self.folder / meta["file"]).read_bytes()).decode(
                "utf-8"
            )
            if source["id"] == "models":
                updated = raw.replace(
                    "| `perplexity/sonar` | 0.25 | 2.50 | 0.0625 |",
                    "| `perplexity/sonar` | 0.30 | 2.50 | 0.0625 |",
                )
            else:
                updated = raw.replace(
                    "| **`web_search` (standard)** | \\$0.0025 per invocation |",
                    "| **`web_search` (standard)** | \\$0.003 per invocation |",
                )
            assert updated != raw
            sha, text, _ = archive(self.root, updated.encode("utf-8"))
            self.record(
                {
                    "source": source["id"],
                    "model_ids": list(ids),
                    "url": url,
                    "fetched_at": step["utc"],
                    "status": 200,
                    "sha": sha,
                    "redacted": False,
                    "seconds": 0,
                }
            )
            return Document(url, source["method"], text, step["utc"], sha, ids)

    def factory(config, dest, record):
        return UpdatedReplay(FIXTURE_DIR, dest, record)

    run2 = run(root, configs=configs, fixture=True, factory=factory)["perplexity"]
    assert run2["status"] == "success"

    with database(root) as db:
        run2_events = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT info FROM price_events WHERE vendor='perplexity' AND run_id=? ORDER BY rowid",
                (run2["run_id"],),
            )
        ]
        # 1 sonar input increase + 32 models * 1 web_search standard increase = 33 increase events.
        assert len(run2_events) == 33
        assert all(e["event"] == "increase" for e in run2_events)
        sonar_inc = next(
            e
            for e in run2_events
            if e["model_id"] == "perplexity/sonar" and e["component"] == "input"
        )
        assert sonar_inc["old_amount_usd"] == "0.25"
        assert sonar_inc["new_amount_usd"] == "0.30"
        assert sonar_inc["change_pct"] == "20.00"
        assert sonar_inc["old_evidence"]["raw_sha256"] != sonar_inc["new_evidence"]["raw_sha256"]
        assert "0.25" in sonar_inc["old_evidence"]["excerpt"]
        assert "0.30" in sonar_inc["new_evidence"]["excerpt"]

        ws_inc = next(
            e
            for e in run2_events
            if e["model_id"] == "perplexity/sonar"
            and e["component"] == "tool_call"
            and e["condition"].get("tool") == "web_search"
        )
        assert ws_inc["old_amount_usd"] == "0.0025"
        assert ws_inc["new_amount_usd"] == "0.003"
        assert ws_inc["change_pct"] == "20.00"

    # Run 3: unchanged replay -> zero duplicate price events.
    step["utc"] = "2026-12-20T04:13:13Z"
    run3 = run(root, configs=configs, fixture=True, factory=factory)["perplexity"]
    assert run3["status"] == "success"
    with database(root) as db:
        assert not db.execute(
            "SELECT 1 FROM price_events WHERE vendor='perplexity' AND run_id=?",
            (run3["run_id"],),
        ).fetchone()
