"""Render only invented claims in an isolated browser session."""

import csv
import io
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from synthetic_vendor_rules import TIME
from test_alibaba_synthetic import CONFIG, MID, REGION, assemble, doc

from core.app import database
from core.history import save
from web.app import create_app


@pytest.mark.browser
def test_round08_modes_and_price_basis_in_dashboard(tmp_path):
    from playwright.sync_api import sync_playwright

    vendor = CONFIG["vendor"]
    model = assemble(tmp_path)
    basis_old = doc("basis-old", "Old synthetic input USD 2", tmp_path)
    basis_new = doc("basis-new", "New synthetic input USD 3", tmp_path)
    computed = doc("cache-percent", "Synthetic cache price at 125%", tmp_path)
    active = {
        "status": "ok",
        "currency": "USD",
        "component": "input",
        "unit": "per_1m_tokens",
        "region": REGION,
        "service_tier": "standard",
        "evidence": model["provenance"]["model_id"],
    }
    show = {
        **active,
        "amount_usd": "0.61",
        "condition": {"mode": "non_thinking", "modality": "non-audio"},
    }
    hidden = [
        {**active, "amount_usd": "9.91", "condition": {"modality": "audio"}},
        {**active, "amount_usd": "9.92", "condition": {"promotion": "synthetic"}},
        {**active, "amount_usd": "9.93", "condition": {}, "region": "other-region"},
        {**active, "amount_usd": "9.94", "condition": {}, "effective_to": "2026-12-20"},
    ]
    rate = {
        **active,
        "component": "cache_write",
        "amount_usd": "2.50",
        "condition": {"cache_ttl": "5m"},
        "evidence": computed.evidence(computed.text, "Synthetic percentage"),
        "basis_evidence": basis_old.evidence(basis_old.text, "Old synthetic basis"),
    }
    previous = {**model, "prices": [show, *hidden, rate]}
    after = {
        **rate,
        "amount_usd": "3.75",
        "basis_evidence": basis_new.evidence(basis_new.text, "New synthetic basis"),
    }
    current = {**model, "prices": [show, *hidden, after]}
    with database(tmp_path) as db:
        for name in ("synthetic-first", "synthetic-second"):
            db.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)",
                (name, vendor, TIME, TIME, "success", 1, 0, 0, "fixture"),
            )
        for sha_path in (tmp_path / "raw").glob("*.gz"):
            db.execute(
                "INSERT INTO source_fetches VALUES (?,?,?,?,?)",
                ("synthetic-second", vendor, sha_path.stem, TIME, "{}"),
            )
        save(db, "synthetic-first", vendor, [previous], {}, TIME)
        save(db, "synthetic-second", vendor, [current], {MID: previous}, TIME)
        db.commit()

    config = {
        **CONFIG,
        "display_name": "Synthetic document experiment",
        "pricing_scope": {"tier": "standard", "region": REGION},
    }
    artifact = os.getenv("VMS_ROUND08_ARTIFACTS")
    dest = Path(artifact) if artifact else tmp_path
    app = create_app(tmp_path, demo=True, configs={vendor: config}, schedule=False)
    with (
        TestClient(app) as client,
        sync_playwright() as playwright,
        playwright.chromium.launch(
            channel=os.getenv("VMS_BROWSER", "chrome")
        ) as browser,
    ):
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def serve(route):
            request = route.request
            if request.method != "GET" or not request.url.startswith(
                "http://testserver/"
            ):
                route.abort()
                return
            response = client.get(request.url.removeprefix("http://testserver"))
            route.fulfill(
                status=response.status_code,
                headers=dict(response.headers),
                body=response.content,
            )

        def export(button, filename):
            with page.expect_download() as handle:
                button.click()
            path = dest / filename
            handle.value.save_as(path)
            return list(csv.DictReader(io.StringIO(path.read_text("utf-8-sig"))))

        page.route("**/*", serve)
        page.goto(f"http://testserver/?view=1#models/{vendor}")
        model_row = page.locator("tbody tr").first
        model_row.wait_for()
        assert "$0.61 (non_thinking)" in model_row.inner_text()
        assert all(
            "$" + n not in model_row.inner_text()
            for n in ("9.91", "9.92", "9.93", "9.94")
        )
        page.screenshot(path=dest / "synthetic-D02.png")

        page.locator("a.detail").first.click()
        mode_row = page.locator("tr").filter(has_text="Max input · thinking")
        mode_row.wait_for()
        assert "730,000" in mode_row.inner_text()
        archived = client.get(mode_row.locator("a.raw").get_attribute("href"))
        assert archived.headers["content-type"].startswith("text/plain")
        assert "730,000" in archived.text
        detail_rows = export(
            page.locator('#view [data-action="csv"]').first, "synthetic-D03.csv"
        )
        assert any(
            row["field"] == "Max input · thinking"
            and row["value"] == "730000"
            and row["source_url"].endswith("/detail.md")
            and row["fetched_at"] == TIME
            for row in detail_rows
        )
        assert all(
            label in page.locator("body").inner_text()
            for label in ("9.91", "9.92", "9.93", "9.94")
        )
        page.screenshot(path=dest / "synthetic-D03.png")

        page.goto(f"http://testserver/?view=4#events/{vendor}")
        changed = (
            page.locator("tr")
            .filter(has_text="New synthetic basis")
            .filter(has_text="Old synthetic basis")
        )
        changed.wait_for()
        history = export(
            page.locator('#view [data-action="csv"]').first, "synthetic-D04.csv"
        )
        assert any(
            "basis-old.md" in row["source_url"]
            and "basis-new.md" in row["source_url"]
            and row["old_amount_usd"] == "2.50"
            and row["new_amount_usd"] == "3.75"
            for row in history
        )
        page.screenshot(path=dest / "synthetic-D04.png")
        assert not errors
