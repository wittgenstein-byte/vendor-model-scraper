"""Real browser checks use only loopback and the offline replay."""

import asyncio
import csv
import io
import os
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from core.app import run
from core.sources import vendors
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
            page.goto(base + "/")
            assert page.url == base + "/vms/"
            page.wait_for_selector("table", timeout=7000)
            theme = page.locator("#theme")
            vendor_filter = page.locator('select[data-filter="vendor"]')
            assert vendor_filter.locator("option").count() == 9
            for slug, status in (
                ("google", "เปิดใช้งาน"),
                ("anthropic", "เปิดใช้งาน"),
                ("byteplus", "เอกสารอ้างอิงเท่านั้น"),
                ("alibaba", "เอกสารอ้างอิงเท่านั้น"),
            ):
                vendor_filter.select_option(slug)
                assert status in vendor_filter.locator("option:checked").inner_text()
                assert page.locator("#refresh").is_disabled() == (
                    slug in ("byteplus", "alibaba")
                )
            vendor_filter.select_option("")
            assert page.locator("#refresh").is_enabled()
            switch_theme = theme.locator("summary")
            light = theme.get_by_role("button", name="ธีมสว่าง")
            dark = theme.get_by_role("button", name="ธีมมืด")
            system = theme.get_by_role("button", name="ธีมตามระบบ")
            page.emulate_media(color_scheme="dark")
            page.wait_for_selector("html[data-theme='dark'] table")
            switch_theme.focus()
            page.keyboard.press("Enter")
            assert light.is_visible()
            page.keyboard.press("Escape")
            assert not light.is_visible()
            switch_theme.click()
            light.click()
            assert theme.get_attribute("data-mode") == "light"
            assert theme.locator('[data-icon="light"]').is_visible()
            assert page.locator("html").get_attribute("data-theme") == "light"
            page.reload()
            page.wait_for_selector("table")
            assert theme.get_attribute("data-mode") == "light"
            assert page.locator("html").get_attribute("data-theme") == "light"
            switch_theme.click()
            assert light.get_attribute("aria-pressed") == "true"
            dark.click()
            assert theme.locator('[data-icon="dark"]').is_visible()
            assert page.locator("html").get_attribute("data-theme") == "dark"
            switch_theme.click()
            system.click()
            assert page.locator("html").get_attribute("data-theme") == "dark"
            page.emulate_media(color_scheme="light")
            page.wait_for_selector("html[data-theme='light'] table")
            switch_theme.click()
            color = theme.get_by_label("สีเน้น")
            canvas = page.locator("body")
            header = page.locator(".workspace-header")
            rail = page.locator(".sidebar")
            toggle = rail.locator("#nav-toggle")
            for width in (390, 1400):
                page.set_viewport_size({"width": width, "height": 900})
                toggle.click()
                assert page.locator("#nav").is_hidden()
                assert toggle.is_visible() and toggle.get_attribute("aria-expanded") == "false"
                toggle.press("Enter")
                assert page.locator("#nav").is_visible()
                assert toggle.get_attribute("aria-expanded") == "true"
            switch_theme.click()
            sheet = page.locator(".overview-list")
            background = "(el) => getComputedStyle(el).background"
            ink = "(el) => getComputedStyle(el).color"
            surfaces = [canvas, header, rail, sheet]
            defaults = [surface.evaluate(background) for surface in surfaces]
            body_ink = canvas.evaluate(ink)
            color.fill("#e6abf1")
            assert all(
                surface.evaluate(background) != base
                for surface, base in zip(surfaces, defaults)
            )
            assert canvas.evaluate(ink) == body_ink
            refresh = page.locator("#refresh")
            assert refresh.evaluate("(el) => getComputedStyle(el).backgroundColor") == (
                "rgb(230, 171, 241)"
            )
            assert refresh.evaluate("(el) => getComputedStyle(el).color") == "rgb(0, 0, 0)"
            page.reload()
            page.wait_for_selector("table")
            switch_theme.click()
            assert color.input_value() == "#e6abf1"
            color.fill("#201130")
            assert refresh.evaluate("(el) => getComputedStyle(el).color") == (
                "rgb(255, 255, 255)"
            )
            theme.get_by_role("button", name="คืนสีเริ่มต้น").click()
            assert color.input_value() == "#242424"
            assert page.locator("html[data-custom-accent]").count() == 0
            switch_theme.click()
            for tab in ["home", "events", "changes", "runs", "models"]:
                page.locator(f'nav a[href="#{tab}"]').click()
                page.wait_for_selector(
                    ".overview-table" if tab == "home" else "table.data-table",
                    timeout=5000,
                )
                assert page.locator('a.ref:not([target="_blank"])').count() == 0
                if tab == "home":
                    assert page.locator(".overview-table a.ref, .overview-table a.raw").count() == 0
                else:
                    assert page.locator("a.ref").count() > 0
                if tab == "models":
                    page.fill("#query", "carbon")
                    assert page.locator("tbody tr").count() == 2
                    page.locator('select[data-filter="vendor"]').select_option("google")
                    assert page.locator("tbody tr").count() == 1
                    with page.expect_download() as dl:
                        page.locator('[data-action="csv"]').first.click()
                    raw = dl.value.path().read_bytes()
                    assert raw.startswith(b"\xef\xbb\xbf")
                    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
                    assert len(rows) == 1 and rows[0]["model_id"] == "gemini-4-carbon"
                    assert "https://" in rows[0]["source_url"] and rows[0]["fetched_at"]
                    assert "↗" not in rows[0]["model_id"] and "↗" not in rows[0]["display_name"]
                    assert "<" not in rows[0]["model_id"] and "<" not in rows[0]["display_name"]
                    page.locator("a.detail").first.click()
                    page.wait_for_selector('table[aria-label="ราคาตามวันตรวจ"]')
                    assert "32,768" in page.locator("body").inner_text()
                    page.locator(".ref").first.focus()
                    assert page.locator("#tooltip").is_visible()
                    assert page.locator("a.ref").first.get_attribute("href").startswith("https://")
                    assert page.locator('a[href^="/raw/"]').count() == 0
                    assert page.request.post(base + "/vms/run").status == 403
            page.goto(base + "/vms/#models")
            page.wait_for_selector("#query")
            page.fill("#query", "")
            page.locator('select[data-filter="vendor"]').select_option("")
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


@pytest.mark.browser
def test_frontend_fault_isolation(tmp_path):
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

            # 1. Corrupt widget is isolated without crashing sibling panels or navigation.
            page.goto(f"{base}/vms/#detail/google%2Fgemini-4-carbon")
            page.wait_for_selector("table", timeout=7000)
            page.evaluate("""() => {
                const m = db.models.find(item => item.model_id === "gemini-4-carbon");
                window.__origPrices = m.prices;
                Object.defineProperty(m, "prices", {
                    configurable: true,
                    get() { throw new Error("corrupt prices payload"); }
                });
                render();
            }""")
            error_panel = page.locator('[data-error-boundary="ราคาและเงื่อนไข"]')
            assert error_panel.is_visible()
            assert "corrupt prices payload" in error_panel.inner_text()
            assert page.get_by_role("heading", name="ข้อมูลโมเดล").is_visible()
            assert page.get_by_role("heading", name="เหตุการณ์ราคา").is_visible()
            assert page.locator("nav a").count() == 5
            page.evaluate("""() => {
                const m = db.models.find(item => item.model_id === "gemini-4-carbon");
                Object.defineProperty(m, "prices", {
                    configurable: true,
                    writable: true,
                    value: window.__origPrices
                });
            }""")

            # 2. Malformed hash escape does not throw URIError.
            page.goto(f"{base}/vms/#detail/%E0%A4%A")
            page.wait_for_selector("#view", timeout=5000)
            assert "ไม่พบโมเดลนี้ในข้อมูลล่าสุด" in page.locator("#view").inner_text()

            # 3. Search input DOM node stays mounted and focused while filtering.
            page.goto(f"{base}/vms/#models")
            page.wait_for_selector("#query", timeout=5000)
            page.evaluate('() => { window.__queryEl = document.querySelector("#query"); }')
            page.locator("#query").click()
            page.keyboard.type("carbon")
            assert page.evaluate(
                "() => window.__queryEl === document.querySelector('#query') && document.activeElement === window.__queryEl"
            )
            assert page.locator("tbody tr").count() == 2
            assert page.evaluate("() => tables[0].rows.length") == 2
            google_carbon = page.locator("tbody tr").filter(has_text="Google Gemini API").first
            pplx_carbon = page.locator("tbody tr").filter(has_text="Perplexity Agent API").first
            assert google_carbon.locator('a.model-page[href^="https://aistudio.google.com/docs/models/"]').count() >= 1
            assert pplx_carbon.locator('a.model-page[href*="aistudio.google.com"]').count() == 0
            assert pplx_carbon.locator("a.model-page").count() == 0
            assert pplx_carbon.locator("a.model-index").first.get_attribute("href") == (
                "https://docs.perplexity.ai/docs/agent-api/models#:~:text=google%2Fgemini-4-carbon"
            )

            # 4. Refresh button recovers cleanly when POST /vms/run fails on the network.
            page.route("**/vms/run*", lambda route: route.abort())
            page.locator("#refresh").click()
            page.wait_for_selector("#alert .notice-error", timeout=5000)
            assert not page.locator("#refresh").is_disabled()
            assert "เริ่มงานไม่ได้" in page.locator("#alert").inner_text()

            assert not errors, errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.mark.browser
def test_multivendor_ui_all_six_vendors(tmp_path):
    from playwright.sync_api import sync_playwright

    configs = {
        slug: {**cfg, "enabled": True}
        for slug, cfg in vendors(include_disabled=True).items()
    }
    assert set(configs) >= {
        "google",
        "openai",
        "anthropic",
        "perplexity",
        "deepseek",
        "xai",
    }
    run(tmp_path, fixture=True, configs=configs)
    config = uvicorn.Config(
        create_app(tmp_path, True, configs=configs),
        host="127.0.0.1",
        port=0,
        log_level="error",
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    shot_dir = os.getenv("VMS_SCREENSHOT_DIR")
    shots = Path(shot_dir) if shot_dir else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        port = server.servers[0].sockets[0].getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel=os.getenv("VMS_BROWSER", "chrome"), headless=True
            )
            page = browser.new_page(viewport={"width": 1400, "height": 920})
            page_errors = []
            console_errors = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text)
                if msg.type == "error"
                else None,
            )

            # 1. Overview: the catalog combines enabled vendors.
            page.goto(base + "/vms/")
            page.wait_for_selector(".overview-table", timeout=7000)
            directory = page.locator(".provider-directory")
            assert not directory.evaluate("(el) => el.open")
            directory.locator("summary").click()
            assert directory.locator("li").count() == 8
            assert directory.locator('[data-mode="reference_only"]').count() == 2
            for slug, host in (
                ("byteplus", "docs.byteplus.com"),
                ("alibaba", "www.alibabacloud.com"),
            ):
                assert slug not in configs
                links = directory.locator(f'a[href^="https://{host}/"][target="_blank"]')
                assert links.count() == 2
                response = page.request.post(
                    f"{base}/vms/run?vendor={slug}",
                    headers={"origin": base, "x-local-run": "1"},
                )
                assert response.status == 404
            vendor_filter = page.locator('select[data-filter="vendor"]')
            assert vendor_filter.locator("option").count() == len(configs) + 3
            for slug, cfg in configs.items():
                assert vendor_filter.locator(f'option[value="{slug}"]').inner_text() == (
                    cfg["display_name"] + " · เปิดใช้งาน"
                )
            home_text = page.locator(".overview-table").inner_text()
            assert "[object Object]" not in home_text
            assert page.locator('a.ref:not([target="_blank"])').count() == 0
            assert page.locator(".overview-table a.detail").count() > 0
            assert page.locator(".overview-table a.ref, .overview-table a.raw").count() == 0
            assert page.evaluate(
                "() => document.documentElement.scrollWidth <= window.innerWidth"
            )
            if shots:
                page.evaluate("window.scrollTo(0, 0)")
                page.screenshot(path=shots / "d01_overview_6vendors.png")
            page.clock.set_fixed_time("2026-12-31T17:30:00Z")  # Jan 1, 2027 in Bangkok
            page.evaluate("""() => {
                db.demo = false;
                const event = (vendor, detected_at, event) => ({vendor, detected_at, event});
                db.events = [
                    event("google", "2026-12-02T16:59:59Z", "increase"),
                    event("google", "2026-12-02T17:00:00Z", "increase"),
                    event("google", "2026-12-31T17:00:00Z", "decrease"),
                    event("google", "2026-12-31T17:00:00Z", "added"),
                    event("openai", "2026-12-31T17:00:00Z", "decrease"),
                ];
                db.runs.unshift({...db.vendors.google.last, status:"source_unavailable"});
                render();
            }""")
            google_card = directory.locator('[data-vendor="google"]')
            if not google_card.is_visible():
                directory.locator("summary").click()
            assert "ใช้ข้อมูลเก่า" in google_card.inner_text()
            assert "ยังสรุปการเปลี่ยนแปลงไม่ได้" in google_card.inner_text()
            google_card.get_by_text("ปรับราคา 2 ครั้งใน 30 วัน").click()
            page.wait_for_selector('[data-filter="event"]')
            assert vendor_filter.input_value() == "google"
            assert page.locator('[data-filter="event"]').input_value() == "adjustments"
            assert page.locator("tbody tr").count() == 2
            page.goto(base + "/vms/#home")
            page.wait_for_selector(".overview-table")
            page.evaluate("""() => {
                const google = db.models.find(m => m.vendor === "google");
                const openai = db.models.find(m => m.vendor === "openai");
                const shutdown = (value) => ({status: "ok", precision: "day", value});
                db.vendors.xai.last = null;
                db.runs = db.runs.filter(run => !["google", "openai", "xai"].includes(run.vendor));
                const recent = "2026-12-31T17:15:00Z";
                const firstDay = "2026-12-25T17:00:00Z";
                const tooOld = "2026-12-25T16:59:00Z";
                db.runs.push(
                    {vendor: "google", run_id: "together", status: "success", finished: recent},
                    {vendor: "google", run_id: "first-import", status: "success", finished: firstDay},
                    {vendor: "openai", run_id: "together", status: "success", finished: firstDay},
                    {vendor: "openai", run_id: "too-old", status: "success", finished: tooOld},
                );
                const added = (vendor, model_id) =>
                    ({vendor, model_id, run_id: "together", change: "new_model"});
                db.changes = [
                    added("google", "shared-id"),
                    added("google", "shared-id"),
                    added("openai", "shared-id"),
                    added("openai", "successor"),
                    { ...added("openai", "successor"), run_id: "too-old" },
                    { ...added("google", "successor"), run_id: "first-import" },
                ];
                db.models = [
                    {...google, model_id: "shared-id", display_name: "Google test model",
                     lifecycle: "deprecated", earliest_shutdown_date: null,
                     confirmed_shutdown_date: shutdown("2027-01-01"),
                     replacement_models: {status: "ok", values: ["successor"]}},
                    {...openai, model_id: "shared-id", display_name: "OpenAI test model",
                     lifecycle: "deprecated", confirmed_shutdown_date: null,
                     earliest_shutdown_date: shutdown("2027-02-01")},
                    {...openai, model_id: "successor", display_name: "OpenAI successor",
                     confirmed_shutdown_date: shutdown("2027-02-01")},
                    {...google, model_id: "successor", display_name: "Google successor",
                     confirmed_shutdown_date: shutdown("2027-01-31")},
                ];
                render();
            }""")
            new_models = page.locator('[data-key="new"]')
            assert new_models.locator("strong").inner_text() == "2"
            new_models.click()
            assert new_models.get_attribute("aria-pressed") == "true"
            assert page.locator(".overview-table tbody tr").count() == 2
            assert "Google test model" in page.locator(".overview-table tbody").inner_text()
            vendor_filter.select_option("openai")
            assert new_models.locator("strong").inner_text() == "1"
            assert "OpenAI test model" in page.locator(".overview-table tbody").inner_text()
            assert "OpenAI successor" not in page.locator(".overview-table tbody").inner_text()
            vendor_filter.select_option("")
            new_models.click()
            soon = page.locator('[data-key="soon"]')
            watch = page.locator('[data-key="watch"]')
            assert configs["xai"]["display_name"] in page.locator("#alert").inner_text()
            assert soon.locator("strong").inner_text() == "2"
            assert watch.locator("strong").inner_text() == "1"
            soon.focus()
            page.keyboard.press("Enter")
            assert soon.get_attribute("aria-pressed") == "true"
            assert soon.evaluate("(el) => el === document.activeElement")
            assert page.locator(".overview-table tbody tr").count() == 2
            assert "วันนี้" in page.locator(".overview-table tbody tr").first.inner_text()
            google_row = page.locator(".overview-table tbody tr").first
            assert google_row.locator(".tag.deprecated").is_visible()
            assert google_row.locator('a[href$="google%2Fsuccessor"]').count() == 1
            soon.click()
            watch.click()
            assert page.locator(".overview-table tbody tr").count() == 1
            assert "อาจยุติบริการ 1 ก.พ. 2027" in page.locator(".overview-table").inner_text()
            watch.click()
            vendor_filter.select_option("google")
            page.locator("#query").fill("shared-id")
            assert page.locator(".overview-table tbody tr").count() == 1
            assert watch.locator("strong").inner_text() == "0"
            page.locator(".overview-table a.detail").first.click()
            page.locator('#detail-back a[href="#home"]').click()
            assert page.locator("#query").input_value() == "shared-id"
            assert vendor_filter.input_value() == "google"
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate(
                "() => document.documentElement.scrollWidth <= window.innerWidth"
            )
            assert page.locator(".overview-mobile-label").first.is_visible()
            page.set_viewport_size({"width": 1400, "height": 920})
            page.reload()


            # 2. D-02 Models: Perplexity, DeepSeek, xAI, OpenAI non-reasoning.
            page.locator('nav a[href="#models"]').click()
            page.wait_for_selector("#query", timeout=5000)
            if shots:
                page.screenshot(path=shots / "d02_models_all_vendors.png")

            # Perplexity
            page.locator('select[data-filter="vendor"]').select_option("perplexity")
            pplx_text = page.locator("tbody").inner_text()
            assert "perplexity/sonar" in pplx_text
            assert "perplexity/hydra-1-flash" in pplx_text
            assert "[object Object]" not in pplx_text
            assert page.locator('a.ref:not([target="_blank"])').count() == 0

            # DeepSeek
            page.locator('select[data-filter="vendor"]').select_option("deepseek")
            ds_row = page.locator("tbody tr").filter(has_text="deepseek-v4-pro").first
            ds_text = ds_row.inner_text()
            assert "1,048,576" in ds_text
            assert "393,216" in ds_text
            assert "Off-peak" in ds_text and "Peak" in ds_text
            assert "$0.66" in ds_text and "$1.32" in ds_text
            assert "[object Object]" not in ds_text
            ds_row.locator("a.ref", has_text="Off-peak").first.focus()
            assert "Chinese public holidays" in page.locator("#tooltip").inner_text()
            with page.expect_download() as dl:
                page.locator('[data-action="csv"]').first.click()
            ds_raw = dl.value.path().read_bytes()
            assert ds_raw.startswith(b"\xef\xbb\xbf")
            ds_csv = list(csv.DictReader(io.StringIO(ds_raw.decode("utf-8-sig"))))
            ds_pro = next(r for r in ds_csv if r["model_id"] == "deepseek-v4-pro")
            assert "0.66" in ds_pro["input"] and "1.32" in ds_pro["input"]
            assert "https://api-docs.deepseek.com" in ds_pro["source_url"]
            assert ds_pro["fetched_at"]

            # xAI
            page.locator('select[data-filter="vendor"]').select_option("xai")
            grok_row = page.locator("tbody tr").filter(has_text="grok-4.7").first
            grok_text = grok_row.inner_text()
            assert "500,000" in grok_text
            assert "No text output limit" in grok_text
            assert "2026-05" in grok_text
            assert "<200000" in grok_text and ">=200000" in grok_text
            assert "[object Object]" not in grok_text
            assert page.locator('a.ref:not([target="_blank"])').count() == 0

            # OpenAI non-reasoning model shows readable label + verified link (not blank).
            page.locator('select[data-filter="vendor"]').select_option("openai")
            page.fill("#query", "gpt-4.1")
            gpt41_row = page.locator("tbody tr").filter(has_text="gpt-4.1").first
            assert gpt41_row.locator("a.ref", has_text="ไม่รองรับ").count() >= 1

            # 3. D-03 Detail: Perplexity literal & percent-encoded slash in model ID.
            for hash_path in (
                "#detail/perplexity/perplexity/sonar",
                "#detail/perplexity%2Fperplexity%2Fsonar",
            ):
                page.goto(f"{base}/vms/{hash_path}")
                page.wait_for_selector("table", timeout=5000)
                body = page.locator("body").inner_text()
                assert "perplexity/sonar" in body
                assert "Sonar" in body
                assert "ไม่พบโมเดลนี้ในข้อมูลล่าสุด" not in body
                assert "[object Object]" not in body
                assert page.locator('a.ref:not([target="_blank"])').count() == 0

            # 4. D-03 Detail: DeepSeek (defaults, mode defaults, aliases, schedule, basis_evidence).
            page.goto(f"{base}/vms/#detail/deepseek/deepseek-v4-pro")
            page.wait_for_selector("table", timeout=5000)
            ds_detail = page.locator("body").inner_text()
            assert "Max output (ค่าเริ่มต้น)" in ds_detail
            assert "65,536" in ds_detail
            assert "8,192" in ds_detail and "131,072" in ds_detail
            assert "medium → high" in ds_detail
            assert "Chinese public holidays" in ds_detail
            assert "อ้างอิงฐานราคา" in ds_detail
            assert "[object Object]" not in ds_detail
            assert '{"billing_tier"' not in ds_detail
            assert '{"medium"' not in ds_detail
            assert page.locator(".basis-stack a.ref[target='_blank']").count() >= 1
            assert page.locator(".basis-stack a.ref[target='_blank']").count() >= 1
            with page.expect_download() as dl:
                page.locator('[data-action="csv"]').nth(1).click()
            prices_raw = dl.value.path().read_bytes()
            assert prices_raw.startswith(b"\xef\xbb\xbf")
            prices_rows = list(
                csv.DictReader(io.StringIO(prices_raw.decode("utf-8-sig")))
            )
            assert len(prices_rows) >= 6
            assert all(
                r["source_url"] and r["fetched_at"] and r["basis_evidence"]
                for r in prices_rows
            )
            if shots:
                page.screenshot(
                    path=shots / "d03_detail_deepseek_v4_pro.png", full_page=True
                )

            # 5. D-03 Detail: xAI Grok 4.7 (No text output limit link, US region, tools, basis_evidence).
            page.goto(f"{base}/vms/#detail/xai/grok-4.7")
            page.wait_for_selector("table", timeout=5000)
            xai_detail = page.locator("body").inner_text()
            assert (
                page.locator('a.ref[target="_blank"]', has_text="No text output limit").count()
                >= 1
            )
            assert "US" in xai_detail
            assert "web_search" in xai_detail and "code_execution" in xai_detail
            assert "อ้างอิงฐานราคา" in xai_detail
            assert page.locator(".basis-stack a.ref[target='_blank']").count() >= 1
            assert page.locator(".basis-stack a.ref[target='_blank']").count() >= 1
            assert "[object Object]" not in xai_detail
            assert '{"billing_tier"' not in xai_detail
            series_options = page.locator('select[data-filter="series"] option').all_inner_texts()
            assert all('{"' not in opt for opt in series_options)
            if shots:
                page.screenshot(
                    path=shots / "d03_detail_xai_grok_4_7.png", full_page=True
                )

            # 6. Synthetic reasoning conflict & CSV formula injection protection.
            page.evaluate("""() => {
                const m = db.models.find(item => item.vendor === "xai" && item.model_id === "grok-4.7");
                const baseProof = m.provenance.reasoning;
                const altProof = {
                    ...baseProof,
                    source_url: "https://docs.grok.com/developers/model-capabilities/text/reasoning.md",
                    locator: "Reasoning guide / grok-4.7",
                    excerpt: "levels: low, medium, high",
                };
                m.reasoning = {
                    status: "conflict",
                    choices: [
                        {
                            value: { supported: true, control: "effort", levels: ["low", "medium", "high", "xhigh"], default: "high" },
                            evidence: baseProof,
                        },
                        {
                            value: { supported: true, control: "effort", levels: ["low", "medium", "high"], default: "medium" },
                            evidence: altProof,
                        },
                    ],
                };
                m.prices[0].raw_label = "=HYPERLINK(\\"https://evil.example\\", \\"x\\")";
                render();
            }""")
            reasoning_row = page.locator("tbody tr").filter(has_text="Reasoning Effort").first
            reasoning_text = reasoning_row.inner_text()
            assert "ข้อมูลขัดกัน" in reasoning_text
            assert '{"control"' not in reasoning_text
            assert reasoning_row.locator('a.ref[target="_blank"]').count() >= 2
            with page.expect_download() as dl:
                page.locator('[data-action="csv"]').nth(0).click()
            spec_raw = dl.value.path().read_bytes()
            assert spec_raw.startswith(b"\xef\xbb\xbf")
            spec_rows = list(csv.DictReader(io.StringIO(spec_raw.decode("utf-8-sig"))))
            thinking_csv = next(r for r in spec_rows if r["field"] == "Reasoning Effort")
            assert (
                "https://docs.grok.com/developers/model-capabilities/text/reasoning.md"
                in thinking_csv["source_url"]
            )
            assert " | " in thinking_csv["source_url"]
            assert thinking_csv["fetched_at"]

            with page.expect_download() as dl:
                page.locator('[data-action="csv"]').nth(1).click()
            injected_csv = dl.value.path().read_bytes().decode("utf-8-sig")
            assert "'=HYPERLINK" in injected_csv

            assert not page_errors, page_errors
            assert not console_errors, console_errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.mark.browser
def test_redesign_invariants(tmp_path):
    from playwright.sync_api import sync_playwright

    run(tmp_path, fixture=True)
    inner_app = create_app(tmp_path, True)
    catalog_gate = threading.Event()

    async def gated_app(scope, receive, send):
        if (
            scope["type"] == "http"
            and scope.get("path") == "/vms/catalog"
            and not catalog_gate.is_set()
        ):
            await asyncio.to_thread(catalog_gate.wait, 5.0)
        await inner_app(scope, receive, send)

    config = uvicorn.Config(
        gated_app, host="127.0.0.1", port=0, log_level="error"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        port = server.servers[0].sockets[0].getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel=os.getenv("VMS_BROWSER", "chrome"), headless=True
            )
            page = browser.new_page(viewport={"width": 1400, "height": 920})
            page_errors = []
            console_errors = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text)
                if msg.type == "error"
                else None,
            )

            # 1. The skeleton renders before /vms/catalog resolves, without any table nodes.
            page.goto(base + "/vms/", wait_until="domcontentloaded")
            skel = page.locator('#view .skeleton-shell[role="status"][aria-busy="true"]')
            skel.wait_for(state="visible", timeout=5000)
            assert page.locator("table").count() == 0
            assert page.locator("tbody").count() == 0

            catalog_gate.set()
            page.wait_for_selector("table.overview-table", timeout=7000)
            assert page.locator(".skeleton-shell").count() == 0
            assert page.locator(".kpi-strip").count() == 0

            # 2. Crisp Lucide SVG icons & ARIA semantics in nav, actions, and sortable headers.
            assert page.locator("#nav a svg.icon").count() == 5
            assert page.locator('#nav a[aria-current="page"]').count() == 1
            assert page.locator('#nav a.selected[aria-current="page"][href="#home"]').count() == 1
            assert page.locator("#refresh svg.icon").count() >= 1

            page.locator('nav a[href="#models"]').click()
            page.wait_for_selector("table.data-table", timeout=5000)
            assert page.locator('#nav a[aria-current="page"][href="#models"]').count() == 1
            assert page.locator('th[scope="col"][aria-sort="none"]').count() >= 5
            assert page.locator('[data-action="csv"] svg.icon').count() >= 1
            assert page.locator('[data-action="columns"] svg.icon').count() >= 1

            first_sort = page.locator('th[scope="col"] button.th-sort').first
            first_sort.click()
            assert page.locator('th[scope="col"][aria-sort="ascending"]').count() == 1
            page.locator('th[scope="col"][aria-sort="ascending"] button.th-sort').click()
            assert page.locator('th[scope="col"][aria-sort="descending"]').count() == 1

            hint = page.locator("th .th-hint[data-tip]").first
            hint.focus()
            assert page.locator("#tooltip").is_visible()
            assert len(page.locator("#tooltip").inner_text().strip()) > 3

            # 3. D-03 Daily prices, separate schedules and actual price changes.
            page.goto(f"{base}/vms/#detail/google%2Fgemini-4-carbon")
            page.wait_for_selector('table[aria-label="ราคาตามวันตรวจ"]', timeout=5000)
            assert page.locator(".model-meta-ribbon").is_visible()
            assert page.locator("svg.plot").count() == 0
            def compare_history(route):
                response = route.fetch()
                raw = response.json()
                base = next(
                    item
                    for item in raw["series"]
                    if item["component"] == "input"
                    and item["service_tier"] == "standard"
                    and item["unit"] == "per_1m_tokens"
                )

                def series(component, tier, unit, prompt, first, second):
                    return {
                        **base,
                        "key": f"{component}-{tier}-{unit}-{prompt}",
                        "component": component,
                        "service_tier": tier,
                        "unit": unit,
                        "condition": {"prompt_tokens": prompt},
                        "days": {
                            "2026-12-19": {"amount_usd": first},
                            "2026-12-20": {"amount_usd": second},
                        },
                    }

                route.fulfill(
                    response=response,
                    json={
                        "series": [
                            series("input", "standard", "per_1m_tokens", "<=272000", "40", "45"),
                            series("input", "standard", "per_1m_tokens", ">272000", "80", "80"),
                            series("input", "priority", "per_1m_tokens", "<=272000", "90", "90"),
                            series("input", "standard", "per_call", "<=272000", "3", "3"),
                            series("cache_read", "standard", "per_1m_tokens", "<=272000", "2", "2"),
                            series("cache_read", "standard", "per_1m_tokens", ">272000", "4", "4"),
                        ]
                    },
                )

            history_route = "**/vms/price-history?**"
            page.route(history_route, compare_history)
            page.reload()
            page.wait_for_selector("svg.plot")
            assert page.locator("svg.plot .plot-comparison-line").count() == 2
            component = page.locator('select[data-filter="historyComponent"]')
            component.select_option("cache")
            daily = page.get_by_role("table", name="ราคาตามวันตรวจ")
            assert daily.locator("tbody tr").count() == 2
            assert daily.locator("thead th").count() == 3
            assert page.locator("svg.plot").count() == 0
            component.select_option("input")
            assert page.locator("svg.plot .plot-comparison-line").count() == 2
            page.unroute(history_route, compare_history)

            page.evaluate("""() => {
                const baseEv = db.events.find(
                    e => e.vendor === "google" && e.model_id === "gemini-4-carbon" && e.component === "input"
                );
                if (!baseEv) return;
                const common = {
                    vendor: baseEv.vendor,
                    model_id: baseEv.model_id,
                    component: baseEv.component,
                    service_tier: baseEv.service_tier,
                    unit: baseEv.unit,
                    region: baseEv.region,
                    condition: baseEv.condition,
                    old_evidence: baseEv.new_evidence,
                    new_evidence: baseEv.new_evidence,
                    run_id: baseEv.run_id,
                };
                db.events = [
                    {
                        ...common,
                        event_id: "syn-sched",
                        event: "scheduled",
                        detected_at: "2026-12-21T04:00:00Z",
                        vendor_effective_date: "2027-01-15",
                        old_amount_usd: 1.5,
                        new_amount_usd: 1.8,
                        change_pct: 20,
                    },
                    {
                        ...common,
                        event_id: "syn-dec",
                        event: "decrease",
                        detected_at: "2026-12-20T04:00:00Z",
                        old_amount_usd: 2.0,
                        new_amount_usd: 1.5,
                        change_pct: -25,
                    },
                    {
                        ...common,
                        event_id: "syn-inc",
                        event: "increase",
                        detected_at: "2026-12-19T04:00:00Z",
                        old_amount_usd: 1.25,
                        new_amount_usd: 2.0,
                        change_pct: 60,
                    },
                    {
                        ...baseEv,
                        event_id: "syn-add",
                        event: "added",
                        detected_at: "2026-12-18T04:00:00Z",
                        old_amount_usd: null,
                        new_amount_usd: 1.25,
                        change_pct: null,
                    },
                ];
                render();
            }""")
            assert page.locator("svg.plot .plot-grid").count() >= 2
            assert page.locator(".chart-legend").is_visible()
            assert page.get_by_role("heading", name="ประกาศราคาล่วงหน้า").is_visible()
            assert page.locator("svg.plot .plot-line-scheduled, svg.plot .plot-point-scheduled").count() == 0
            detail_hit = page.locator('svg.plot .plot-hit[tabindex="0"][data-tip]').first
            detail_hit.scroll_into_view_if_needed()
            detail_hit.focus()
            assert page.locator("#tooltip").is_visible()
            assert "$" in page.locator("#tooltip").inner_text()

            # 4. D-04 Events chart: both Day-1 activity breakdown and Delta Lollipop mode.
            page.reload()
            page.wait_for_selector("table", timeout=5000)
            page.locator('nav a[href="#events"]').click()
            page.wait_for_selector("svg.plot-timeline", timeout=5000)
            assert page.locator(".kpi-strip .kpi-cell").count() == 4
            assert page.locator("svg.plot-timeline").is_visible()
            day1_hit = page.locator('svg.plot-timeline .plot-hit[tabindex="0"][data-tip]').first
            day1_hit.scroll_into_view_if_needed()
            day1_hit.focus()
            assert page.locator("#tooltip").is_visible()
            assert len(page.locator("#tooltip").inner_text().strip()) > 3

            # Switch to synthetic price deltas (increase +60%, decrease -25%, scheduled +15%).
            page.evaluate("""() => {
                const sample = db.events[0];
                const baseDate = sample.detected_at.slice(0, 10);
                db.events = [
                    {
                        ...sample,
                        event_id: "ev-inc",
                        event: "increase",
                        detected_at: baseDate + "T03:00:00Z",
                        old_amount_usd: 1.0,
                        new_amount_usd: 1.6,
                        change_pct: 60,
                    },
                    {
                        ...sample,
                        event_id: "ev-dec",
                        event: "decrease",
                        detected_at: baseDate + "T05:00:00Z",
                        old_amount_usd: 2.0,
                        new_amount_usd: 1.5,
                        change_pct: -25,
                    },
                    {
                        ...sample,
                        event_id: "ev-sched",
                        event: "scheduled",
                        detected_at: baseDate + "T07:00:00Z",
                        vendor_effective_date: "2027-02-01",
                        old_amount_usd: 1.5,
                        new_amount_usd: 1.725,
                        change_pct: 15,
                    },
                ];
                render();
            }""")
            assert page.locator("svg.plot-timeline").is_visible()
            assert page.locator("svg.plot-timeline .plot-threshold").count() >= 1
            delta_hits = page.locator('svg.plot-timeline .plot-hit[tabindex="0"][data-tip]')
            assert delta_hits.count() >= 3
            tips = []
            for idx in range(min(delta_hits.count(), 4)):
                hit = delta_hits.nth(idx)
                hit.scroll_into_view_if_needed()
                hit.focus()
                assert page.locator("#tooltip").is_visible()
                tips.append(page.locator("#tooltip").inner_text())
            combined_tips = "\n".join(tips)
            assert "60" in combined_tips and "-25" in combined_tips

            point = delta_hits.first
            day = point.get_attribute("data-day")
            groups = page.locator(f'.price-change-group[data-day="{day}"]')
            point.click()
            assert groups.count() == 1
            assert page.locator(".price-change-group[open]").count() == groups.count()
            assert groups.evaluate_all("(els) => els.every(el => el.open)")
            table = groups.first.get_by_role("table")
            assert table.is_visible()
            assert table.locator("thead th").all_inner_texts()[3:6] == ["ราคาเดิม", "ราคาใหม่", "เปลี่ยนแปลง (%)"]
            assert table.locator("tbody tr").count() >= 2
            prices = table.locator("tbody tr").first.locator(".num").all_inner_texts()
            assert prices[0].startswith("$") and prices[1].startswith("$") and prices[2].endswith("%")
            groups.first.locator("summary").click()
            point.focus()
            point.press("Enter")
            assert groups.first.evaluate("(el) => el.open && el.firstElementChild === document.activeElement")

            # 5. prefers-reduced-motion + light/dark + desktop/mobile zero horizontal overflow.
            page.emulate_media(reduced_motion="reduce")
            theme = page.locator("#theme")
            switch_theme = theme.locator("summary")
            for mode_name, expected_theme in (("ธีมสว่าง", "light"), ("ธีมมืด", "dark")):
                switch_theme.click()
                theme.get_by_role("button", name=mode_name).click()
                assert page.locator("html").get_attribute("data-theme") == expected_theme
                for vp in ({"width": 1400, "height": 920}, {"width": 390, "height": 844}):
                    page.set_viewport_size(vp)
                    for tab in ("home", "models", "events", "changes", "runs"):
                        page.locator(f'nav a[href="#{tab}"]').click()
                        page.wait_for_selector("#view > *", timeout=5000)
                        assert page.evaluate(
                            "() => document.documentElement.scrollWidth <= window.innerWidth"
                        ), f"Overflow on #{tab} in {expected_theme} at {vp}"

            assert not page_errors, page_errors
            assert not console_errors, console_errors
            browser.close()
    finally:
        catalog_gate.set()
        server.should_exit = True
        thread.join(timeout=5)


@pytest.mark.browser
def test_round10_model_page_links_clicks_security_and_csv(tmp_path):
    """10-C, 10-D, 10-E: external model links, evidence separation, CSV, security, perf."""
    from playwright.sync_api import sync_playwright

    configs = {
        slug: {**cfg, "enabled": True}
        for slug, cfg in vendors(include_disabled=True).items()
    }
    run(tmp_path, fixture=True, configs=configs)
    config = uvicorn.Config(
        create_app(tmp_path, True, configs=configs),
        host="127.0.0.1",
        port=0,
        log_level="error",
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        port = server.servers[0].sockets[0].getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel=os.getenv("VMS_BROWSER", "chrome"), headless=True
            )
            context = browser.new_context(viewport={"width": 1400, "height": 920})
            external_hits = []

            def intercept_external(route):
                url = route.request.url
                if url.startswith("https://"):
                    external_hits.append(url)
                    route.fulfill(
                        status=200,
                        content_type="text/html; charset=utf-8",
                        body=f"<!doctype html><html><body><h1>Mock Official</h1><p>{url}</p></body></html>",
                    )
                else:
                    route.continue_()

            context.route("**/*", intercept_external)
            page = context.new_page()
            page_errors = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))

            # Load all tabs and confirm zero outbound network requests before clicking a link.
            for tab in ("home", "models", "events", "changes", "runs"):
                page.goto(f"{base}/vms/#{tab}")
                selector = ".overview-table" if tab == "home" else "table.data-table"
                page.wait_for_selector(selector, timeout=7000)
                assert page.locator('a.ref:not([target="_blank"])').count() == 0
                assert page.locator('a.model-page:not([target="_blank"])').count() == 0
                assert page.locator('a.model-page:not([rel*="noopener"])').count() == 0
            assert external_hits == [], f"Unexpected outbound requests before click: {external_hits}"

            # D-01 shows only the vendor and local detail actions.
            page.goto(f"{base}/vms/#home")
            page.wait_for_selector(".overview-table", timeout=7000)
            page.locator("#query").fill("gpt-4.1")
            official = "https://developers.openai.com/api/docs/models/gpt-4.1"
            link = page.locator(f'.overview-table a.model-page[href="{official}"]')
            link.wait_for()
            row = link.locator("xpath=ancestor::td")
            assert "GPT-4.1" in row.inner_text() and "gpt-4.1" in row.inner_text()
            assert row.locator("a.model-page").count() == 1
            assert row.locator("a.detail").count() == 1
            assert row.locator("a").count() == 2
            for button in row.locator("a").all():
                assert not button.inner_text().strip()
                assert button.locator("svg").count() == 1
                assert button.get_attribute("aria-label")
                assert button.get_attribute("data-tip")
            link.hover()
            assert official in page.locator("#tooltip").inner_text()
            with context.expect_page() as opened:
                link.locator("svg").click()
            tab = opened.value
            tab.wait_for_load_state("domcontentloaded")
            assert tab.url == official
            tab.close()
            assert page.url.endswith("#home")
            page.locator("#query").fill("")
            page.evaluate("""() => {
                const m = db.models.find(item => item.vendor === "google" && item.model_id === "gemini-3-flash-preview");
                m.provenance.display_name = { ...m.provenance.display_name, locator: "Catalog Name Cell" };
                m.provenance.model_id = { ...m.provenance.model_id, locator: "Catalog Endpoint Cell" };
                const ct = {
                    ...m,
                    model_id: "gemini-3.1-pro-preview-customtools",
                    display_name: "Gemini 3.1 Pro Customtools",
                    model_page: {
                        url: "https://aistudio.google.com/docs/models/gemini-3.1-pro-preview#gemini-31-pro-preview-customtools",
                        kind: "section",
                        basis: "detail_section",
                    },
                };
                db.models.push(ct);
                m.replacement_models = { status: "ok", values: ["gemini-omni-1.2-flash"] };
                m.provenance.replacement_models = [
                    { model_id: "gemini-omni-1.2-flash", evidence: m.provenance.model_id }
                ];
                // Inject unsafe model_page entries (10-B client-side guard)
                const bad = [
                    "javascript:alert(1)",
                    "https://aistudio.google.com.invalid/docs/models/x",
                    "https://user:pass@aistudio.google.com/docs/models/x",
                    "https://aistudio.google.com/docs/models/x.md",
                    "https://aistudio.google.com/docs/models/../pricing",
                    "https://aistudio.google.com/docs/models/x#:~:text=abc",
                ];
                for (let i = 0; i < bad.length; i++) {
                    db.models.push({
                        ...m,
                        replacement_models: null,
                        model_id: "unsafe-" + i,
                        display_name: "<img src=x onerror=window.__xss=1>Unsafe " + i,
                        model_page: { url: bad[i], kind: "page", basis: "test" },
                    });
                }
                render();
            }""")
            assert page.evaluate("() => window.__xss") is None
            assert page.locator("tbody img").count() == 0
            for i in range(6):
                unsafe_row = page.locator(".overview-table tbody tr").filter(has_text=f"unsafe-{i}").first
                assert unsafe_row.locator("a.model-page").count() == 0
                assert unsafe_row.locator("a.model-index").count() == 0
                assert "ยังไม่พบหน้าเฉพาะรุ่น" not in unsafe_row.inner_text()

            # Keep evidence on D-03 even when the name and ID have distinct sources.
            flash_row = page.locator(".overview-table tbody tr").filter(has_text="gemini-3-flash-preview").first
            assert flash_row.locator("a.ref, a.raw").count() == 0
            assert flash_row.locator("td:last-child a").count() == 2
            assert flash_row.locator('a.model-page[href="https://aistudio.google.com/docs/models/gemini-omni-flash"]').count() == 1
            assert flash_row.locator("td:last-child a.detail").count() == 1

            # The single icon opens the section with its full #anchor.
            ct_row = page.locator(".overview-table tbody tr").filter(has_text="gemini-3.1-pro-preview-customtools").first
            expected_ct = "https://aistudio.google.com/docs/models/gemini-3.1-pro-preview#gemini-31-pro-preview-customtools"
            with context.expect_page() as pop_info:
                ct_row.locator("a.model-page").first.click()
            pop = pop_info.value
            pop.wait_for_load_state("domcontentloaded")
            assert pop.url == expected_ct
            pop.close()
            assert page.url.endswith("#home")

            # Keyboard Enter on the same model action
            ct_link = ct_row.locator("td:first-child a.model-page")
            ct_row.locator("td:first-child a.detail").focus()
            ct_link.focus()
            assert expected_ct in page.locator("#tooltip").inner_text()
            with context.expect_page() as pop_info:
                page.keyboard.press("Enter")
            pop = pop_info.value
            pop.wait_for_load_state("domcontentloaded")
            assert pop.url == expected_ct
            pop.close()
            assert page.url.endswith("#home")

            # 2. D-02: column hiding preserves a.detail, whitespace click opens D-03, link/icon click stays on #models
            page.goto(f"{base}/vms/#models")
            page.wait_for_selector("table.data-table", timeout=5000)
            page.locator('select[data-filter="vendor"]').select_option("google")
            page.locator('[data-action="columns"]').click()
            page.locator('input[data-col="display_name"]').uncheck()
            omni_row = page.locator("tbody tr").filter(has_text="gemini-omni-1.2-flash").first
            assert omni_row.locator("a.detail").is_visible()
            assert omni_row.locator("td.pin a.model-action").evaluate_all(
                "(buttons) => buttons.length === 3 && new Set(buttons.map(b => b.offsetTop)).size === 1"
            )
            proof_link = omni_row.locator("a.ref-action").first
            expected_proof = proof_link.get_attribute("href")
            with context.expect_page() as pop_info:
                proof_link.click()
            pop_proof = pop_info.value
            pop_proof.wait_for_load_state("domcontentloaded")
            assert pop_proof.url == expected_proof
            pop_proof.close()
            assert page.url.endswith("#models")
            # Clicking model-page link opens exact official URL in new tab, keeps #models
            with context.expect_page() as pop_info:
                omni_row.locator("a.model-page").first.click()
            pop_omni = pop_info.value
            pop_omni.wait_for_load_state("domcontentloaded")
            assert pop_omni.url == "https://aistudio.google.com/docs/models/gemini-omni-flash"
            pop_omni.close()
            assert page.url.endswith("#models")
            # Whitespace click on row opens D-03; back preserves vendor filter
            omni_row.locator("td").nth(1).click()
            page.wait_for_selector(".model-meta-ribbon", timeout=5000)
            assert "#detail/google%2Fgemini-omni-1.2-flash" in page.url
            assert page.locator('#title a.model-page[href="https://aistudio.google.com/docs/models/gemini-omni-flash"]').count() == 1
            assert page.locator('.model-meta-ribbon a.model-page[href="https://aistudio.google.com/docs/models/gemini-omni-flash"]').count() == 1
            for area in ("#title", ".model-meta-ribbon"):
                assert page.locator(f"{area} a.ref-action").count() == 1
                assert page.locator(f"{area} a.raw").count() == 0
            page.locator('#detail-back a[href="#models"]').click()
            page.wait_for_selector("table.data-table", timeout=5000)
            assert page.locator('select[data-filter="vendor"]').input_value() == "google"

            # Re-enable display_name and check CSV equivalence (no ↗ or HTML)
            page.locator('input[data-col="display_name"]').check()
            with page.expect_download() as dl:
                page.locator('[data-action="csv"]').first.click()
            d02_csv = list(csv.DictReader(io.StringIO(dl.value.path().read_bytes().decode("utf-8-sig"))))
            assert len(d02_csv) >= 18
            for row in d02_csv:
                assert "↗" not in row["model_id"] and "↗" not in row["display_name"]
                assert "<a " not in row["model_id"] and "<a " not in row["display_name"]
                assert "<span" not in row["model_id"] and "<span" not in row["display_name"]
                if not row["model_id"].startswith("unsafe-"):
                    assert "<" not in row["model_id"] and "<" not in row["display_name"]
                assert row["source_url"] and row["fetched_at"]

            # 3. D-03: DeepSeek exposes a shared table, not a standalone page.
            page.goto(f"{base}/vms/#detail/deepseek%2Fdeepseek-v4-pro")
            page.wait_for_selector(".model-meta-ribbon", timeout=5000)
            assert page.locator("#title a.model-page").count() == 0
            assert page.locator(".model-meta-ribbon a.model-page").count() == 0
            assert page.locator("#title a.catalog-page").count() == 0
            assert "ยังไม่พบหน้าเฉพาะรุ่น" not in page.locator("#title").inner_text()
            assert page.locator("#title a.model-index").get_attribute("href") == (
                "https://api-docs.deepseek.com/quick_start/pricing#:~:text=deepseek-v4-pro"
            )
            assert page.locator("#title a.ref-action").count() == 1
            assert page.locator("#title a.raw").count() == 0

            # 4. D-03 on a model without page (Perplexity): shows secondary catalog link
            page.goto(f"{base}/vms/#detail/perplexity%2Fopenai%2Fgpt-5.5")
            page.wait_for_selector(".model-meta-ribbon", timeout=5000)
            assert page.locator("#title a.model-page").count() == 0
            assert page.locator("#title a.model-index").get_attribute("href") == (
                "https://docs.perplexity.ai/docs/agent-api/models#:~:text=openai%2Fgpt-5.5"
            )

            # 5. D-04 comparison headers (no links nested inside remove buttons) & D-05 removed model
            page.goto(f"{base}/vms/#events")
            page.wait_for_selector("table.data-table", timeout=5000)
            picker = page.locator('select[data-filter="historyModel"]')
            picker.select_option("google/gemini-3-flash-preview")
            page.wait_for_selector('table[aria-label="ราคาตามวันตรวจ"]', timeout=5000)
            picker.select_option("google/gemini-omni-1.2-flash")
            comp_table = page.locator('table[aria-label="ราคาเทียบรายรอบ"]')
            comp_table.wait_for(state="attached", timeout=5000)
            assert page.locator('button[data-action="remove-history-model"] a').count() == 0
            assert comp_table.locator("thead th a.model-page").count() == 2
            assert comp_table.locator("thead th a.detail").count() == 2
            assert comp_table.locator("thead th a.ref-action").count() == 2

            page.goto(f"{base}/vms/#changes")
            page.wait_for_selector("table.data-table", timeout=5000)
            page.evaluate("""() => {
                const sample = db.changes.find(c => c.vendor === "google");
                db.changes.unshift({
                    ...sample,
                    vendor: "google",
                    model_id: "removed-legacy-model-999",
                    change: "removed_model",
                    field: "model_id",
                    old_value: "removed-legacy-model-999",
                    new_value: null,
                });
                render();
            }""")
            rem_row = page.locator("tbody tr").filter(has_text="removed-legacy-model-999").first
            assert rem_row.locator("a.model-page").count() == 0
            assert rem_row.locator("a.detail").count() == 0
            assert rem_row.locator("a.ref-action").count() == 1

            # 6. Narrow viewport + light/dark themes zero overflow & visible focus
            for mode_name in ("ธีมสว่าง", "ธีมมืด"):
                page.locator("#theme summary").click()
                page.locator("#theme").get_by_role("button", name=mode_name).click()
                page.set_viewport_size({"width": 390, "height": 844})
                for tab in ("home", "models", "events", "changes", "runs"):
                    page.goto(f"{base}/vms/#{tab}")
                    page.wait_for_selector("#view > *", timeout=5000)
                    assert page.evaluate(
                        "() => document.documentElement.scrollWidth <= window.innerWidth"
                    ), f"Horizontal overflow on #{tab} in {mode_name} at 390px"
            page.set_viewport_size({"width": 1400, "height": 920})

            # 7. 10-E Performance: 1,000 models render < 2.0s and 10,000-row CSV < 5.0s
            page.goto(f"{base}/vms/#models")
            page.wait_for_selector("#query", timeout=5000)
            render_ms = page.evaluate("""() => {
                const base = db.models.find(m => m.vendor === "google" && m.model_page);
                db.models = Array.from({length: 1000}, (_, i) => ({
                    ...base,
                    model_id: "perf-model-" + i,
                    display_name: "Perf Model " + i,
                }));
                const t0 = performance.now();
                render();
                return performance.now() - t0;
            }""")
            assert render_ms < 2000, f"D-02 1000-model render took {render_ms:.1f}ms"
            with page.expect_download() as dl:
                csv_ms = page.evaluate("""() => {
                    const t = tables[0];
                    t.rows = Array(10).fill(t.rows).flat();
                    const t0 = performance.now();
                    saveCSV(t);
                    return performance.now() - t0;
                }""")
            assert csv_ms < 5000, f"CSV 10k export took {csv_ms:.1f}ms"
            csv_lines = dl.value.path().read_bytes().decode("utf-8-sig").splitlines()
            assert len(csv_lines) == 10001

            assert not page_errors, page_errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
