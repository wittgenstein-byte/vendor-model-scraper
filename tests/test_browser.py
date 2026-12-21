"""Real browser checks use only loopback and the offline replay."""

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
            page.goto(base)
            page.wait_for_selector("table", timeout=7000)
            theme = page.locator("#theme")
            vendor_filter = page.locator('select[data-filter="vendor"]')
            assert vendor_filter.locator("option").count() == 9
            for slug, status in (
                ("google", "เปิดใช้งาน"),
                ("anthropic", "ปิดการดึงข้อมูล"),
                ("byteplus", "เอกสารอ้างอิงเท่านั้น"),
                ("alibaba", "เอกสารอ้างอิงเท่านั้น"),
            ):
                vendor_filter.select_option(slug)
                assert status in vendor_filter.locator("option:checked").inner_text()
                assert page.locator("#refresh").is_disabled() == (slug != "google")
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
            badge = page.locator(".overview-table .tag").first
            badge_dot = "(el) => getComputedStyle(el, '::before').backgroundColor"
            status_color = badge.evaluate(badge_dot)
            surface_color = "(el) => getComputedStyle(el).backgroundColor"
            surface = page.locator(".overview-table")
            before = page.locator("body").evaluate(surface_color)
            before_panel = surface.locator("tbody td").first.evaluate(surface_color)
            color.fill("#e6abf1")
            assert page.locator("body").evaluate(surface_color) != before
            assert surface.locator("tbody td").first.evaluate(surface_color) != before_panel
            assert badge.evaluate(badge_dot) == status_color
            assert badge.evaluate("(el) => getComputedStyle(el, '::before').width") == "7px"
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
            page.goto(f"{base}/#detail/google%2Fgemini-4-carbon")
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
            page.goto(f"{base}/#detail/%E0%A4%A")
            page.wait_for_selector("#view", timeout=5000)
            assert "ไม่พบโมเดลนี้ในข้อมูลล่าสุด" in page.locator("#view").inner_text()

            # 3. Search input DOM node stays mounted and focused while filtering.
            page.goto(f"{base}/#models")
            page.wait_for_selector("#query", timeout=5000)
            page.evaluate('() => { window.__queryEl = document.querySelector("#query"); }')
            page.locator("#query").click()
            page.keyboard.type("carbon")
            assert page.evaluate(
                "() => window.__queryEl === document.querySelector('#query') && document.activeElement === window.__queryEl"
            )
            assert page.locator("tbody tr").count() == 1
            assert page.evaluate("() => tables[0].rows.length") == 1

            # 4. Refresh button recovers cleanly when POST /run fails on the network.
            page.route("**/run*", lambda route: route.abort())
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
            page.goto(base)
            page.wait_for_selector(".overview-table", timeout=7000)
            directory = page.locator(".provider-directory")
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
                    f"{base}/run?vendor={slug}",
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
            assert page.locator("a.ref").count() > 0
            google_card = directory.locator('[data-vendor="google"]')
            assert "18 รุ่น" in google_card.inner_text()
            assert "สำเร็จล่าสุด" in google_card.inner_text()
            assert google_card.locator('a[href="#changes/google"]').count() == 1
            assert google_card.locator('a[href="#runs/google"]').count() == 1
            # Compare every page to snapshot evidence, including secondary links.
            overview_audit = page.evaluate("""() => {
                const issues = [];
                const models = new Map(db.models.map(m => [m.vendor + "/" + m.model_id, m]));
                const keys = tables[0].rows.map(({cells}) => cells.vendor.value + "/" + cells.model_id.value);
                let i = 0;
                for (let remaining = keys.length; remaining > 0; remaining--) {
                    for (const row of document.querySelectorAll(".overview-table tbody tr")) {
                        const m = models.get(keys[i++]);
                        const refs = [...row.querySelectorAll("a.ref")];
                        const raw = [...row.querySelectorAll("a.raw")];
                        const proofs = m.provenance;
                        const expected = [proofs.model_id, proofs.display_name, proofs.lifecycle];
                        if (m.confirmed_shutdown_date?.status === "ok") expected.push(proofs.confirmed_shutdown_date);
                        else if (m.earliest_shutdown_date?.status === "ok") expected.push(proofs.earliest_shutdown_date);
                        if (m.replacement_models?.status === "ok") {
                            expected.push(...proofs.replacement_models.map(r => r.evidence));
                        }
                        for (const proof of expected.filter(Boolean)) {
                            const idx = refs.findIndex(a => a.href.split("#")[0] === proof.source_url.split("#")[0]
                                && a.rel === "noopener noreferrer" && a.target === "_blank");
                            if (idx < 0 || raw[idx]?.pathname !== "/raw/" + proof.raw_sha256) issues.push(m.model_id);
                            else { refs.splice(idx, 1); raw.splice(idx, 1); }
                        }
                    }
                    const next = document.querySelector('[data-key="next"]');
                    if (!next || next.disabled) break;
                    next.click();
                }
                return [issues, i, db.models.length];
            }""")
            issues, checked, expected = overview_audit
            assert not issues and checked == expected and checked > 50
            with page.expect_download() as overview:
                page.locator('[data-action="csv"]').click()
            rows = list(csv.DictReader(io.StringIO(overview.value.path().read_text("utf-8-sig"))))
            assert len(rows) == expected
            assert all(row["source_url"] and row["fetched_at"] for row in rows)
            assert page.evaluate("""() => {
                const google = db.runs.find(r => r.vendor === "google");
                const openai = db.runs.find(r => r.vendor === "openai");
                return [google.source_errors, google.model_errors, openai.source_errors, openai.model_errors];
            }""") == [18, 0, 0, 2]
            while page.locator('[data-key="prev"]').is_enabled():
                page.locator('[data-key="prev"]').click()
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
            assert "ใช้ข้อมูลเก่า" in google_card.inner_text()
            assert "ยังสรุปการเปลี่ยนแปลงไม่ได้" in google_card.inner_text()
            google_card.get_by_text("ปรับราคา 2 ครั้งใน 30 วัน").click()
            page.wait_for_selector('[data-filter="event"]')
            assert vendor_filter.input_value() == "google"
            assert page.locator('[data-filter="event"]').input_value() == "adjustments"
            assert page.locator("tbody tr").count() == 2
            page.goto(base + "/#home")
            page.wait_for_selector(".overview-table")
            page.evaluate("""() => {
                const google = db.models.find(m => m.vendor === "google");
                const openai = db.models.find(m => m.vendor === "openai");
                const shutdown = (value) => ({status: "ok", precision: "day", value});
                db.vendors.xai.last = null;
                db.runs = db.runs.filter(run => run.vendor !== "xai");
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
            with page.expect_download() as filtered:
                page.locator('[data-action="csv"]').click()
            filtered_rows = list(csv.DictReader(io.StringIO(filtered.value.path().read_text("utf-8-sig"))))
            assert len(filtered_rows) == 1
            assert filtered_rows[0]["vendor"] == "google"
            assert filtered_rows[0]["model_id"] == "shared-id"
            assert filtered_rows[0]["confirmed_shutdown_date"] == "2027-01-01"
            page.locator(".overview-model").click()
            page.locator('#eyebrow a[href="#home"]').click()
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
                page.goto(f"{base}/{hash_path}")
                page.wait_for_selector("table", timeout=5000)
                body = page.locator("body").inner_text()
                assert "perplexity/sonar" in body
                assert "Sonar" in body
                assert "ไม่พบโมเดลนี้ในข้อมูลล่าสุด" not in body
                assert "[object Object]" not in body
                assert page.locator('a.ref:not([target="_blank"])').count() == 0

            # 4. D-03 Detail: DeepSeek (defaults, mode defaults, aliases, schedule, basis_evidence).
            page.goto(f"{base}/#detail/deepseek/deepseek-v4-pro")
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
            assert page.locator(".basis-stack a.raw[target='_blank']").count() >= 1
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
            page.goto(f"{base}/#detail/xai/grok-4.7")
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
            assert page.locator(".basis-stack a.raw[target='_blank']").count() >= 1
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
            reasoning_row = page.locator("tbody tr").filter(has_text="Thinking").first
            reasoning_text = reasoning_row.inner_text()
            assert "ข้อมูลขัดกัน" in reasoning_text
            assert '{"control"' not in reasoning_text
            assert reasoning_row.locator('a.ref[target="_blank"]').count() >= 2
            with page.expect_download() as dl:
                page.locator('[data-action="csv"]').nth(0).click()
            spec_raw = dl.value.path().read_bytes()
            assert spec_raw.startswith(b"\xef\xbb\xbf")
            spec_rows = list(csv.DictReader(io.StringIO(spec_raw.decode("utf-8-sig"))))
            thinking_csv = next(r for r in spec_rows if r["field"] == "Thinking")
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
