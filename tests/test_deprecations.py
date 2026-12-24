"""Gemini shutdown notices through collection, snapshots, history, and dashboard."""

import json
from html import escape

import pytest
from fastapi.testclient import TestClient
from source_bodies import capture_body, source_text

from core.app import database, run
from core.history import cleanup, latest
from core.models import DEPRECATION_FIELDS
from core.sources import ROOT, Document, Replay, Unavailable
from web.app import create_app

capture_documents = True

MID = "gemini-4-carbon"
AT = "2026-12-18T04:12:53.924770Z"


def schedule(*rows, header="Shutdown date"):
    table = (
        "## Gemini models {#gemini-models}\n"
        "<table><thead><tr>"
        f"<th>Model</th><th>Release date</th><th>{header}</th><th>Recommended replacement</th>"
        "</tr></thead><tbody>"
        + "".join(
            f"<tr><td>\x60{mid}\x60</td><td>November 10, 2026</td>"
            f"<td>{date}</td><td>{replacement}</td></tr>"
            for mid, date, replacement in rows
        )
        + "</tbody></table>"
    )
    markdown = "Shutdown dates are the earliest possible dates.\n" + table
    return f"<html><noscript><pre>{escape(markdown)}</pre></noscript></html>"


def confirmation(date, action="will be [shut\n    down](/docs/deprecations) on"):
    return (
        "## December 18, 2026 {#12-18-2026}\n"
        f"*   Deprecation announcement: The \x60{MID}\x60 model {action} {date}.\n"
    )


@pytest.fixture
def run_notice(tmp_path):
    def replay(schedule_page, release_notes=""):
        class Notices(Replay):
            def get(self, source, url, ids=()):
                if source["id"] not in ("deprecations", "release_notes"):
                    return super().get(source, url, ids)
                body = (
                    schedule_page if source["id"] == "deprecations" else release_notes
                )
                if body is None:
                    raise Unavailable("503")
                sha, raw, _ = capture_body(body.encode())
                self.record(
                    {
                        "source": source["id"],
                        "url": url,
                        "status": 200,
                        "sha": sha,
                        "fetched_at": AT,
                    }
                )
                return Document(url, source["method"], raw, AT, sha, ids)

        def factory(config, root, record):
            return Notices(ROOT / "tests/fixtures/google", root, record)

        result = run(tmp_path, fixture=True, factory=factory)["google"]
        assert result["status"] == "success"
        with database(tmp_path) as db:
            models = latest(db, "google")[1]
            changes = [
                item
                for row in db.execute(
                    "SELECT info FROM model_changes WHERE run_id=?", (result["run_id"],)
                )
                if (item := json.loads(row[0]))["field"] in DEPRECATION_FIELDS
            ]
        return models, changes

    return replay


def test_earliest_confirmed_and_replacement_provenance(tmp_path, run_notice):
    notice = schedule(
        (
            MID,
            "May 2027 (not yet confirmed)",
            "\x60gemini-5-pro\x60 or \x60gemini-5-flash\x60",
        ),
        ("gemini-4-neon", "No shutdown date announced", "None"),
    )
    models, _ = run_notice(notice)
    model = models[MID]
    assert model["earliest_shutdown_date"] == {
        "status": "ok",
        "value": "2027-05",
        "precision": "month",
        "raw": "May 2027",
    }
    assert model["confirmed_shutdown_date"]["status"] == "not_published"
    assert (
        "earliest possible" in model["provenance"]["confirmed_shutdown_date"]["excerpt"]
    )
    assert (
        models["gemini-4-neon"]["earliest_shutdown_date"]["status"] == "not_published"
    )
    assert (
        "No shutdown date announced"
        in models["gemini-4-neon"]["provenance"]["earliest_shutdown_date"]["excerpt"]
    )

    models, changes = run_notice(notice, confirmation("May 2027"))
    model = models[MID]
    assert (
        model["confirmed_shutdown_date"]["value"]
        == model["earliest_shutdown_date"]["value"]
    )
    assert [(x["field"], x["change"]) for x in changes] == [
        ("confirmed_shutdown_date", "field_changed")
    ]
    proofs = model["provenance"]
    assert proofs["earliest_shutdown_date"]["source_url"].endswith("/deprecations")
    assert proofs["confirmed_shutdown_date"]["source_url"].endswith("/changelog.md")
    assert model["replacement_models"]["values"] == ["gemini-5-flash", "gemini-5-pro"]
    for item in proofs["replacement_models"]:
        evidence = item["evidence"]
        assert item["model_id"] in evidence["excerpt"]
        assert evidence["excerpt"] in source_text(evidence["raw_sha256"])


def test_routing_and_missing_evidence(run_notice, monkeypatch):
    notice = schedule(
        (MID, "May 2027", "\x60gemini-5-pro\x60"),
        (
            "gemini-4-neon",
            "N/A",
            "This endpoint automatically routes to \x60gemini-5-pro\x60.",
        ),
        ("gemini-3.1-flash-lite", "February 30, 2027", ""),
    )
    from adapters import google

    parse = google.parse

    def tamper(source_id, document):
        rows = parse(source_id, document)
        if source_id == "deprecations":
            for row in rows:
                for _, _, proof in row.get("deprecation", {}).get("earliest_shutdown_date", ()):
                    if proof:
                        proof["excerpt"] = "absent from this document"
        return rows

    monkeypatch.setattr(google, "parse", tamper)
    models, _ = run_notice(notice)
    assert models[MID]["earliest_shutdown_date"]["status"] == "parse_failed"
    assert "earliest_shutdown_date" not in models[MID]["provenance"]
    model = models["gemini-4-neon"]
    assert all(model[field]["status"] != "ok" for field in DEPRECATION_FIELDS)
    assert (
        models["gemini-3.1-flash-lite"]["earliest_shutdown_date"]["status"]
        == "parse_failed"
    )


def test_conflict_and_explicit_revision(run_notice):
    table = schedule(
        (MID, "May 14, 2027", "\x60gemini-5-pro\x60"), header="Confirmed shutdown date"
    )
    models, _ = run_notice(table, confirmation("May 15, 2027"))
    choices = models[MID]["confirmed_shutdown_date"]["choices"]
    assert {c["value"]["value"] for c in choices} == {"2027-05-14", "2027-05-15"}
    assert len({c["evidence"]["source_url"] for c in choices}) == 2

    models, changes = run_notice(
        table, confirmation("May 16, 2027", "shutdown date was rescheduled to")
    )
    assert models[MID]["confirmed_shutdown_date"]["value"] == "2027-05-16"
    assert len(changes) == 1
    assert len(changes[0]["old_evidence"]) == 2


def test_release_notes_applies_a_group_date_to_listed_models(run_notice):
    notice = schedule((MID, "May 2027", ""), ("gemini-4-neon", "May 2027", ""))
    release = (
        "## December 18, 2026 {#12-18-2026}\n"
        "*   The following models will be [shut down](/docs/deprecations) on **May 26, 2027**:\n\n"
        "    *   `gemini-4-carbon`\n"
        "    *   `gemini-4-neon`\n\n"
        "    To migrate, use `gemini-3.1-flash-lite`.\n"
    )
    models, _ = run_notice(notice, release)
    assert models[MID]["confirmed_shutdown_date"]["value"] == "2027-05-26"
    assert models[MID]["replacement_models"]["status"] == "not_published"
    assert models["gemini-4-neon"]["confirmed_shutdown_date"]["value"] == "2027-05-26"
    assert models["gemini-3.1-flash-lite"]["confirmed_shutdown_date"]["status"] != "ok"


def test_outage_recovery_and_repeat_keep_earliest_and_history(tmp_path, run_notice):
    original = schedule((MID, "May 2027", "\x60gemini-5-pro\x60"))
    run_notice(original, confirmation("May 14, 2027"))
    models, changes = run_notice(None, None)
    assert not changes
    assert all(
        models[MID][field]["status"] == "source_unavailable"
        for field in DEPRECATION_FIELDS
    )
    _, changes = run_notice(original, confirmation("May 14, 2027"))
    assert not changes

    update = schedule(
        (MID, "May 16, 2027", "\x60gemini-5-flash\x60"),
        header="Confirmed shutdown date",
    )
    models, changes = run_notice(update)
    assert models[MID]["earliest_shutdown_date"]["value"] == "2027-05"
    assert {x["field"] for x in changes} == {
        "replacement_models",
        "confirmed_shutdown_date",
    }
    date = next(
        change for change in changes if change["field"] == "confirmed_shutdown_date"
    )
    assert date["old_value"]["value"] == "2027-05-14"
    assert date["new_value"]["value"] == "2027-05-16"
    assert date["old_evidence"]["raw_sha256"] != date["new_evidence"]["raw_sha256"]
    _, repeated = run_notice(update)
    assert not repeated

    with database(tmp_path) as db:
        cleanup(db, "2028-01-01T00:00:00+00:00")
    assert "May 14, 2027" in source_text(date["old_evidence"]["raw_sha256"])


@pytest.mark.browser
def test_dashboard_deprecation_links(tmp_path, run_notice):
    import os

    from playwright.sync_api import sync_playwright

    notice = schedule(
        (MID, "May 2027", "\x60gemini-5-pro\x60 or \x60gemini-5-flash\x60")
    )
    run_notice(notice, confirmation("May 14, 2027"))
    run_notice(notice, confirmation("May 16, 2027"))
    with (
        TestClient(create_app(tmp_path, demo=True, schedule=False)) as client,
        sync_playwright() as pw,
    ):
        browser = pw.chromium.launch(
            channel=os.getenv("VMS_BROWSER", "chrome"), headless=True
        )
        page = browser.new_page()

        def serve(route):
            response = client.get(route.request.url)
            route.fulfill(
                status=response.status_code,
                content_type=response.headers["content-type"],
                body=response.content,
            )

        page.route("http://localhost/**", serve)
        page.goto(f"http://localhost/vms/#detail/google%2F{MID}")
        earliest = page.get_by_role("row").filter(has_text="วันที่อาจปิดเร็วที่สุด").first
        confirmed = page.get_by_role("row").filter(has_text="วันปิดที่ยืนยันแล้ว").first
        replacements = page.get_by_role("row").filter(has_text="รุ่นทดแทน").first
        assert (
            earliest.locator("a.ref")
            .get_attribute("href")
            .split("#")[0]
            .endswith("/deprecations")
        )
        assert (
            confirmed.get_by_role("link", name="16 พ.ค. 2027")
            .get_attribute("href")
            .split("#")[0]
            .endswith("/changelog.md")
        )
        assert replacements.locator(".model-plain").all_inner_texts() == [
            "gemini-5-flash",
            "gemini-5-pro",
        ]
        for mid in ("gemini-5-flash", "gemini-5-pro"):
            link = replacements.locator(f'a.ref[aria-label*="{mid}"]')
            assert link.locator("svg").count() == 1
            assert link.get_attribute("href").split("#")[0].endswith("/deprecations")
        assert replacements.locator("a.ref-action").count() == 2
        for raw in (earliest, confirmed, replacements):
            for href in raw.locator("a.ref-action").evaluate_all(
                "(links) => links.map(link => link.getAttribute('href'))"
            ):
                    assert href.startswith("https://aistudio.google.com/")

        page.goto("http://localhost/vms/#changes")
        change = page.get_by_role("row").filter(has_text="วันปิดที่ยืนยันแล้ว").first
        assert change.get_by_role("link", name="14 พ.ค. 2027").is_visible()
        assert change.get_by_role("link", name="16 พ.ค. 2027").is_visible()
        browser.close()
