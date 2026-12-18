import pytest

from core.collect import collect
from core.models import normalize_amount, tokens
from core.sources import ROOT, Replay, read_raw, vendors


@pytest.fixture
def captured(tmp_path):
    log = []
    f = Replay(ROOT / "tests/fixtures/google", tmp_path, log.append)
    status, models = collect(vendors()["google"], f, tmp_path, "2026-12-18", log.append)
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
        raw = read_raw(tmp_path, e["raw_sha256"])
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
    assert tokens("384K") == {"value": 384000, "approximate": True}
