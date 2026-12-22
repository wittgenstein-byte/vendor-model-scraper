from hashlib import sha256

import pytest
from source_bodies import source_text

from adapters.google import parse
from core.collect import collect
from core.sources import ROOT, Document, Replay, vendors

capture_documents = True



def card(text):
    d = Document(
        "https://deepmind.google/models/model-cards/gemini-3-1-pro/",
        "http_html",
        "<title>Gemini 3.1 Pro - Model Card</title><p>" + text + "</p>",
        "2026-12-18T00:00:00Z",
        "a",
        ("gemini-3.1-pro-preview",),
    )
    return parse("card", d)[0]


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("2024", "2024"),
        ("March 2025", "2025-03"),
        ("February 29, 2024", "2024-02-29"),
        ("2025-02-01", "2025-02-01"),
    ],
)
def test_date(raw, expected):
    row = card("The knowledge cutoff for Gemini 3.1 Pro is " + raw + ".")
    assert row["values"]["knowledge_cutoff"]["values"][0]["value"] == expected


@pytest.mark.parametrize(
    "text",
    [
        "Knowledge cutoff for Gemini 3 Pro is March 2025.",
        "Knowledge cutoff unavailable. Published March 2025.",
        "Knowledge cutoff: February 30, 2024",
        "Knowledge cutoff: 2027-02",
        "Training Dataset",
    ],
)
def test_no_guess(text):
    row = card(text)
    assert "knowledge_cutoff" not in row["values"]
    assert not row.get("unpublished")


def test_baseline(tmp_path):
    log = []
    replay = Replay(ROOT / "tests/fixtures/google/round02", tmp_path, log.append)
    status, items = collect(
        vendors()["google"], replay, "2026-12-18", log.append
    )
    assert status == "success" and len(items) == 19
    models = {m["model_id"]: m for m in items}
    for m in items:
        mid = m["model_id"]
        k = m["knowledge_cutoff"]
        if m["category"] != "text":
            assert k["status"] == "not_applicable"
        elif mid == "gemini-3-flash-preview":
            assert k["status"] == "source_unavailable"
        elif mid.startswith("gemini-3.1-"):
            assert k["status"] == "not_published", mid
        else:
            assert k["values"][0]["value"] == (
                "2025-01" if mid.startswith("gemini-2.") else "2026-03"
            )
            e = m["provenance"]["knowledge_cutoff"]
            assert e["excerpt"] in source_text(e["raw_sha256"])
    assert models["gemini-3.1-pro-preview-customtools"]["cutoff_checks"]


@pytest.mark.parametrize("second,status", [("2025-03", "ok"), ("2025-04", "conflict")])
def test_new_publication(tmp_path, second, status):
    log = []
    replay = Replay(ROOT / "tests/fixtures/google/round02", tmp_path, log.append)
    url = "https://deepmind.google/models/model-cards/gemini-3-1-pro/"
    body = (
        "<title>Gemini 3.1 Pro - Model Card</title>"
        "<p>Knowledge cutoff for Gemini 3 Pro is 2024.</p>"
        "<p>Knowledge cutoff for Gemini 3.1 Pro is March 2025.</p>"
        f"<p>Knowledge cutoff: {second}</p>"
    ).encode()
    path = tmp_path / "published.html"
    path.write_bytes(body)
    replay.files[url].update(file=str(path), sha256=sha256(body).hexdigest())
    _, items = collect(vendors()["google"], replay, "2026-12-18", log.append)
    m = next(m for m in items if m["model_id"] == "gemini-3.1-pro-preview")
    k = m["knowledge_cutoff"]
    assert k["status"] == status
    if status == "ok":
        assert [v["value"] for v in k["values"]] == ["2025-03"]
    else:
        assert len(k["choices"]) == 2
        for choice in k["choices"]:
            assert choice["evidence"]["excerpt"] in body.decode()
