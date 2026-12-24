"""Exercise recovery with HTTP, SQLite, and the actual Dashboard and CSV exports."""

import csv
import gzip
import io
import json
import os
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from source_bodies import source_text

import core.app
import core.sources
from core.app import database, run
from core.history import cleanup
from core.sources import ROOT, Fetcher, vendors
from web.app import create_app

capture_documents = True

MID = "gemini-3-flash-preview"
DETAIL = f"https://aistudio.google.com/docs/models/{MID}.md"
CARD = "https://deepmind.google/models/model-cards/gemini-3-flash/"
TARGET = "https://storage.googleapis.com/private-round04/file?key=hidden-round04#part"
CARD_BODY = (
    "<title>Gemini 3 Flash Preview - Model Card</title>"
    "<p>Knowledge cutoff for Gemini 3 Flash Preview is March 2025.</p>"
)


@pytest.fixture
def offline_google(tmp_path, monkeypatch):
    fixture = ROOT / "tests/fixtures/google/round02"
    captured = {}
    for record in json.loads((fixture / "manifest.json").read_text("utf-8-sig")):
        body = (fixture / record["file"]).read_bytes()
        captured[record["url"]] = (
            gzip.decompress(body) if record["file"].endswith(".gz") else body
        )
    cfg = vendors()["google"]
    for source in cfg["sources"]:
        if source["id"] == "release_notes":
            captured[source["url"]] = b"# Synthetic release notes for the recovery test"

    app = create_app(tmp_path, schedule=False)
    test_client = TestClient(app)
    tick = 0

    def step(card=None, detail=None):
        nonlocal tick
        tick += 1
        at = f"2026-12-18T10:{tick:02}:00+00:00"
        monkeypatch.setattr(core.app, "now", lambda: at)
        monkeypatch.setattr(core.sources, "now", lambda: at)
        requests = []

        def respond(request):
            assert request.url.host in ("aistudio.google.com", "deepmind.google")
            url = str(request.url)
            requests.append(url)
            if request.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nAllow: /")
            if url == CARD:
                if card is None:
                    return httpx.Response(301, headers={"Location": TARGET})
                return httpx.Response(
                    200, text=card, headers={"content-type": "text/html"}
                )
            if url == DETAIL and detail:
                return httpx.Response(200, text=detail)
            if url in captured:
                html = url.startswith("https://deepmind.google") or url.endswith(
                    "/deprecations"
                )
                return httpx.Response(
                    200,
                    content=captured[url],
                    headers={"content-type": "text/html" if html else "text/markdown"},
                )
            return httpx.Response(404)

        def factory(config, root, record):
            client = httpx.Client(transport=httpx.MockTransport(respond))
            return Fetcher(config, root, record, client, lambda _: None)

        result = run(tmp_path, selected="google", factory=factory)["google"]
        assert result["status"] == "success"
        assert requests.count(CARD) == 1
        assert requests.index("https://deepmind.google/robots.txt") < requests.index(
            CARD
        )
        payload = test_client.get("/vms/catalog").json()
        model = next(m for m in payload["models"] if m["model_id"] == MID)
        return result["run_id"], model, payload

    return step, app, test_client


def test_cutoff_source_status_and_provenance(offline_google, monkeypatch):
    step, _, _ = offline_google
    detail = (
        "<table><tr><th>Model ID</th><td>`gemini-3-flash-preview`</td></tr>"
        "<tr><th>Knowledge cutoff</th><td>{value}</td></tr>"
        f"<tr><th>Model card</th><td>{CARD}</td></tr></table>"
    )
    rid, model, payload = step(detail=detail.format(value="March 2025"))
    assert model["knowledge_cutoff"]["status"] == "ok"
    assert model["provenance"]["knowledge_cutoff"]["source_url"] == DETAIL
    assert any(
        s["source"] == "card" and s.get("status") == 301 and s["run_id"] == rid
        for s in payload["sources"]
    )

    _, model, _ = step(detail=detail.format(value="February 30, 2025"))
    assert model["knowledge_cutoff"] == {"status": "parse_failed"}
    assert any(
        message.startswith("V-08 ") for message in model["validation"]["messages"]
    )

    _, model, _ = step(CARD_BODY, detail.format(value="April 2025"))
    choices = model["knowledge_cutoff"]["choices"]
    assert model["knowledge_cutoff"]["status"] == "conflict"
    assert {c["evidence"]["source_url"] for c in choices} == {DETAIL, CARD}

    from adapters import google

    parse = google.parse

    def multiple_kinds(source, doc):
        rows = parse(source, doc)
        if doc.url == CARD:
            for row in rows:
                for item, _ in row["cutoff_candidates"]:
                    item["kind"] = "reliable"
        return rows

    monkeypatch.setattr(google, "parse", multiple_kinds)
    _, model, _ = step(CARD_BODY, detail.format(value="April 2025"))
    assert model["knowledge_cutoff"]["status"] == "ok"
    proofs = model["provenance"]["cutoff_by_kind"]
    assert {kind: proof["source_url"] for kind, proof in proofs.items()} == {
        "training": DETAIL,
        "reliable": CARD,
    }

    def incomplete(source, doc):
        rows = parse(source, doc)
        if doc.url == CARD:
            for row in rows:
                for _, proof in row["cutoff_candidates"]:
                    proof.pop("locator")
        return rows

    monkeypatch.setattr(google, "parse", incomplete)
    _, model, payload = step(CARD_BODY)
    assert model["knowledge_cutoff"] == {"status": "parse_failed"}
    assert "V-14 หลักฐานไม่ครบ" in model["validation"]["messages"]
    unpublished = next(
        m for m in payload["models"] if m["model_id"] == "gemini-3.1-pro-preview"
    )
    assert unpublished["knowledge_cutoff"] == {"status": "not_published"}
    assert {c["source"] for c in unpublished["cutoff_checks"]} == {"detail", "card"}


@pytest.mark.browser
def test_cutoff_recovery_dashboard(tmp_path, offline_google):
    from playwright.sync_api import sync_playwright

    step, app, test_client = offline_google
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    records = []
    artifact_path = os.getenv("VMS_RECOVERY_EVIDENCE")
    folder = Path(artifact_path) if artifact_path else tmp_path / "evidence"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        base = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel=os.getenv("VMS_BROWSER", "chrome"))
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))

            def download(name, index=0):
                with page.expect_download() as pending:
                    page.locator('[data-action="csv"]').nth(index).click()
                raw = pending.value.path().read_bytes()
                (folder / f"{name}.csv").write_bytes(raw)
                return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))

            events = None
            for i, card in enumerate(
                (None, CARD_BODY, CARD_BODY, None, CARD_BODY), start=1
            ):
                rid, model, payload = step(card)
                status = "ok" if card else "source_unavailable"
                assert model["knowledge_cutoff"]["status"] == status
                changes = [
                    c
                    for c in payload["changes"]
                    if c["run_id"] == rid
                    and c["model_id"] == MID
                    and c["field"] == "knowledge_cutoff"
                ]
                assert len(changes) == (1 if i in (2, 4, 5) else 0)
                if events is None:
                    events = payload["events"]
                    assert len(events) == 399
                assert payload["events"] == events
                records.append(
                    {"step": i, "run_id": rid, "model": model, "changes": changes}
                )

                try:
                    with page.expect_response(
                        lambda response: response.url == base + "/vms/catalog"
                    ) as fetched:
                        page.goto(f"{base}/vms/?step={i}#models/google")
                    response = fetched.value
                    assert response.ok
                    assert response.json()["vendors"]["google"]["last"]["run_id"] == rid
                    page.wait_for_selector("#query")
                except Exception:
                    page.screenshot(path=folder / f"failed-step-{i}.png")
                    (folder / f"failed-step-{i}.json").write_text(
                        json.dumps(
                            {"url": page.url, "run_id": rid, "page_errors": errors},
                            ensure_ascii=False,
                        ),
                        encoding="utf-8",
                    )
                    raise
                page.fill("#query", MID)
                row = page.locator("tbody tr")
                assert row.count() == 1
                if card:
                    proof = model["provenance"]["knowledge_cutoff"]
                    assert (
                        model["knowledge_cutoff"]["values"][0]["precision"] == "month"
                    )
                    assert (
                        row.get_by_role("link", name="2025-03", exact=True).count() == 1
                    )
                    assert test_client.get("/raw/" + proof["raw_sha256"]).status_code == 404
                    assert row.get_by_role("link", name="2025-03", exact=True).get_attribute(
                        "href"
                    ).startswith(proof["source_url"])
                else:
                    assert "HTTP 301" in model["cutoff_reason"]
                    assert TARGET not in json.dumps(payload)
                    assert "private-round04" not in json.dumps(payload)
                    assert "hidden-round04" not in (tmp_path / "runs.jsonl").read_text(
                        "utf-8"
                    )
                    status_tip = row.locator('[data-tip*="HTTP 301"]')
                    status_tip.hover()
                    assert "HTTP 301" in page.locator("#tooltip").inner_text()
                    status_tip.focus()
                    assert page.locator("#tooltip").is_visible()
                    if i == 1:
                        page.set_viewport_size({"width": 390, "height": 844})
                        status_tip.scroll_into_view_if_needed()
                        page.screenshot(path=folder / "step-1-D02-narrow.png")

                row.locator("a.detail").press("Enter")
                detail = (
                    page.locator("tbody tr").filter(has_text="Knowledge cutoff").first
                )
                detail.wait_for()
                assert status in detail.inner_text()
                cutoff = next(
                    r
                    for r in download(f"step-{i}-D03")
                    if r["field"] == "Knowledge cutoff"
                )
                assert cutoff["cutoff_status"] == status
                if card:
                    assert cutoff["precision"] == "month"
                    assert proof["source_url"] in cutoff["source_url"]
                    assert proof["fetched_at"] in cutoff["fetched_at"]
                else:
                    assert "HTTP 301" in cutoff["reason"]
                    assert DETAIL in cutoff["source_url"]
                    if i == 1:
                        detail.locator('[data-tip*="HTTP 301"]').focus()
                        assert "HTTP 301" in page.locator("#tooltip").inner_text()
                        page.screenshot(path=folder / "step-1-D03-narrow.png")

                if i in (4, 5):
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.locator('nav a[href="#changes"]').click()
                    page.get_by_role("heading", name="รายการที่เปลี่ยน").wait_for()
                    change = page.locator("tbody tr").filter(
                        has_text="Knowledge cutoff"
                    )
                    change.wait_for()
                    links = change.locator(f'a.ref[href^="{proof["source_url"]}"]')
                    assert links.count() == (1 if i == 4 else 2)
                    change.get_by_role("link", name="2025-03", exact=True).first.focus()
                    assert "Knowledge cutoff" in page.locator("#tooltip").inner_text()
                    assert CARD in download(f"step-{i}-D05")[0]["source_url"]
                    page.screenshot(path=folder / f"step-{i}-D05-narrow.png")
                    page.set_viewport_size({"width": 1400, "height": 900})
                if i == 1:
                    page.locator('nav a[href="#runs"]').click()
                    page.locator('select[data-filter="run_id"]').select_option(rid)
                    requests = download("step-1-D06", 1)
                    assert any(
                        MID in json.loads(r["model_ids"]) and r["status"] == "301"
                        for r in requests
                        if r["model_ids"]
                        and r["redirect_to"] == "https://storage.googleapis.com/…"
                    )
                    assert any("HTTP 301" in r["error"] for r in requests)
                    page.locator('select[data-filter="run_id"]').focus()
                    page.screenshot(path=folder / "step-1-D06-narrow.png")
                    page.set_viewport_size({"width": 1400, "height": 900})
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)

    old_proof = records[1]["model"]["provenance"]["knowledge_cutoff"]
    restored = records[4]["changes"][0]
    assert (
        restored["previous_observation"]["evidence"]
        == records[2]["model"]["provenance"]["knowledge_cutoff"]
    )
    assert (
        restored["previous_observation"]["evidence"]["fetched_at"]
        != restored["new_evidence"]["fetched_at"]
    )
    assert (
        records[3]["changes"][0]["old_evidence"]["raw_sha256"]
        == old_proof["raw_sha256"]
    )
    with database(tmp_path) as db:
        cleanup(db, "2029-01-01T00:00:00+00:00")
    assert old_proof["excerpt"] in source_text(old_proof["raw_sha256"])
    (folder / "recovery.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )
