"""Round 08 B-01–B-05, with invented values and a .invalid-only transport."""

import json
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from source_bodies import source_text
from synthetic_vendor_rules import TIME
from synthetic_vendor_rules.byteplus import parse

import core.collect
from core.app import database, run
from core.history import latest
from core.models import identity, prompt_token_bounds
from core.sources import Document, Fetcher, vendors

capture_documents = True


HOST = "byteplus-round08.invalid"
MID = "test-seed-text-260101"
IMAGE = "test-image-260102"
VIDEO = "test-video-260103"

MODELS = r"""| Model ID | Display name | Category | Context | Maximum input | Maximum output |
| --- | --- | --- | --- | --- | --- |
| `test\-seed\-text\-260101` | Synthetic text | text | 256K | 1024K | 32K<br>(includes chain-of-thought) |
| | | | 256,000 | | |
| test-image-260102 | Synthetic image | image | | | |
| test-video-260103 | Synthetic video | video | | | |
| Synthetic price-only title | No stable ID | text | 1024K | | |

| Model ID | Display name | Category | Context | Maximum input | Maximum output |
| --- | --- | --- | --- | --- | --- |
| | | | 56K | 55K | 54K |
"""
STEP_ONE = "[0,128]K"
STEP_TWO = "(128,256]K"
PRICE_HEADER = """| Model ID | Tier | Region | Component | Price | Prompt tokens | Modality | Pixels | Resolution | Video in input |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
"""
PRICING = (
    PRICE_HEADER
    + f"""| {MID} | Standard | ap-southeast-1 | input | USD 0.61 | {STEP_ONE} | non-audio | | | |
| | Standard | ap-southeast-1 | input | USD 0.93 | {STEP_TWO} | non-audio | | | |
| | Standard | ap-southeast-1 | output | USD 2.80 | {STEP_ONE} | non-audio | | | |
| | Standard | ap-southeast-1 | output | USD 3.50 | {STEP_TWO} | non-audio | | | |
| | Standard | ap-southeast-1 | input | USD 1.30 | | audio | | | |
| | Standard | ap-southeast-1 | cache storage | USD 0.27 | | | | | |
| | Standard | ap-southeast-1 | cache read | USD 0.11 | | | | | |
| | Fast | ap-southeast-1 | input | USD 1.01 | | | | | |
| | Flex | ap-southeast-1 | input | USD 0.51 | | | | | |
| | Batch | ap-southeast-1 | input | USD 0.33 | | | | | |
| | Standard | ap-southeast-1 | input | CNY 3 | | | | | |
| | Standard | ap-southeast-1 | input | USD 44 | 128K-256K | | | | |
| {IMAGE} | Standard | ap-southeast-1 | image | USD 0.31 | | | 1000000 | | |
| | Standard | ap-southeast-1 | image | USD 0.42 | | | 2000000 | | |
| {VIDEO} | Standard | ap-southeast-1 | video | USD 1.10 | | | | 720p | Yes |
| | Standard | ap-southeast-1 | video | USD 1.20 | | | | 720p | No |
| | Standard | ap-southeast-1 | video | USD 1.30 | | | | 1080p | Yes |
| | Standard | ap-southeast-1 | video | USD 1.40 | | | | 1080p | No |
| | Standard | ap-southeast-1 | video | USD 9 | | | | 1080p | unknown |
| test-unknown-260104 | Standard | ap-southeast-1 | input | USD 1 | | | | | |

"""
    + PRICE_HEADER
    + "| | Standard | ap-southeast-1 | input | USD 45 | | | | | |\n"
)
EFFORT = f"""| Model ID | Scope | Levels | Default |
| --- | --- | --- | --- |
| {MID} | Managed Agents | minimal, low, medium, high | high |
| {MID} | ModelArk API | minimal, low, medium, high | |
"""
THINKING = f"""| Model ID | Scope | Thinking |
| --- | --- | --- |
| {MID} | ModelArk API | yes |
| {MID} | ModelArk API | yes | merged invalid cell |
"""
CONFIG = {
    "vendor": "synthetic_byteplus",
    "display_name": "Synthetic BytePlus experiment",
    "enabled": False,
    "official_domains": [HOST],
    "not_published": ["knowledge_cutoff"],
    "pricing_scope": {"tier": "standard", "region": "ap-southeast-1"},
    "sources": [
        {
            "id": key,
            "url": f"https://{HOST}/{key}.md",
            "method": "http_markdown",
            "provides": provides,
            "required": required,
        }
        for key, provides, required in [
            (
                "models",
                ["model_id", "context_window", "max_input_tokens", "max_output_tokens"],
                True,
            ),
            ("pricing", ["prices"], True),
            ("effort", ["reasoning"], False),
            ("thinking", ["reasoning"], False),
            ("index", [], False),
        ]
    ],
}


def raw(name, body):
    return Document(
        f"https://{HOST}/{name}.md", "http_markdown", body, TIME, "synthetic"
    )


def test_byteplus_catalog_keeps_snapshot_suffix_and_checks_table_boundaries():
    rows = parse("models", raw("models", MODELS))
    assert {r["model_id"] for r in rows if r.get("catalog")} == {MID, IMAGE, VIDEO}
    text, exact = [r for r in rows if r["model_id"] == MID]
    assert text["proof"]["model_id"]["excerpt"] == r"`test\-seed\-text\-260101`"
    assert text["values"]["context_window"] == {"value": 256000, "approximate": True}
    assert text["values"]["max_input_tokens"] == {"value": 1024000, "approximate": True}
    assert text["values"]["max_output_tokens"]["value"] == 32000
    assert "includes chain-of-thought" in text["values"]["max_output_tokens"]["raw"]
    assert exact["values"] == {"context_window": {"value": 256000}}


def test_byteplus_compact_rows_keep_empty_columns_and_reset_on_new_header():
    body = PRICE_HEADER + (
        f"|{MID}|Standard|ap-southeast-1|input|USD 1||||||\n"
        "||Standard|ap-southeast-1|output|USD 2||||||\n"
        "|Model ID|Tier|Region|Component|Price|Price|\n"
        "|---|---|---|---|---|---|\n"
        f"|{MID}|Standard|ap-southeast-1|input|USD 3|USD 4|\n"
    )
    rows = parse("pricing", raw("pricing", body))
    assert [(row["model_id"], row["prices"][0]["amount_usd"]) for row in rows] == [
        (MID, "1"),
        (MID, "2"),
    ]


def test_byteplus_api_defaults_and_damaged_thinking_cells():
    assert parse("thinking", raw("thinking", THINKING))[0]["thinking"][0] is True
    assert len(parse("thinking", raw("thinking", THINKING))) == 1
    (row,) = parse("effort", raw("effort", EFFORT))
    assert row["values"]["reasoning"]["levels"] == ["minimal", "low", "medium", "high"]
    assert row["values"]["reasoning"]["default"] is None
    (explicit,) = parse(
        "effort", raw("effort", EFFORT.replace("high | |", "high | medium |"))
    )
    assert explicit["values"]["reasoning"]["default"] == "medium"


def test_byteplus_prompt_cutpoints_are_exclusive():
    bounds = [prompt_token_bounds("[0,128000]"), prompt_token_bounds("(128000,256000]")]
    assert {
        count: [index for index, (lo, hi) in enumerate(bounds) if lo <= count <= hi]
        for count in (128000, 128001, 256000)
    } == {128000: [0], 128001: [1], 256000: [1]}


def test_byteplus_prices_preserve_identity_and_reject_ambiguous_rows():
    rows = parse("pricing", raw("pricing", PRICING))
    text = [r["prices"][0] for r in rows if r["model_id"] == MID]
    assert {p["service_tier"] for p in text} == {"standard", "fast", "flex", "batch"}
    standardized = [
        p
        for p in text
        if p["component"] == "input" and p["condition"].get("modality") == "non-audio"
    ]
    assert [
        (p["condition"]["prompt_tokens"], p["amount_usd"]) for p in standardized
    ] == [("[0,128000]", "0.61"), ("(128000,256000]", "0.93")]
    assert {
        p["component"]: p["unit"] for p in text if p["component"].startswith("cache")
    } == {"cache_read": "per_1m_tokens", "cache_storage": "per_1m_tokens_per_hour"}
    assert all(
        "prompt_tokens" not in p["condition"]
        for p in text
        if p["service_tier"] != "standard"
    )
    pictures = [r["prices"][0] for r in rows if r["model_id"] == IMAGE]
    assert {(p["unit"], p["condition"]["pixels"]) for p in pictures} == {
        ("per_image", 1000000),
        ("per_image", 2000000),
    }
    videos = [r["prices"][0] for r in rows if r["model_id"] == VIDEO]
    assert len({identity(p) for p in videos}) == 4
    assert {
        (p["condition"]["resolution"], p["condition"]["input_has_video"], p["unit"])
        for p in videos
    } == {
        (size, input_has_video, "per_1m_tokens")
        for size in ("720p", "1080p")
        for input_has_video in (True, False)
    }
    assert not {Decimal(p["amount_usd"]) for p in text} & {Decimal(44), Decimal(45)}
    assert parse("index", raw("index", f"https://{HOST}/unregistered.md")) == []


@pytest.fixture
def synthetic_run(tmp_path, monkeypatch):
    monkeypatch.setattr(
        core.collect,
        "importlib",
        SimpleNamespace(
            import_module=lambda name: (
                SimpleNamespace(parse=parse)
                if name == "adapters.synthetic_byteplus"
                else pytest.fail(f"Unexpected adapter {name}")
            )
        ),
    )
    wire = []
    docs = {
        "models": MODELS,
        "pricing": PRICING,
        "effort": EFFORT,
        "thinking": THINKING,
        "index": "",
    }

    def invoke(*, fault=None, price="0.61"):
        def respond(request):
            wire.append((request.url.host, request.url.path))
            assert request.url.host == HOST
            if request.url.path == "/robots.txt":
                if fault == "robots":
                    return httpx.Response(
                        200, text="User-agent: *\nDisallow: /models.md"
                    )
                return httpx.Response(
                    200,
                    text="<html>not a robots file</html>",
                    headers={"Content-Type": "text/html"},
                )
            source = request.url.path.removeprefix("/").removesuffix(".md")
            if source == "pricing":
                if fault == "dns":
                    raise httpx.ConnectError("offline fixture DNS")
                if fault == "timeout":
                    raise httpx.ReadTimeout("offline fixture timeout")
                if fault == "redirect":
                    return httpx.Response(
                        302, headers={"Location": "https://outside.invalid/escape"}
                    )
                if fault == "html":
                    return httpx.Response(
                        200,
                        text="<html>wrong type</html>",
                        headers={"Content-Type": "text/html"},
                    )
                if fault == "block":
                    return httpx.Response(403, text="<title>Access denied</title>")
                if fault == "table":
                    return httpx.Response(200, text="# Table missing")
            if source == "models" and fault == "few_models":
                return httpx.Response(200, text="\n".join(MODELS.splitlines()[:4]))
            if fault == "pair" and source == "pricing":
                body = "\n".join(
                    line for line in PRICING.splitlines() if "| output |" not in line
                )
            else:
                body = docs[source].replace("USD 0.61", f"USD {price}")
            return httpx.Response(200, text=body)

        def factory(config, root, record):
            client = httpx.Client(transport=httpx.MockTransport(respond))
            return Fetcher(config, root, record, client=client, sleep=lambda _: None)

        return run(tmp_path, configs={CONFIG["vendor"]: CONFIG}, factory=factory)[
            CONFIG["vendor"]
        ]

    return invoke, wire


def test_byteplus_mock_pipeline_and_failed_runs_keep_price_history(
    tmp_path, synthetic_run
):
    invoke, wire = synthetic_run
    first = invoke()
    assert first["status"] == "success", first
    second = invoke(price="0.71")
    assert invoke(price="0.71")["status"] == "success"
    for fault in ("robots", "dns", "timeout", "redirect", "html", "block"):
        assert invoke(fault=fault)["status"] == "source_unavailable", fault
    for fault in ("table", "few_models", "pair"):
        assert invoke(fault=fault)["status"] == "adapter_broken", fault
    with database(tmp_path) as db:
        last, models = latest(db, CONFIG["vendor"])
        assert last["status"] == "success"
        assert set(models) == {MID, IMAGE, VIDEO}
        model = models[MID]
        assert model["context_window"] == {"status": "ok", "value": 256000}
        assert model["knowledge_cutoff"] == {"status": "not_published"}
        for mid in (IMAGE, VIDEO):
            assert all(
                models[mid][f]["status"] == "not_applicable"
                for f in (
                    "context_window",
                    "max_input_tokens",
                    "max_output_tokens",
                    "knowledge_cutoff",
                    "reasoning",
                )
            )
        fetched = model["provenance"]["context_window"]
        assert fetched["excerpt"] in source_text(fetched["raw_sha256"])
        records = [
            json.loads(row[0])
            for row in db.execute("SELECT info FROM price_events ORDER BY rowid")
        ]
        assert {r["event"] for r in records} == {"added", "increase"}
        (increase,) = [r for r in records if r["event"] == "increase"]
        assert increase["run_id"] == second["run_id"]
        assert (increase["old_amount_usd"], increase["new_amount_usd"]) == (
            "0.61",
            "0.71",
        )
    assert "synthetic_byteplus" not in vendors(include_disabled=True)
    assert {host for host, _ in wire} == {HOST}
