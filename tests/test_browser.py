"""Real browser checks use only loopback and the offline replay."""

import csv
import io
import os
import threading
import time

import pytest
import uvicorn

from core.app import run
from web.app import create_app


@pytest.mark.browser
def test_local_ui(tmp_path):
    from playwright.sync_api import sync_playwright

    run(tmp_path, fixture=True)
    config = uvicorn.Config(
        create_app(tmp_path, True), host="127.0.0.1", port=0, log_level="error"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        port = server.servers[0].sockets[0].getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel=os.getenv("VMS_BROWSER", "chrome"), headless=True
            )
            page = browser.new_page(viewport={"width": 1400, "height": 920})
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(base)
            page.wait_for_selector("table", timeout=7000)
            for tab in ["home", "events", "changes", "runs", "models"]:
                page.locator(f'nav a[href="#{tab}"]').click()
                page.wait_for_selector("table", timeout=5000)
                assert page.locator('a.ref:not([target="_blank"])').count() == 0
                assert page.locator("a.ref").count() > 0
                if tab == "models":
                    page.fill("#query", "carbon")
                    assert page.locator("tbody tr").count() == 1
                    with page.expect_download() as dl:
                        page.locator('[data-action="csv"]').first.click()
                    raw = dl.value.path().read_bytes()
                    assert raw.startswith(b"\xef\xbb\xbf")
                    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
                    assert len(rows) == 1 and rows[0]["model_id"] == "gemini-4-carbon"
                    assert "https://" in rows[0]["source_url"] and rows[0]["fetched_at"]
                    page.locator("a.detail").first.click()
                    page.wait_for_selector("svg.plot")
                    assert "32,768" in page.locator("body").inner_text()
                    page.locator(".ref").first.focus()
                    assert page.locator("#tooltip").is_visible()
                    link = page.locator("a.raw").first.get_attribute("href")
                    response = page.request.get(base + link)
                    assert response.ok and response.headers["content-type"].startswith(
                        "text/plain"
                    )
                    assert page.request.post(base + "/run").status == 403
            page.goto(base + "/#models")
            page.wait_for_selector("#query")
            page.evaluate("""() => {
                const m = db.models[0]
                m.provenance.model_id.excerpt = "<script>window.excerptExecuted = true</script>"
                db.models = Array.from({length: 1000}, (_, i) =>
                    ({...m, model_id: "test-" + i, display_name: "<script>alert(1)</script>"}))
                render()
            }""")
            assert page.locator("tbody tr").count() == 50
            assert page.locator("tbody script").count() == 0
            assert "<script>" in page.locator("tbody").inner_text()
            page.locator("tbody a.ref").first.focus()
            assert (
                "<script>window.excerptExecuted = true</script>"
                in page.locator("#tooltip").inner_text()
            )
            assert page.evaluate("() => window.excerptExecuted") is None
            with page.expect_download() as dl:
                page.evaluate("""() => {
                    const t = tables[0]
                    t.rows = Array(10).fill(t.rows).flat()
                    t.rows[0].cells.display_name.value = "=HYPERLINK(123)"
                    saveCSV(t)
                }""")
            data = dl.value.path().read_bytes().decode("utf-8-sig")
            assert "'=HYPERLINK" in data
            assert len(list(csv.reader(io.StringIO(data)))) == 10001
            assert not errors, errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
