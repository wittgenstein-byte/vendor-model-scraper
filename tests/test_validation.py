from copy import deepcopy

import pytest

from core.collect import collect
from core.models import validate
from core.sources import ROOT, Replay, vendors


@pytest.fixture
def model(tmp_path):
    adapter = Replay(ROOT / "tests/fixtures/google", tmp_path, lambda _: None)
    _, models = collect(
        vendors()["google"], adapter, tmp_path, "2026-12-18", lambda _: None
    )
    return next(m for m in models if m["model_id"] == "gemini-4-carbon")


def test_bounds_and_warnings(model):
    m = deepcopy(model)
    m["model_id"] = "!bad"
    m["reasoning"]["default"] = "invalid"
    m["context_window"]["value"] = 1
    m["knowledge_cutoff"]["values"][0]["value"] = "2099-01"

    def price(component):
        return next(
            p
            for p in m["prices"]
            if p["component"] == component and p["service_tier"] == "standard"
        )

    price("output")["amount_usd"] = "1"
    price("cache_read")["amount_usd"] = "10"
    price("tool_call")["amount_usd"] = "100"
    price("cache_write")["currency"] = "EUR"
    for step, amount in [("<=200000", "2"), (">200000", "1")]:
        p = deepcopy(price("input"))
        p["condition"]["prompt_tokens"] = step
        p["amount_usd"] = amount
        m["prices"].append(p)
    validate(m, "2026-12-18", [])
    codes = {x.split()[0] for x in m["validation"]["messages"]}
    assert {
        "V-02",
        "V-03",
        "V-04",
        "V-05",
        "V-06",
        "V-07",
        "V-08",
        "V-09",
        "V-10",
        "V-12",
    } <= codes


def test_future_cache_price(model):
    rate = next(
        p
        for p in model["prices"]
        if p["service_tier"] == "standard" and p["component"] == "cache_write"
    )
    assert rate["effective_from"] == "2027-01-12"
    assert float(rate["amount_usd"]) == 5
    assert "1.25x" in rate["evidence"]["excerpt"]
    assert "4.00" in rate["basis_evidence"]["excerpt"]
    assert "gemini-4-argon" in model["aliases"]
