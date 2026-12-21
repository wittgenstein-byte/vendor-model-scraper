"""Offline unit, replay, conflict, deprecation, FR-09/15, and KR-02 tests for xAI."""

import ast
import gzip
import json
from dataclasses import replace
from decimal import Decimal

from fastapi.testclient import TestClient

from adapters.xai import parse
from core.app import database, run
from core.history import cleanup, latest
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
from scripts.acceptance import build, csv_read
from web.app import create_app

FIXTURE_DIR = ROOT / "tests/fixtures/xai"


def enabled_xai_config():
    cfg = vendors(include_disabled=True)["xai"]
    return {"xai": {**cfg, "enabled": True}}


def test_xai_disabled_by_default_pure_and_secret_free():
    assert "xai" not in vendors()
    cfg = vendors(include_disabled=True)["xai"]
    assert cfg["enabled"] is False
    assert cfg["official_domains"] == ["docs.grok.com"]
    assert cfg["pricing_scope"] == {
        "tier": "standard",
        "billing_tier": "paid",
        "region": None,
    }

    # Verify adapter isolation (no network, SQLite, or file I/O imports)
    tree = ast.parse((ROOT / "adapters/xai.py").read_text("utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    forbidden = {"httpx", "requests", "urllib", "sqlite3", "pathlib", "os", "socket"}
    assert not (imported & forbidden)

    # AC-05 / C-05: Zero secrets in YAML, adapter, and authentic Phase 0 fixtures
    for path in (ROOT / "vendors/xai.yaml", ROOT / "adapters/xai.py"):
        assert not SECRET.search(path.read_bytes()), path.name
    for path in FIXTURE_DIR.iterdir():
        raw = path.read_bytes()
        data = gzip.decompress(raw) if path.suffix == ".gz" else raw
        assert not SECRET.search(data), path.name


def test_xai_phase0_replay_specs_pricing_and_evidence(tmp_path):
    root = tmp_path / "data"
    result = run(root, configs=enabled_xai_config(), fixture=True)
    assert result["xai"]["status"] == "success"
    assert result["xai"]["errors"] == 0
    rid = result["xai"]["run_id"]

    with database(root) as db:
        _, models = latest(db, "xai")
        expected_text = {
            "grok-4.7",
            "grok-4.6",
            "grok-4.5",
            "grok-4.3",
            "grok-4.20-multi-agent-0309",
            "grok-4.20-0309-reasoning",
            "grok-4.20-0309-non-reasoning",
        }
        expected_media = {
            "grok-imagine-image",
            "grok-imagine-image-2.0",
            "grok-imagine-video",
            "grok-imagine-video-1.5",
            "grok-imagine-video-1.5-lite",
        }
        assert set(models) == expected_text | expected_media
        # Third-party models on docs.grok.com/build/ and Voice modes must never appear
        assert not any("claude" in mid or "gpt-" in mid or "gemini" in mid for mid in models)
        assert not any("voice" in mid for mid in models)

        # Grok 4.7 full ground truth against Phase 0 files
        g47 = models["grok-4.7"]
        assert g47["display_name"] == "Grok 4.7"
        assert g47["aliases"] == ["grok-4.7-latest"]
        assert g47["category"] == "text"
        assert g47["lifecycle"] == "ga"
        assert g47["context_window"] == {"status": "ok", "value": 500000}
        assert g47["max_input_tokens"] == {"status": "not_published"}
        assert g47["max_output_tokens"] == {
            "status": "ok",
            "value": None,
            "unlimited": True,
            "raw": "No text output limit",
        }
        assert g47["knowledge_cutoff"] == {
            "status": "ok",
            "values": [
                {
                    "value": "2026-05",
                    "precision": "month",
                    "kind": "training",
                    "raw": "May 2026",
                }
            ],
        }
        assert g47["reasoning"]["status"] == "ok"
        assert g47["reasoning"]["control"] == "effort"
        assert g47["reasoning"]["levels"] == ["low", "medium", "high", "xhigh"]
        assert g47["reasoning"]["default"] == "high"
        assert g47["validation"] == {"result": "pass", "messages": []}

        # NEVER copy Grok 4.7's cutoff or output limit note to other text models
        for mid in expected_text - {"grok-4.7"}:
            assert models[mid]["knowledge_cutoff"] == {"status": "not_published"}
            assert models[mid]["max_output_tokens"] == {"status": "not_published"}
            assert models[mid]["max_input_tokens"] == {"status": "not_published"}
            assert models[mid]["context_window"]["approximate"] is True

        # Reasoning ground truth from reasoning.md
        assert models["grok-4.6"]["reasoning"]["levels"] == [
            "low",
            "medium",
            "high",
            "xhigh",
        ]
        assert models["grok-4.6"]["reasoning"]["default"] == "high"
        assert models["grok-4.5"]["reasoning"]["levels"] == ["low", "medium", "high"]
        assert models["grok-4.5"]["reasoning"]["default"] == "high"
        assert models["grok-4.3"]["reasoning"]["levels"] == ["none", "low", "medium"]
        assert models["grok-4.3"]["reasoning"]["default"] == "low"

        # Pricing: long-context tiers (<200000 vs >=200000), FR-05 pricing.md priority, no cache_write
        std_global = [
            p
            for p in g47["prices"]
            if p["service_tier"] == "standard"
            and p["region"] is None
            and p["unit"] == "per_1m_tokens"
        ]
        assert {
            (p["component"], p["condition"]["prompt_tokens"]): p["amount_usd"]
            for p in std_global
        } == {
            ("input", "<200000"): "2.00",
            ("cache_read", "<200000"): "0.50",
            ("output", "<200000"): "6.00",
            ("input", ">=200000"): "4.00",
            ("cache_read", ">=200000"): "1.00",
            ("output", ">=200000"): "12.00",
        }
        assert all(
            p["evidence"]["source_url"] == "https://docs.grok.com/developers/pricing.md"
            for p in std_global
        )
        assert not any(
            p["component"] == "cache_write"
            for m in models.values()
            for p in m["prices"]
        )
        # Grok Build-only "Grok 4.7 Fast" must NOT be included
        assert not any(p["service_tier"] == "fast" for p in g47["prices"])

        # US regional endpoint pricing (1.1x) ONLY on grok-4.7 and grok-4.6
        for mid in ("grok-4.7", "grok-4.6"):
            us_rates = [p for p in models[mid]["prices"] if p["region"] == "us"]
            assert {
                (p["component"], p["condition"]["prompt_tokens"]): p["amount_usd"]
                for p in us_rates
            } == {
                ("input", "<200000"): "2.20",
                ("cache_read", "<200000"): "0.55",
                ("output", "<200000"): "6.60",
                ("input", ">=200000"): "4.40",
                ("cache_read", ">=200000"): "1.10",
                ("output", ">=200000"): "13.20",
            }
            assert all(p.get("basis_evidence") for p in us_rates)
        for mid in expected_text - {"grok-4.7", "grok-4.6"}:
            assert not any(p["region"] == "us" for p in models[mid]["prices"])

        # Batch (20% off -> 0.8x) and Priority (2x) tiers
        batch_g47 = [p for p in g47["prices"] if p["service_tier"] == "batch"]
        assert {
            (p["component"], p["condition"]["prompt_tokens"]): p["amount_usd"]
            for p in batch_g47
        } == {
            ("input", "<200000"): "1.60",
            ("cache_read", "<200000"): "0.40",
            ("output", "<200000"): "4.80",
            ("input", ">=200000"): "3.20",
            ("cache_read", ">=200000"): "0.80",
            ("output", ">=200000"): "9.60",
        }
        priority_g47 = [p for p in g47["prices"] if p["service_tier"] == "priority"]
        assert {
            (p["component"], p["condition"]["prompt_tokens"]): p["amount_usd"]
            for p in priority_g47
        } == {
            ("input", "<200000"): "4.00",
            ("cache_read", "<200000"): "1.00",
            ("output", "<200000"): "12.00",
            ("input", ">=200000"): "8.00",
            ("cache_read", ">=200000"): "2.00",
            ("output", ">=200000"): "24.00",
        }

        # Tool call pricing ($5 / 1k calls -> 0.005 per_call passing V-02)
        tools_g47 = {
            (p["condition"]["tool"], p["condition"].get("item")): p
            for p in g47["prices"]
            if "tool" in p["condition"]
        }
        web_search = tools_g47[("web_search", None)]
        assert web_search["component"] == "tool_call"
        assert web_search["unit"] == "per_call"
        assert web_search["raw_unit"] == "per_1k_calls"
        assert Decimal(web_search["amount_usd"]) == Decimal("0.005")
        assert Decimal(tools_g47[("code_execution", None)]["amount_usd"]) == Decimal("0.005")
        assert Decimal(tools_g47[("attachment_search", None)]["amount_usd"]) == Decimal("0.005")
        assert Decimal(tools_g47[("collections_search", None)]["amount_usd"]) == Decimal("0.0025")
        assert Decimal(tools_g47[("x_search", "post")]["amount_usd"]) == Decimal("0.005")
        assert Decimal(tools_g47[("x_search", "profile")]["amount_usd"]) == Decimal("0.01")

        # Image & video models: category + not_applicable specs + unit rates
        assert models["grok-imagine-image"]["category"] == "image"
        assert models["grok-imagine-image"]["context_window"] == {"status": "not_applicable"}
        assert models["grok-imagine-image"]["prices"][0]["amount_usd"] == "0.02"
        assert models["grok-imagine-image"]["prices"][0]["unit"] == "per_image"
        assert models["grok-imagine-image-2.0"]["prices"][0]["amount_usd"] == "0.04"
        assert models["grok-imagine-video"]["category"] == "video"
        assert models["grok-imagine-video"]["reasoning"] == {"status": "not_applicable"}
        assert models["grok-imagine-video"]["prices"][0]["amount_usd"] == "0.050"
        assert models["grok-imagine-video"]["prices"][0]["unit"] == "per_second"
        assert models["grok-imagine-video-1.5"]["prices"][0]["amount_usd"] == "0.080"
        assert models["grok-imagine-video-1.5-lite"]["prices"][0]["amount_usd"] == "0.020"

        # KR-01 / V-14 / V-15: Every provenance & price excerpt verified verbatim in raw archive
        for m in models.values():
            for proof in m["provenance"].values():
                assert proof["source_url"].startswith("https://docs.grok.com/")
                assert len(proof["excerpt"]) <= 300
                assert proof["excerpt"] in read_raw(root, proof["raw_sha256"])
            for p in m["prices"]:
                for key in ("evidence", "basis_evidence"):
                    if key in p:
                        ev = p[key]
                        assert ev["source_url"].startswith("https://docs.grok.com/")
                        assert len(ev["excerpt"]) <= 300
                        assert ev["excerpt"] in read_raw(root, ev["raw_sha256"])

        # Only /developers/ and /llms.txt URLs were fetched
        fetched_urls = [
            json.loads(r[0])["url"]
            for r in db.execute("SELECT info FROM source_fetches WHERE vendor='xai'")
        ]
        assert all(
            u == "https://docs.grok.com/llms.txt"
            or u.startswith("https://docs.grok.com/developers/")
            for u in fetched_urls
        )

    # Acceptance pack evidence verification: 100% pass, 0 missing/failed
    pack = tmp_path / "acceptance"
    manifest = build(root, rid, 7007, pack, vendor="xai")
    assert manifest["vendor"] == "xai"
    counts = csv_read(pack / "evidence-counts.csv")
    assert sum(int(r["expected"]) for r in counts) > 300
    assert all(int(r["missing"]) == 0 and int(r["failed"]) == 0 for r in counts)

    # Dashboard /catalog integration check
    with TestClient(
        create_app(root, configs=enabled_xai_config(), schedule=False)
    ) as client:
        catalog = client.get("/catalog").json()
        assert "xai" in catalog["vendors"]
        assert catalog["vendors"]["xai"]["domains"] == ["docs.grok.com"]
        assert any(m["model_id"] == "grok-4.7" for m in catalog["models"])


def test_llms_txt_strict_developers_models_filtering():
    # Authentic Phase 0 llms.txt has /build/agents-window/models/{claude,gpt,gemini,grok}* -> all rejected
    raw_llms = gzip.decompress((FIXTURE_DIR / "llms.txt.gz").read_bytes()).decode("utf-8")
    doc = Document(
        "https://docs.grok.com/llms.txt",
        "http_markdown",
        raw_llms,
        "2026-12-18T04:13:29+00:00",
        "a" * 64,
    )
    assert parse("index", doc) == []

    # Targeted synthetic llms.txt: only /developers/models/grok-*.md is accepted
    synthetic_llms = (
        "- [Third-party Claude](https://docs.grok.com/build/agents-window/models/claude-opus-5-5.md)\n"
        "- [Grok Build 4.7](https://docs.grok.com/build/agents-window/models/grok-4-7.md)\n"
        "- [Untrusted host](https://evil.invalid/developers/models/grok-4.5.md)\n"
        "- [Image detail](https://docs.grok.com/developers/models/grok-imagine-image-2.0.md)\n"
        "- [Grok 4.5](https://docs.grok.com/developers/models/grok-4.5.md)\n"
        "- [Grok 4.3](https://docs.grok.com/developers/models/grok-4.3.md)\n"
    )
    doc2 = replace(doc, text=synthetic_llms)
    rows = parse("index", doc2)
    assert [(r["model_id"], r["catalog_links"]) for r in rows] == [
        ("grok-4.5", [("detail", "grok-4.5")]),
        ("grok-4.3", [("detail", "grok-4.3")]),
    ]


def test_reasoning_effort_conflict_dual_provenance_and_wrong_detail(tmp_path):
    """Targeted synthetic detail pages for grok-4.3 & grok-4.5 disagreeing with reasoning.md."""
    # Authentic Phase 0 did not capture grok-4.3.md or grok-4.5.md; test SRS §4.10 conflict explicitly.
    detail_43 = (
        "# Grok 4.3\n\n"
        "## At a glance\n"
        "- **Context window:** 1,000,000 tokens\n"
        "- **Model name:** `grok-4.3`\n\n"
        "## Capabilities\n"
        "- **Reasoning:** Yes\n"
        "- **Reasoning efforts (supported):** `low`, `medium`, `high`\n"
        "- **Reasoning efforts (default):** `medium`\n"
    )
    detail_45 = (
        "# Grok 4.5\n\n"
        "## At a glance\n"
        "- **Context window:** 500,000 tokens\n"
        "- **Model name:** `grok-4.5`\n\n"
        "## Capabilities\n"
        "- **Reasoning:** Yes\n"
        "- **Reasoning efforts (supported):** `low`, `medium`, `high`, `xhigh`\n"
        "- **Reasoning efforts (default):** `high`\n"
    )
    # Wrong model ID declared on grok-4.6 detail page must be rejected cleanly
    detail_46_wrong = (
        "# Grok 4.5\n\n"
        "- **Model name:** `grok-4.5`\n"
        "- **Context window:** 128,000 tokens\n"
    )
    extra_details = {
        "https://docs.grok.com/developers/models/grok-4.3.md": detail_43,
        "https://docs.grok.com/developers/models/grok-4.5.md": detail_45,
        "https://docs.grok.com/developers/models/grok-4.6.md": detail_46_wrong,
    }

    class ConflictReplay(Replay):
        def get(self, source, url, ids=()):
            if url in extra_details:
                sha, text, _ = archive(self.root, extra_details[url].encode("utf-8"))
                self.record(
                    {
                        "source": source["id"],
                        "model_ids": list(ids),
                        "url": url,
                        "fetched_at": "2026-12-18T04:13:30+00:00",
                        "status": 200,
                        "sha": sha,
                        "redacted": False,
                        "seconds": 0,
                    }
                )
                return Document(url, source["method"], text, "2026-12-18T04:13:30+00:00", sha, ids)
            doc = super().get(source, url, ids)
            if source["id"] == "index":
                extra = (
                    "\n- [Grok 4.3](https://docs.grok.com/developers/models/grok-4.3.md)"
                    "\n- [Grok 4.5](https://docs.grok.com/developers/models/grok-4.5.md)"
                    "\n- [Grok 4.6](https://docs.grok.com/developers/models/grok-4.6.md)\n"
                )
                sha, text, _ = archive(self.root, (doc.text + extra).encode("utf-8"))
                return replace(doc, sha=sha, text=text)
            return doc

    def factory(config, root, record):
        return ConflictReplay(FIXTURE_DIR, root, record)

    root = tmp_path / "conflict"
    res = run(root, configs=enabled_xai_config(), fixture=True, factory=factory)["xai"]
    assert res["status"] == "success"
    with database(root) as db:
        _, models = latest(db, "xai")
        # Both grok-4.3 and grok-4.5 emit status="conflict" with BOTH sides + complete §3.6 provenance
        for mid, expected_detail_levels, expected_guide_levels in (
            ("grok-4.3", ["low", "medium", "high"], ["none", "low", "medium"]),
            ("grok-4.5", ["low", "medium", "high", "xhigh"], ["low", "medium", "high"]),
        ):
            r = models[mid]["reasoning"]
            assert r["status"] == "conflict"
            assert len(r["choices"]) == 2
            by_url = {c["evidence"]["source_url"]: c for c in r["choices"]}
            detail_url = f"https://docs.grok.com/developers/models/{mid}.md"
            guide_url = "https://docs.grok.com/developers/model-capabilities/text/reasoning.md"
            assert set(by_url) == {detail_url, guide_url}
            assert by_url[detail_url]["value"]["levels"] == expected_detail_levels
            assert by_url[guide_url]["value"]["levels"] == expected_guide_levels
            for choice in r["choices"]:
                ev = choice["evidence"]
                assert ev["excerpt"] in read_raw(root, ev["raw_sha256"])
            assert "W reasoning ข้อมูลขัดกัน" in models[mid]["validation"]["messages"]
            # Exact context window from detail supersedes approximate table value without conflict
            assert models[mid]["context_window"]["status"] == "ok"
            assert "approximate" not in models[mid]["context_window"]

        # Agreeing grok-4.7 must NOT falsely conflict
        assert models["grok-4.7"]["reasoning"]["status"] == "ok"
        # Wrong detail page on grok-4.6 must NOT overwrite its 500k context window
        assert models["grok-4.6"]["context_window"]["value"] == 500000


def test_retired_and_redirected_models_srs_3_7(tmp_path):
    """Targeted synthetic deprecation test verifying SRS §3.7 routing vs explicit replacement."""
    base_cfg = enabled_xai_config()["xai"]
    dep_url = "https://docs.grok.com/developers/migration/may-15-retirement.md"
    cfg = {
        **base_cfg,
        "sources": [
            *base_cfg["sources"],
            {
                "id": "deprecations",
                "url": dep_url,
                "method": "http_markdown",
                "provides": [
                    "lifecycle",
                    "confirmed_shutdown_date",
                    "replacement_models",
                ],
            },
        ],
    }
    synthetic_dep = (
        "## Model retirements\n\n"
        "| Model | Status | Retirement date | Migration |\n"
        "| --- | --- | --- | --- |\n"
        "| `grok-3` | Retired | May 15, 2026 | Routed to `grok-4.3`; migrate to `grok-4.3` |\n"
        "| `grok-3-mini` | Deprecated | — | Requests are automatically routed to `grok-4.3` |\n"
    )
    synthetic_models = (
        "### Text API Pricing\n\n"
        "| Model | Context | Input / 1M tokens | Cached input / 1M tokens | Output / 1M tokens |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| grok-3 (Retired) | 128k | $1.25 | $0.20 | $2.50 |\n"
        "| grok-3-mini (Deprecated) | 128k | $1.25 | $0.20 | $2.50 |\n"
        "| grok-4.3 (< 200k prompt tokens) | 1M | $1.25 | $0.20 | $2.50 |\n"
    )

    sha_m, raw_m, _ = archive(tmp_path, synthetic_models.encode("utf-8"))
    sha_d, raw_d, _ = archive(tmp_path, synthetic_dep.encode("utf-8"))
    at = "2026-12-18T04:13:20+00:00"
    m_url = "https://docs.grok.com/developers/models.md"
    m_doc = Document(m_url, "http_markdown", raw_m, at, sha_m)
    d_doc = Document(dep_url, "http_markdown", raw_d, at, sha_d)
    rows = parse("models", m_doc) + parse("deprecations", d_doc)
    for row in rows:
        row.setdefault("source", "models")
    merged = {
        m["model_id"]: m
        for m in merge(
            cfg,
            rows,
            {},
            tmp_path,
            {(sha_m, m_url, at, "http_markdown"), (sha_d, dep_url, at, "http_markdown")},
            "2026-12-18",
        )
    }

    # Explicit retirement date + explicit migration recommendation -> ok with §3.7 provenance
    g3 = merged["grok-3"]
    assert g3["lifecycle"] == "retired"
    assert g3["confirmed_shutdown_date"] == {
        "status": "ok",
        "value": "2026-05-15",
        "precision": "day",
        "raw": "May 15, 2026",
    }
    assert g3["replacement_models"] == {"status": "ok", "values": ["grok-4.3"]}
    assert g3["provenance"]["replacement_models"][0]["model_id"] == "grok-4.3"
    assert (
        g3["provenance"]["replacement_models"][0]["evidence"]["excerpt"]
        in read_raw(tmp_path, sha_d)
    )

    # Routing-only without shutdown date or recommendation -> NOT fabricated per §3.7
    g3m = merged["grok-3-mini"]
    assert g3m["lifecycle"] == "deprecated"
    assert g3m["confirmed_shutdown_date"] == {"status": "not_published"}
    assert g3m["replacement_models"] == {"status": "not_published"}


def test_fr09_invalid_evidence_downgrades_to_parse_failed(tmp_path):
    cfg = enabled_xai_config()["xai"]
    url = "https://docs.grok.com/developers/models.md"
    sha, _, _ = archive(tmp_path, b"| grok-4.7 (< 200k prompt tokens) | 500k | $2.00 | $0.50 | $6.00 |\n")
    at = "2026-12-18T04:13:20+00:00"
    good = {
        "source_url": url,
        "fetched_at": at,
        "method": "http_markdown",
        "locator": "Models / grok-4.7",
        "excerpt": "| grok-4.7 (< 200k prompt tokens) | 500k | $2.00 | $0.50 | $6.00 |",
        "raw_sha256": sha,
    }
    docs = {(sha, url, at, "http_markdown")}

    for bad_proof in (
        None,
        {**good, "source_url": "https://docs.grok.com.evil.invalid/developers/models.md"},
        {**good, "excerpt": "fabricated text not in document"},
    ):
        row = {
            "model_id": "grok-4.7",
            "catalog": True,
            "source": "models",
            "values": {
                "display_name": "Grok 4.7",
                "category": "text",
                "lifecycle": "ga",
                "context_window": {"value": 500000},
            },
            "proof": {
                "model_id": good,
                "display_name": good,
                "category": good,
                "lifecycle": good,
                "context_window": bad_proof,
            },
            "prices": [
                {
                    "status": "ok",
                    "component": "input",
                    "amount_usd": "2.00",
                    "currency": "USD",
                    "unit": "per_1m_tokens",
                    "service_tier": "standard",
                    "region": None,
                    "condition": {"billing_tier": "paid"},
                    "evidence": bad_proof,
                },
                {
                    "status": "ok",
                    "component": "output",
                    "amount_usd": "6.00",
                    "currency": "USD",
                    "unit": "per_1m_tokens",
                    "service_tier": "standard",
                    "region": None,
                    "condition": {"billing_tier": "paid"},
                    "evidence": good,
                },
            ],
        }
        m = merge(cfg, [row], {}, tmp_path, docs, "2026-12-18")[0]
        assert m["context_window"] == {"status": "parse_failed"}
        assert m["prices_status"] == "parse_failed"
        assert m["validation"]["result"] == "error"


def test_fr15_broken_pricing_and_optional_source_failure(tmp_path):
    configs = enabled_xai_config()
    first = run(tmp_path, configs=configs, fixture=True)["xai"]
    assert first["status"] == "success"

    mode = {"fail_reasoning": False, "break_pricing": False, "break_models": False}

    class FaultReplay(Replay):
        def get(self, source, url, ids=()):
            if mode["fail_reasoning"] and source["id"] == "reasoning":
                raise Unavailable("simulated timeout")
            doc = super().get(source, url, ids)
            if mode["break_pricing"] and source["id"] == "pricing":
                # Even if Tools section remained, missing Text API Pricing table MUST trip FR-15
                broken_body = (
                    "# Pricing\n\n### Tool invocation costs\n"
                    "| Tool | Tool Name | Description | Cost / 1k Calls |\n"
                    "| --- | --- | --- | --- |\n"
                    "| Web Search | `web_search` | Search | $5 |\n"
                )
                return replace(doc, text=broken_body)
            if mode["break_models"] and source["id"] == "models":
                return replace(doc, text="# Models temporarily restructured\n")
            return doc

    def factory(config, root, record):
        return FaultReplay(FIXTURE_DIR, root, record)

    # Optional source failure: reasoning.md fails -> grok-4.6 is source_unavailable, grok-4.7 still ok from detail
    mode["fail_reasoning"] = True
    second = run(tmp_path, configs=configs, fixture=True, factory=factory)["xai"]
    assert second["status"] == "success"
    with database(tmp_path) as db:
        _, ms = latest(db, "xai")
        assert ms["grok-4.6"]["reasoning"]["status"] == "source_unavailable"
        assert ms["grok-4.7"]["reasoning"]["status"] == "ok"
        assert ms["grok-4.7"]["knowledge_cutoff"]["status"] == "ok"

    # FR-15: Broken pricing table -> adapter_broken, preserves snapshot, zero fake removals
    mode["fail_reasoning"] = False
    mode["break_pricing"] = True
    bad_price = run(tmp_path, configs=configs, fixture=True, factory=factory)["xai"]
    assert bad_price["status"] == "adapter_broken"

    # FR-15: Broken models table -> adapter_broken, preserves snapshot, zero fake removals
    mode["break_pricing"] = False
    mode["break_models"] = True
    bad_models = run(tmp_path, configs=configs, fixture=True, factory=factory)["xai"]
    assert bad_models["status"] == "adapter_broken"

    with database(tmp_path) as db:
        last_run, ms = latest(db, "xai")
        assert last_run["run_id"] == second["run_id"]
        assert len(ms) == 12
        assert not db.execute(
            "SELECT 1 FROM price_events WHERE vendor='xai' AND event='removed'"
        ).fetchone()
        assert not db.execute(
            "SELECT 1 FROM model_changes WHERE vendor='xai' AND json_extract(info, '$.change')='removed_model'"
        ).fetchone()


def test_kr02_price_history_replay_and_retention(tmp_path):
    configs = enabled_xai_config()
    root = tmp_path / "history"
    override_input = {"value": None}

    class PriceShiftReplay(Replay):
        def get(self, source, url, ids=()):
            doc = super().get(source, url, ids)
            new_val = override_input["value"]
            if new_val is None:
                return doc
            if source["id"] in ("pricing", "models"):
                updated = doc.text.replace(
                    "| grok-4.7 (< 200k prompt tokens) | 500k | $2.00 | $0.50 | $6.00 |",
                    f"| grok-4.7 (< 200k prompt tokens) | 500k | ${new_val} | $0.50 | $6.00 |",
                )
                sha, text, _ = archive(self.root, updated.encode("utf-8"))
                return replace(doc, sha=sha, text=text)
            if source["id"] == "detail" and "grok-4.7" in url:
                updated = doc.text.replace(
                    "| Input | $2.00 | $4.00 |",
                    f"| Input | ${new_val} | $4.00 |",
                )
                sha, text, _ = archive(self.root, updated.encode("utf-8"))
                return replace(doc, sha=sha, text=text)
            return doc

    def factory(config, r, record):
        return PriceShiftReplay(FIXTURE_DIR, r, record)

    # Run 1: initial baseline -> added
    r1 = run(root, configs=configs, fixture=True, factory=factory)["xai"]
    assert r1["status"] == "success"

    # Run 2: unchanged -> zero duplicate price events
    r2 = run(root, configs=configs, fixture=True, factory=factory)["xai"]
    assert r2["status"] == "success"
    with database(root) as db:
        assert not db.execute(
            "SELECT 1 FROM price_events WHERE vendor='xai' AND run_id=?",
            (r2["run_id"],),
        ).fetchone()

    # Run 3: grok-4.7 <200k input increases $2.00 -> $2.50 (+25.00%), US regional $2.20 -> $2.75
    override_input["value"] = "2.50"
    r3 = run(root, configs=configs, fixture=True, factory=factory)["xai"]
    assert r3["status"] == "success"

    # Run 4: grok-4.7 <200k input decreases $2.50 -> $2.00 (-20.00%)
    override_input["value"] = None
    r4 = run(root, configs=configs, fixture=True, factory=factory)["xai"]
    assert r4["status"] == "success"

    with database(root) as db:
        events = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT info FROM price_events WHERE vendor='xai' AND model_id='grok-4.7' ORDER BY rowid"
            )
        ]
        std_input_events = [
            e
            for e in events
            if e["component"] == "input"
            and e["service_tier"] == "standard"
            and e["region"] is None
            and e["condition"].get("prompt_tokens") == "<200000"
        ]
        assert [e["event"] for e in std_input_events] == [
            "added",
            "increase",
            "decrease",
        ]
        assert std_input_events[1]["old_amount_usd"] == "2.00"
        assert std_input_events[1]["new_amount_usd"] == "2.50"
        assert std_input_events[1]["change_pct"] == "25.00"
        assert std_input_events[1]["old_evidence"] and std_input_events[1]["new_evidence"]
        assert std_input_events[2]["change_pct"] == "-20.00"

        us_input_events = [
            e
            for e in events
            if e["component"] == "input"
            and e["service_tier"] == "standard"
            and e["region"] == "us"
            and e["condition"].get("prompt_tokens") == "<200000"
        ]
        assert [e["event"] for e in us_input_events] == ["added", "increase", "decrease"]
        assert us_input_events[1]["old_amount_usd"] == "2.20"
        assert us_input_events[1]["new_amount_usd"] == "2.75"

        # KR-02 / FR-11: raw documents referenced by price events survive retention cleanup
        old_sha = std_input_events[1]["old_evidence"]["raw_sha256"]
        new_sha = std_input_events[1]["new_evidence"]["raw_sha256"]
        cleanup(db, root, "2030-01-01T00:00:00+00:00")
        assert "$2.00" in read_raw(root, old_sha)
        assert "$2.50" in read_raw(root, new_sha)
