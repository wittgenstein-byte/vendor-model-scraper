import pytest
from source_bodies import capture_body, source_text

from adapters.google import parse
from core.app import database, run
from core.collect import collect
from core.history import latest
from core.models import normalize_amount, tokens
from core.sources import ROOT, Document, Replay, Unavailable, vendors

capture_documents = True



@pytest.fixture
def captured(tmp_path):
    log = []
    f = Replay(ROOT / "tests/fixtures/google", tmp_path, log.append)
    status, models = collect(vendors()["google"], f, "2026-12-18", log.append)
    assert status == "success"
    return {m["model_id"]: m for m in models}


def test_carbon(captured, tmp_path):
    m = captured["gemini-4-carbon"]
    assert m["display_name"] == "Gemini 4 Carbon"
    assert m["context_window"]["value"] == 1048576
    assert m["max_input_tokens"]["status"] == "not_published"
    assert m["max_output_tokens_default"] == 65536
    assert m["max_output_tokens_by_mode"] == {
        "long_decode": 1048576,
        "synchronous_default": 65536,
        "foreground_non_streaming_per_hop": 32768,
    }
    assert m["reasoning"]["levels"] == ["low", "medium", "high"]
    assert m["reasoning"]["default"] == "medium"
    assert m["knowledge_cutoff"]["values"][0]["value"] == "2026-03"
    assert m["validation"]["result"] == "pass", m["validation"]
    basic = {
        p["component"]: p["amount_usd"]
        for p in m["prices"]
        if p["service_tier"] == "standard" and not p["effective_from"]
    }
    assert basic == {
        "input": "4.00",
        "output": "20.00",
        "cache_read": "0.20",
        "tool_call": "0.014",
    }
    assert {p["service_tier"] for p in m["prices"]} == {
        "standard",
        "batch",
        "flex",
        "priority",
        "contributor",
    }
    for e in list(m["provenance"].values()) + [p["evidence"] for p in m["prices"]]:
        raw = source_text(e["raw_sha256"])
        assert e["excerpt"] in raw


def test_pricing(captured):
    def inputs(mid):
        return [
            p
            for p in captured[mid]["prices"]
            if p["component"] == "input" and p["service_tier"] == "standard"
        ]

    a, b = inputs("gemini-3.8-flash")
    assert (
        a["amount_usd"],
        a["effective_to"],
        b["amount_usd"],
        b["effective_from"],
    ) == ("0.75", "2026-12-31", "1.50", "2027-01-01")
    a, b = inputs("gemini-3.1-pro-preview")
    assert [(p["condition"]["prompt_tokens"], p["amount_usd"]) for p in (a, b)] == [
        ("<=200000", "2.00"),
        (">200000", "4.00"),
    ]
    assert (
        captured["gemini-nano-banana-3"]["context_window"]["status"] == "not_applicable"
    )
    assert any(
        p["unit"] == "per_image" for p in captured["gemini-nano-banana-3"]["prices"]
    )
    assert any(p["component"] == "video" for p in captured["genie-4"]["prices"])


def test_units():
    assert normalize_amount("0.01", "per_1k_tokens") == ("10.00", "per_1m_tokens")
    assert float(normalize_amount(10, "per_1k_calls")[0]) == 0.01
    assert tokens("384K", 1024)["value"] == 393216


def test_detail_scope_and_explicit_customtools_limits():
    parent = "gemini-3.1-pro-preview"
    variant = parent + "-customtools"
    nearby = parent + "-customtools-next"
    body = f"""
<table>
<tr><td>Versions</td><td>Preview: [`{variant}`](/docs/models/{parent})</td></tr>
<tr><td>Model ID</td><td>`{parent}`</td></tr>
<tr><td>Token limits</td><td>
**Context window** 1,000,000
**Input token limit** 1,000,000
**Output token limit** 60,000
</td></tr>
<tr><td>Knowledge cutoff</td><td>April 2025</td></tr>
</table>
### {variant} {{#customtools}}
<table>
<tr><td>Token limits</td><td>
**Context window** 120,000
**Input token limit** 100,000
**Output token limit** 20,000
</td></tr>
<tr><td>Model IDs</td><td>`{variant}` `{nearby}`</td></tr>
<tr><td>Versions</td><td>`{variant}-latest`</td></tr>
</table>
"""
    doc = Document(
        "https://aistudio.google.com/docs/models/spec.md",
        "http_markdown",
        body,
        "2026-12-18T10:00:00Z",
        "a",
        (parent, nearby),
    )
    rows = parse("detail", doc)
    assert {r["model_id"] for r in rows} == {parent, variant, nearby}
    limits = next(
        r for r in rows if r["model_id"] == variant and "context_window" in r["values"]
    )
    assert limits["values"]["context_window"]["value"] == 120000
    assert limits["values"]["max_input_tokens"]["value"] == 100000
    assert limits["values"]["max_output_tokens"]["value"] == 20000
    assert limits["values"]["aliases"] == [variant + "-latest"]
    assert "knowledge_cutoff" not in limits["values"]
    assert all(
        variant in limits["proof"][key]["locator"]
        for key in ("context_window", "max_input_tokens", "max_output_tokens")
    )
    thinking = Document(
        doc.url,
        doc.method,
        f"| `{parent}` | Enabled (Medium) | Low, Medium, High |\n"
        f"| `{variant}` | Enabled (Low) | Low, High |\n",
        doc.at,
        doc.sha,
    )
    reasoning = {row["model_id"]: row for row in parse("thinking", thinking)}
    assert reasoning[variant]["values"]["reasoning"]["default"] == "low"
    assert reasoning[variant]["values"]["reasoning"]["levels"] == ["low", "high"]
    assert variant in reasoning[variant]["proof"]["reasoning"]["excerpt"]
    card = Document(
        doc.url,
        "http_html",
        "<title>Gemini 3.1 Pro - Model Card</title>"
        f"<p>Knowledge cutoff for {parent} is March 2025.</p>"
        f"<p>Knowledge cutoff for {variant} is May 2025.</p>"
        "<p>Knowledge cutoff: 2025-03.</p>",
        doc.at,
        doc.sha,
        (parent, variant),
    )
    rows = {r["model_id"]: r for r in parse("card", card)}
    assert [a["value"] for a, _ in rows[variant]["cutoff_candidates"]] == ["2025-05"]


def test_fr15_model_and_price_boundaries(tmp_path):
    config = vendors()["google"]
    expected = ["input", "output"]

    def collect_n(count, model_codes=True, components=expected):
        mids = [f"gemini-sample-{i:03}" for i in range(count)]
        catalog = (
            "<table><tr><th>Model IDs</th><th>Model name</th></tr>"
            + "".join(
                f"<tr><td>{'\x60' + mid + '\x60' if model_codes else 'Unavailable'}</td>"
                "<td>[Fixture model](/docs/models/generated)</td></tr>"
                for mid in mids
            )
            + "</table>"
        )
        pricing = (
            "## Fixture {#fixture}\n"
            + "\n".join(f"[`{mid}`](/docs/models/generated)" for mid in mids)
            + "\n<table><tr><th>Paid USD</th><th>Price component</th><th>Free Tier</th></tr>"
        )
        pricing += (
            "".join(
                f"<tr><td>${2 if k == 'output' else 1}.00</td><td>{k} price</td><td>N/A</td></tr>"
                for k in components
            )
            + "</table>"
        )

        class Fixture:
            def get(self, source, url, ids=()):
                data = {"models": catalog, "pricing": pricing}
                if source["id"] not in data:
                    raise Unavailable("synthetic source omitted")
                at = "2026-12-18T10:00:00Z"
                sha, raw, _ = capture_body(data[source["id"]].encode())
                return Document(url, source["method"], raw, at, sha, ids)

        return run(tmp_path, factory=lambda *_: Fixture(), configs={"google": config})[
            "google"
        ]

    first = collect_n(100)
    assert first["status"] == "success" and first["models"] == 100
    assert collect_n(49)["status"] == "adapter_broken"
    with database(tmp_path) as db:
        last, models = latest(db, "google")
        assert last["run_id"] == first["run_id"]
        assert len(models) == 100
        assert not db.execute(
            "SELECT 1 FROM price_events WHERE event='removed'"
        ).fetchone()
    boundary = collect_n(50)
    assert boundary["status"] == "success" and boundary["models"] == 50
    bad_runs = [
        collect_n(50, model_codes=False),
        collect_n(50, components=["input"]),
        collect_n(50, components=[]),
    ]
    with database(tmp_path) as db:
        assert latest(db, "google")[0]["run_id"] == boundary["run_id"]
        for result in bad_runs:
            assert result["status"] == "adapter_broken"
            assert not db.execute(
                "SELECT 1 FROM price_events WHERE run_id=?", (result["run_id"],)
            ).fetchone()
            assert not db.execute(
                "SELECT 1 FROM model_changes WHERE run_id=?", (result["run_id"],)
            ).fetchone()
    assert tokens("384K") == {"value": 384000, "approximate": True}
