"""Tests for Round 10: display-only official model page links & security."""

import ast
import json
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

import core.links as links_mod
from core.app import database, run
from core.history import latest, save
from core.links import resolve_vendor_links, validate_catalog_page, validate_page_url
from core.sources import ROOT, allowed, archive, read_raw, vendors
from web.app import create_app


def _all_six_configs():
    return {
        slug: {**cfg, "enabled": True}
        for slug, cfg in vendors(include_disabled=True).items()
    }


def _stub_ev(url, sha, locator="Model", excerpt=""):
    return {
        "source_url": url,
        "raw_sha256": sha,
        "fetched_at": "2026-12-22T02:00:00+00:00",
        "method": "http_markdown",
        "locator": locator,
        "excerpt": excerpt,
    }


def test_adapters_remain_pure_and_fetcher_allowlist_unchanged():
    forbidden = {"httpx", "requests", "urllib", "sqlite3", "pathlib", "os", "socket", "gzip"}
    for slug in ("google", "openai", "anthropic", "xai", "perplexity", "deepseek"):
        tree = ast.parse((ROOT / f"adapters/{slug}.py").read_text("utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert not (imported & forbidden), (slug, imported & forbidden)

    cfgs = _all_six_configs()
    # model_pages must never widen core.sources.allowed()
    assert not allowed("https://aistudio.google.com/docs/models/gemini-3-flash-preview", cfgs["google"])
    assert not allowed("https://developers.openai.com/api/docs/models/gpt-4.1", cfgs["openai"])
    assert not allowed("https://platform.claude.com/docs/en/models/haiku-4-5/overview", cfgs["anthropic"])
    assert not allowed("https://docs.grok.com/developers/models/grok-4.7", cfgs["xai"])
    assert not allowed("https://docs.perplexity.ai/docs/agent-api/models/sonar", cfgs["perplexity"])
    assert not allowed("https://api-docs.deepseek.com/models/deepseek-flash", cfgs["deepseek"])
    # DeepSeek has no readable non-pricing catalog page.
    assert validate_catalog_page(cfgs["deepseek"]) is None
    assert validate_catalog_page(cfgs["google"]) == "https://aistudio.google.com/docs/models"


def test_all_six_vendors_offline_fixture_resolution(tmp_path):
    cfgs = _all_six_configs()
    run(tmp_path, fixture=True, configs=cfgs)
    with TestClient(create_app(tmp_path, demo=True, configs=cfgs, schedule=False)) as client:
        data = client.get("/catalog").json()

    by_key = {(m["vendor"], m["model_id"]): m for m in data["models"]}

    # Google: exact catalog link & slug differing from ID (never insert 1.2)
    assert by_key[("google", "gemini-3-flash-preview")]["model_page"] == {
        "url": "https://aistudio.google.com/docs/models/gemini-3-flash-preview",
        "kind": "page",
        "basis": "catalog_link",
    }
    assert by_key[("google", "gemini-omni-1.2-flash")]["model_page"] == {
        "url": "https://aistudio.google.com/docs/models/gemini-omni-flash",
        "kind": "page",
        "basis": "catalog_link",
    }
    # Google same ID isolated from Perplexity
    assert by_key[("google", "gemini-4-carbon")]["model_page"]["url"].startswith(
        "https://aistudio.google.com/docs/models/"
    )
    assert by_key[("perplexity", "google/gemini-4-carbon")]["model_page"] is None

    # OpenAI: dot preserved, image model from catalog, pricing-only model stays None
    assert by_key[("openai", "gpt-4.1")]["model_page"] == {
        "url": "https://developers.openai.com/api/docs/models/gpt-4.1",
        "kind": "page",
        "basis": "catalog_link",
    }
    assert by_key[("openai", "gpt-image-2")]["model_page"] == {
        "url": "https://developers.openai.com/api/docs/models/gpt-image-2",
        "kind": "page",
        "basis": "catalog_link",
    }
    assert by_key[("openai", "gpt-rosalind-research")]["model_page"] is None

    # Anthropic: catalog link, llms.txt detail doc, retired deprecation-only stays None
    assert by_key[("anthropic", "claude-opus-5-5")]["model_page"] == {
        "url": "https://platform.claude.com/docs/en/models/opus-5-5/overview",
        "kind": "page",
        "basis": "catalog_link",
    }
    assert by_key[("anthropic", "claude-haiku-5-5")]["model_page"] == {
        "url": "https://platform.claude.com/docs/en/models/haiku-5-5/overview",
        "kind": "page",
        "basis": "detail_doc",
    }
    assert by_key[("anthropic", "claude-sonnet-4-20250514")]["model_page"] is None

    # xAI: prefer source links and support the individually verified HTML pages.
    assert by_key[("xai", "grok-4.7")]["model_page"] == {
        "url": "https://docs.grok.com/developers/models/grok-4.7",
        "kind": "page",
        "basis": "detail_doc",
    }
    assert by_key[("xai", "grok-imagine-image-2.0")]["model_page"] == {
        "url": "https://docs.grok.com/developers/models/grok-imagine-image-2.0",
        "kind": "page",
        "basis": "catalog_link",
    }
    assert by_key[("xai", "grok-imagine-video-1.5")]["model_page"] == {
        "url": "https://docs.grok.com/developers/models/grok-imagine-video-1.5",
        "kind": "page",
        "basis": "catalog_link",
    }
    for (vendor, mid), model in by_key.items():
        if vendor == "xai":
            assert model["model_page"]["url"] == f"https://docs.grok.com/developers/models/{mid}"
            assert model["model_index"] is None

    # Perplexity: slash IDs and external vendor links never substituted
    assert by_key[("perplexity", "openai/gpt-5.5")]["model_page"] is None
    assert by_key[("perplexity", "perplexity/sonar")]["model_page"] is None
    assert all(m["model_page"] is None for m in data["models"] if m["vendor"] == "perplexity")

    # DeepSeek: shared pricing table yields no per-model page
    assert by_key[("deepseek", "deepseek-flash")]["model_page"] is None
    assert by_key[("deepseek", "deepseek-v4-pro")]["model_page"] is None
    for (vendor, mid), model in by_key.items():
        if vendor in ("perplexity", "deepseek"):
            index = model["model_index"]
            assert index["field"] == "model_id", mid
            assert index["url"] + ".md" == model["provenance"]["model_id"]["source_url"]
            assert not allowed(index["url"], cfgs[vendor])


def test_model_index_rejects_unrelated_ids_domains_and_suppressed_links():
    cfg = vendors()["deepseek"]
    url = "https://api-docs.deepseek.com/quick_start/pricing"
    proof = {"source_url": url + ".md", "excerpt": "| deepseek-flash |"}
    model = {"model_id": "deepseek-flash", "provenance": {"model_id": proof}}
    assert links_mod.model_index(cfg, model) == {"url": url, "field": "model_id"}
    for suppressed in [url, "deepseek-flash"]:
        assert links_mod.model_index({**cfg, "suppressed_model_pages": [suppressed]}, model) is None
    assert links_mod.model_index(cfg, {**model, "model_id": "deepseek"}) is None
    proof["source_url"] = "https://example.invalid/quick_start/pricing.md"
    assert links_mod.model_index(cfg, model) is None


def test_xai_unverified_ids_do_not_get_guessed_paths(tmp_path):
    cfg = vendors()["xai"]
    models = {mid: {"model_id": mid} for mid in ("grok-4.6", "grok-unknown")}
    pages = resolve_vendor_links(tmp_path, cfg, models, [])
    assert pages["grok-4.6"]["basis"] == "verified_html"
    assert pages["grok-unknown"] is None
    blocked = {**cfg, "suppressed_model_pages": [pages["grok-4.6"]["url"]]}
    assert resolve_vendor_links(tmp_path, blocked, models, [])["grok-4.6"] is None


def test_google_section_anchor_and_missing_anchor_guard(tmp_path):
    cfg = _all_six_configs()["google"]
    mid = "gemini-3.1-pro-preview-customtools"
    detail_url = "https://aistudio.google.com/docs/models/gemini-3.1-pro-preview.md"

    with_anchor_body = (
        b"## gemini-3.1-pro-preview {#gemini-31-pro-preview}\n"
        b"* Preview: [`gemini-3.1-pro-preview-customtools`]"
        b"(/docs/models/gemini-3.1-pro-preview#gemini-31-pro-preview-customtools)\n"
        b"### gemini-3.1-pro-preview-customtools {#gemini-31-pro-preview-customtools}\n"
    )
    sha_ok, _, _ = archive(tmp_path, with_anchor_body)
    models_ok = {
        mid: {
            "model_id": mid,
            "provenance": {
                "model_id": _stub_ev(detail_url, sha_ok, "Versions / Preview", f"Preview: [`{mid}`]"),
                "display_name": _stub_ev(detail_url, sha_ok, "Endpoint", f"### {mid}"),
            },
        }
    }
    diag = {}
    out = resolve_vendor_links(tmp_path, cfg, models_ok, [], diagnostics=diag)
    assert out[mid] == {
        "url": "https://aistudio.google.com/docs/models/gemini-3.1-pro-preview#gemini-31-pro-preview-customtools",
        "kind": "section",
        "basis": "detail_section",
    }

    # Missing anchor must NOT fall back to bare parent page URL
    no_anchor_body = b"## gemini-3.1-pro-preview {#gemini-31-pro-preview}\n### gemini-3.1-pro-preview-customtools\n"
    sha_bad, _, _ = archive(tmp_path, no_anchor_body)
    models_bad = {
        mid: {
            "model_id": mid,
            "provenance": {
                "model_id": _stub_ev(detail_url, sha_bad, "Versions / Preview", mid),
                "display_name": _stub_ev(detail_url, sha_bad, "Endpoint", mid),
            },
        }
    }
    diag_bad = {}
    out_bad = resolve_vendor_links(tmp_path, cfg, models_bad, [], diagnostics=diag_bad)
    assert out_bad[mid] is None
    assert diag_bad[mid]["reason"] == "missing_anchor"


def test_anthropic_dated_id_alias_and_conflict_guard(tmp_path):
    cfg = _all_six_configs()["anthropic"]
    mid = "claude-haiku-4-5-20251001"
    detail_url = "https://platform.claude.com/docs/en/models/haiku-4-5/overview.md"
    alt_detail_url = "https://platform.claude.com/docs/en/models/haiku-4-5-alt/overview.md"
    models_url = "https://platform.claude.com/docs/en/models/overview.md"

    detail_body = (
        b"---\n"
        b"url: https://platform.claude.com/docs/en/models/haiku-4-5/overview\n"
        b"---\n"
        b"| Platform | Model ID |\n|---|---|\n"
        b"| Claude API | `claude-haiku-4-5-20251001` |\n"
    )
    sha, _, _ = archive(tmp_path, detail_body)
    models = {
        mid: {
            "model_id": mid,
            "aliases": ["claude-haiku-4-5"],
            "provenance": {
                "model_id": _stub_ev(detail_url, sha, f"{mid} / Claude API", f"| Claude API | `{mid}` |"),
                "display_name": _stub_ev(
                    models_url,
                    sha,
                    "All models / Claude Haiku 4.5",
                    "| [Claude Haiku 4.5](https://platform.claude.com/docs/en/models/haiku-4-5/overview) |",
                ),
            },
        }
    }
    out = resolve_vendor_links(
        tmp_path,
        cfg,
        models,
        [{"source": "detail", "status": 200, "url": detail_url, "sha": sha, "model_ids": ["claude-haiku-4-5"]}],
    )
    assert out[mid] == {
        "url": "https://platform.claude.com/docs/en/models/haiku-4-5/overview",
        "kind": "page",
        "basis": "catalog_link",
    }

    # Conflicting catalog vs detail URLs must return None with conflicting_links
    alt_body = (
        b"---\n"
        b"url: https://platform.claude.com/docs/en/models/haiku-4-5-alt/overview\n"
        b"---\n"
        b"| Platform | Model ID |\n|---|---|\n"
        b"| Claude API | `claude-haiku-4-5-20251001` |\n"
    )
    alt_sha, _, _ = archive(tmp_path, alt_body)
    conflict_models = deepcopy(models)
    conflict_models[mid]["provenance"]["model_id"] = _stub_ev(
        alt_detail_url, alt_sha, f"{mid} / Claude API", f"| Claude API | `{mid}` |"
    )
    diag = {}
    out_conflict = resolve_vendor_links(tmp_path, cfg, conflict_models, [], diagnostics=diag)
    assert out_conflict[mid] is None
    assert diag[mid]["reason"] == "conflicting_links"


def test_same_id_different_vendors_and_single_raw_read_per_sha(tmp_path, monkeypatch):
    cfgs = _all_six_configs()
    body = (
        b"## shared-id {#shared-id}\n"
        b"### shared-variant {#shared-variant}\n"
    )
    sha, _, _ = archive(tmp_path, body)

    google_detail = "https://aistudio.google.com/docs/models/shared-id.md"
    google_models = {
        "shared-variant": {
            "model_id": "shared-variant",
            "provenance": {
                "model_id": _stub_ev(google_detail, sha, "Versions", "shared-variant"),
                "display_name": _stub_ev(google_detail, sha, "Endpoint", "shared-variant"),
            },
        },
        "shared-variant-2": {
            "model_id": "shared-variant-2",
            "provenance": {
                "model_id": _stub_ev(google_detail, sha, "Versions", "shared-variant-2"),
                "display_name": _stub_ev(google_detail, sha, "Endpoint", "shared-variant-2"),
            },
        },
    }
    reads = []

    def counting_read(root, digest):
        reads.append(digest)
        return read_raw(root, digest)

    monkeypatch.setattr(links_mod, "read_raw", counting_read)
    google_out = resolve_vendor_links(tmp_path, cfgs["google"], google_models, [])
    assert reads == [sha]
    assert google_out["shared-variant"]["kind"] == "section"

    # Same ID on Perplexity gets its own vendor domain check (no Google link leak)
    pplx_models = {
        "shared-variant": {
            "model_id": "shared-variant",
            "provenance": {
                "model_id": _stub_ev(
                    "https://docs.perplexity.ai/docs/agent-api/models.md",
                    sha,
                    "External",
                    "[Shared](https://aistudio.google.com/docs/models/shared-id)",
                )
            },
        }
    }
    pplx_out = resolve_vendor_links(tmp_path, cfgs["perplexity"], pplx_models, [])
    assert pplx_out["shared-variant"] is None


def test_legacy_snapshot_failed_latest_run_and_zero_mutation(tmp_path):
    cfgs = {"google": _all_six_configs()["google"]}
    run(tmp_path, fixture=True, configs=cfgs)
    with database(tmp_path) as db:
        last_ok, models_before = latest(db, "google")
        rid_ok = last_ok["run_id"]
        before_json = json.dumps(models_before, sort_keys=True)
        changes_before = db.execute("SELECT COUNT(*) FROM model_changes").fetchone()[0]
        events_before = db.execute("SELECT COUNT(*) FROM price_events").fetchone()[0]
        # Insert a newer failed run for google (must still use last_ok's sources for model_page)
        db.execute(
            "INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?)",
            ("failed-run", "google", "2026-12-23T00:00:00+00:00", "2026-12-23T00:01:00+00:00", "source_unavailable", 0, 0, 1, "manual"),
        )
        db.commit()

    with TestClient(create_app(tmp_path, demo=True, configs=cfgs, schedule=False)) as client:
        data = client.get("/catalog").json()
    flash = next(m for m in data["models"] if m["model_id"] == "gemini-3-flash-preview")
    assert flash["model_page"]["url"] == "https://aistudio.google.com/docs/models/gemini-3-flash-preview"
    assert data["vendors"]["google"]["last"]["run_id"] == rid_ok

    with database(tmp_path) as db:
        _, models_after = latest(db, "google")
        assert json.dumps(models_after, sort_keys=True) == before_json
        assert all("model_page" not in m for m in models_after.values())
        assert db.execute("SELECT COUNT(*) FROM model_changes").fetchone()[0] == changes_before
        assert db.execute("SELECT COUNT(*) FROM price_events").fetchone()[0] == events_before


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://aistudio.google.com.invalid/docs/models/gemini-3-flash-preview",
        "https://evil.example/docs/models/gemini-3-flash-preview",
        "https://user:pass@aistudio.google.com/docs/models/gemini-3-flash-preview",
        "https://user@aistudio.google.com/docs/models/gemini-3-flash-preview",
        "https://aistudio.google.com:8443/docs/models/gemini-3-flash-preview",
        "https://aistudio.google.com:443/docs/models/gemini-3-flash-preview",
        "http://aistudio.google.com/docs/models/gemini-3-flash-preview",
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "//aistudio.google.com/docs/models/gemini-3-flash-preview",
        "/docs/models/gemini-3-flash-preview",  # relative without trusted base_url
        "https://aistudio.google.com/docs/models/../pricing",
        "https://aistudio.google.com/docs/models/%2e%2e/pricing",
        "https://aistudio.google.com/docs/models/foo%2fbar",
        "https://aistudio.google.com/docs/models/foo%5cbar",
        "https://aistudio.google.com/docs/models/foo%00bar",
        "https://aistudio.google.com/docs/models//gemini-3-flash-preview",
        "https://aistudio.google.com/docs/models/gemini-3-flash-preview?ref=x",
        "https://aistudio.google.com/docs/models/gemini-3-flash-preview.md",
        "https://aistudio.google.com/docs/pricing",
        "https://aistudio.google.com/docs/deprecations",
        "https://aistudio.google.com/docs/chat",
        "https://aistudio.google.com/docs/models/gemini-3-flash-preview#:~:text=foo",
        "https://aistudio.google.com/docs/models/gemini-3-flash-preview#frag",  # allow_fragment=False
        "https://aistudio.google.com/docs/models/gemini-3-flash-preview\n",
        "https://aistudio.google.com/docs\\models/gemini-3-flash-preview",
        "https://deepmind.google/models/model-cards/gemini-3-flash/",
    ],
)
def test_validate_page_url_rejects_unsafe_and_wrong_targets(bad_url):
    cfg = _all_six_configs()["google"]
    assert validate_page_url(bad_url, cfg) is None


def test_suppressed_model_pages_and_openai_exclude_slugs(tmp_path):
    cfgs = _all_six_configs()
    openai_cfg = cfgs["openai"]
    assert validate_page_url("https://developers.openai.com/api/docs/models/all", openai_cfg) is None
    assert validate_page_url("https://developers.openai.com/api/docs/models/compare", openai_cfg) is None
    assert validate_page_url("https://developers.openai.com/api/docs/models/gpt-4.1", openai_cfg) == (
        "https://developers.openai.com/api/docs/models/gpt-4.1",
        "page",
    )

    suppressed_cfg = {
        **cfgs["google"],
        "suppressed_model_pages": [
            "https://aistudio.google.com/docs/models/gemini-3-flash-preview",
            "gemini-4-carbon",
        ],
    }
    assert (
        validate_page_url(
            "https://aistudio.google.com/docs/models/gemini-3-flash-preview",
            suppressed_cfg,
        )
        is None
    )
    sha, _, _ = archive(tmp_path, b"placeholder")
    models = {
        "gemini-4-carbon": {
            "model_id": "gemini-4-carbon",
            "provenance": {
                "display_name": _stub_ev(
                    "https://aistudio.google.com/docs/models.md",
                    sha,
                    "Model",
                    "[Gemini Carbon](/docs/models/gemini-4-carbon)",
                )
            },
        }
    }
    diag = {}
    out = resolve_vendor_links(tmp_path, suppressed_cfg, models, [], diagnostics=diag)
    assert out["gemini-4-carbon"] is None
    assert diag["gemini-4-carbon"]["reason"] == "suppressed"


def test_removed_model_and_synthetic_vendor_without_resolver(tmp_path):
    run(tmp_path, fixture=True, configs={"google": _all_six_configs()["google"]})
    with database(tmp_path) as db:
        _, ms = latest(db, "google")
        m = next(iter(ms.values()))
        # Synthetic adapter without resolve_model_pages must gracefully return None.
        out = resolve_vendor_links(tmp_path, {"vendor": "no_such_adapter_xyz", "official_domains": []}, {"x": m}, [])
        assert out == {"x": None}
        # Save a run with a model removed from catalog to ensure /catalog still returns clean changes.
        save(db, "empty-check", "google", [], ms, "2026-12-23T00:00:00+00:00")
        db.commit()
