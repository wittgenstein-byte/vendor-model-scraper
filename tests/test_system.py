import asyncio
import json
from copy import deepcopy
from datetime import datetime
from threading import Event

import httpx
import pytest
import yaml
from source_bodies import capture_body, source_text

import adapters
import web.app
from core.app import Busy, database, due, exclusive, run
from core.history import broken, cleanup, latest, save
from core.models import merge, validate
from core.sources import (
    ROOT,
    SECRET,
    Fetcher,
    Replay,
    Unavailable,
    robots_allow,
    vendors,
)
from web.app import create_app

capture_documents = True


def test_latest_snapshot_keeps_catalog_and_nested_proofs_after_outage(tmp_path):
    stamp = "2026-12-18T00:00:00+00:00"
    catalog, detail = [capture_body(body)[0] for body in (b"catalog", b"detail")]
    model = {
        "provenance": {"display_name": {"raw_sha256": catalog}},
        "context_window": {"choices": [{"evidence": {"raw_sha256": detail}}]},
    }
    with database(tmp_path) as db:
        for rid, status in [("first", "success"), ("second", "source_unavailable")]:
            db.execute(
                "INSERT INTO runs(run_id,vendor,status,started,trigger) VALUES(?,?,?,?,?)",
                (rid, "test", status, stamp, "fixture"),
            )
        db.execute(
            "INSERT INTO snapshots VALUES('first','test','one',?)", (json.dumps(model),)
        )
        cleanup(db, "2029-01-01T00:00:00+00:00")
        run_record, models = latest(db, "test")
        assert run_record["run_id"] == "first"
        assert models == {"one": model}
    assert not (tmp_path / "raw").exists()


def test_disabled_vendors_excluded_from_all_entry_points(tmp_path):
    from fastapi.testclient import TestClient

    enabled = set(vendors())
    with TestClient(create_app(tmp_path, schedule=False)) as client:
        catalog = client.get("/vms/catalog").json()
        for slug in set(catalog["directory"]) - enabled:
            assert catalog["directory"][slug]["mode"] in {"disabled", "reference_only"}
            with pytest.raises(ValueError, match="disabled"):
                run(tmp_path, selected=slug, fixture=True)
            response = client.post(
                f"/vms/run?vendor={slug}",
                headers={"origin": "http://testserver", "x-local-run": "1"},
            )
            assert response.status_code == 404
    assert set(run(tmp_path, fixture=True)) == enabled
    daily = run(tmp_path, fixture=True, automatic=True, clock="00:00")
    assert set(daily) == enabled
    assert not run(tmp_path, fixture=True, automatic=True, clock="00:00")


def test_scope():
    assert set(vendors()) == {
        "google", "openai", "anthropic", "deepseek", "perplexity", "xai"
    }
    for p in (ROOT / "tests/fixtures/google").glob("*.body"):
        assert not SECRET.search(p.read_bytes())
    assert robots_allow(
        "User-agent: *\nDisallow: /docs\nUser-agent: VendorModelScraper\nAllow: /docs",
        "/docs",
    )
    assert not robots_allow(
        "User-agent: *\nDisallow: /docs/*\nAllow: /docs/safe", "/docs/a"
    )
    assert robots_allow(
        "User-agent: *\nDisallow: /docs/*\nAllow: /docs/safe", "/docs/safe"
    )


@pytest.mark.parametrize(
    "case", ["redirect", "403", "robots", "challenge", "retry", "500", "network"]
)
def test_fetcher_policy(case, tmp_path):
    cfg = vendors()["google"]
    source = cfg["sources"][0]
    urls = []
    waits = []

    def respond(req):
        urls.append(str(req.url))
        assert req.headers["user-agent"] == "VendorModelScraper"
        assert "cookie" not in req.headers
        if req.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nDisallow: /docs/"
                if case == "robots"
                else "User-agent: *\nAllow: /",
            )
        if case == "redirect":
            return httpx.Response(
                301, headers={"location": "https://untrusted.invalid/a"}
            )
        if case == "challenge":
            return httpx.Response(200, text="<title>Just a moment</title>")
        if case == "network":
            raise httpx.ConnectError("DNS error")
        if case == "retry":
            if len(urls) < 4:
                return httpx.Response(429, headers={"Set-Cookie": "a=b"})
            return httpx.Response(200, text="OK")
        return httpx.Response(int(case))

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        f = Fetcher(cfg, tmp_path, lambda info: None, client, waits.append)
        with pytest.raises(Unavailable):
            f.get(source, "https://aistudio.google.com/api/models")
        assert not urls
        if case == "retry":
            assert f.get(source, source["url"]).text == "OK"
            assert 1 in waits and 2 in waits
        else:
            with pytest.raises(Unavailable):
                f.get(source, source["url"])
    assert urls[0] == "https://aistudio.google.com/robots.txt"
    assert all(url == source["url"] for url in urls[1:])
    assert len(urls) == {"robots": 1, "retry": 4, "500": 5}.get(case, 2)


def test_provenance(tmp_path):
    cfg = vendors()["google"]
    body = b"Example " + b"AIza" + b"y" * 35
    sha, text, redacted = capture_body(body)
    assert (
        redacted
        and "REDACTED" in text
        and not SECRET.search(source_text(sha).encode())
    )
    url = cfg["sources"][0]["url"]
    good = {
        "source_url": url,
        "raw_sha256": sha,
        "excerpt": "Example",
        "method": "http_markdown",
        "fetched_at": "2026-12-18",
        "locator": "title",
    }
    for bad in (
        None,
        {**good, "source_url": "https://aistudio.google.com.evil.invalid/"},
        {**good, "excerpt": "absent"},
    ):
        item = {
            "model_id": "a",
            "catalog": True,
            "values": {
                "category": "text",
                "display_name": "Example",
                "context_window": {"value": 10000},
            },
            "proof": {
                "category": good,
                "model_id": good,
                "display_name": good,
                "context_window": bad,
            },
        }
        m = merge(
            cfg,
            [item],
            {},
            {(sha, url, "2026-12-18", "http_markdown"): source_text(sha)},
            "2026-12-18",
        )[0]
        assert m["context_window"] == {"status": "parse_failed"}
        assert m["validation"]["result"] == "error"


def test_adapter_broken_keeps_snapshot(tmp_path):
    root = tmp_path / "offline"
    assert run(root, fixture=True)["google"]["status"] == "success"

    class BrokenReplay(Replay):
        def get(self, source, url, ids=()):
            doc = super().get(source, url, ids)
            if source["id"] == "pricing":
                doc.text = "# Price table missing"
            return doc

    def factory(cfg, dest, record):
        return BrokenReplay(ROOT / "tests/fixtures/google", dest, record)

    assert (
        run(root, fixture=True, factory=factory)["google"]["status"] == "adapter_broken"
    )
    with database(root) as db:
        _, ms = latest(db, "google")
        assert "gemini-4-carbon" in ms
        assert not db.execute(
            "SELECT * FROM price_events WHERE event='removed'"
        ).fetchall()
        assert broken(list(ms.values())[:1] * 49, 100)
        assert not broken(list(ms.values())[:1] * 50, 100)


def test_price_history(tmp_path):
    run(tmp_path, fixture=True)
    with database(tmp_path) as db:
        m = latest(db, "google")[1]["gemini-4-carbon"]
        original = deepcopy(m)
        m["prices"] = [next(p for p in m["prices"] if p["component"] == "input")]
        m["model_id"] = "test"
        for i, amount in enumerate(["5", "6", "6", "3", None, "3"]):
            m["prices"][0]["amount_usd"] = amount or "3"
            models = [m] if amount else []
            save(
                db,
                str(i),
                "example-ai",
                models,
                {} if i in (0, 5) else {"test": m},
                f"2026-12-{i + 10}T00:00:00+00:00",
            )
        events = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT info FROM price_events WHERE vendor='example-ai' ORDER BY rowid"
            )
        ]
        assert [e["event"] for e in events] == [
            "added",
            "increase",
            "decrease",
            "removed",
            "restored",
        ]
        assert events[1]["change_pct"] == "20.00"
        assert events[2]["last_seen_old_at"].startswith("2026-12-12")
        assert events[1]["old_evidence"] and events[1]["new_evidence"]
        sha = events[1]["old_evidence"]["raw_sha256"]
        cleanup(db, "2029-01-01T00:00:00+00:00")
        assert source_text(sha)
        assert (
            db.execute(
                "SELECT COUNT(*) FROM price_events WHERE event='scheduled'"
            ).fetchone()[0]
            > 0
        )
        for p in original["prices"]:
            p["amount_usd"] = "99999"
        validate(original, "2026-12-18", [])
        assert original["validation"]["result"] == "error"
        save(db, "bad", "invalid", [original], {}, "2026-12-19T00:00:00+00:00")
        assert not db.execute(
            "SELECT 1 FROM price_events WHERE run_id='bad'"
        ).fetchone()


def test_catchup(tmp_path):
    with database(tmp_path) as db:
        assert not due(db, datetime(2026, 12, 18, 5), "06:00")
        assert due(db, datetime(2026, 12, 18, 6), "06:00")
        db.execute("INSERT INTO auto_runs VALUES('2026-12-16','x')")
        assert due(db, datetime(2026, 12, 18, 5), "06:00")
        db.execute("INSERT INTO auto_runs VALUES('2026-12-18','y')")
        assert not due(db, datetime(2026, 12, 18, 9), "06:00")
    with exclusive(tmp_path), pytest.raises(Busy), exclusive(tmp_path):
        pass


def test_dashboard_manual_run_lock(tmp_path, monkeypatch):
    started, released, finished = Event(), Event(), Event()

    def manual(root, vendor, automatic, clock, *, fixture, configs):
        try:
            assert root == tmp_path and vendor == "google"
            assert not automatic and not fixture and "google" in configs
            started.set()
            assert released.wait(5)
        finally:
            finished.set()

    monkeypatch.setattr(web.app, "run", manual)

    async def check():
        base = "http://127.0.0.1"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(tmp_path, schedule=False)),
            base_url=base,
        ) as client:
            headers = {"origin": base, "x-local-run": "1"}
            assert (
                await client.post("/vms/run?vendor=google", headers=headers)
            ).status_code == 200
            assert started.wait(2)
            assert (
                await client.post("/vms/run?vendor=google", headers=headers)
            ).status_code == 409

    try:
        asyncio.run(check())
    finally:
        released.set()
        assert finished.wait(2)


def test_disabled_configs_stay_out_of_default_registry(tmp_path):
    configs = vendors()
    disabled = {"anthropic", "deepseek", "perplexity", "xai"}
    for slug, cfg in configs.items():
        (tmp_path / f"{slug}.yaml").write_text(
            yaml.safe_dump({**cfg, "enabled": slug not in disabled}), encoding="utf-8"
        )
    assert set(vendors(tmp_path)) == {"google", "openai"}
    assert set(vendors(tmp_path, include_disabled=True)) == set(configs)


def test_isolation_and_extensibility(tmp_path, monkeypatch):
    url = "https://docs.example-ai.invalid/reference.txt"
    fake = {
        "enabled": True,
        "vendor": "example-ai",
        "display_name": "Example AI",
        "official_domains": ["docs.example-ai.invalid"],
        "pricing_scope": {"tier": "standard", "region": None},
        "sources": [
            {
                "id": "reference",
                "url": url,
                "method": "http_markdown",
                "provides": ["model_id", "knowledge_cutoff", "prices"],
                "required": True,
            }
        ],
    }
    sandbox = tmp_path / "extension"
    for folder in ("vendors", "adapters"):
        (sandbox / folder).mkdir(parents=True)
    (sandbox / "vendors/example-ai.yaml").write_text(
        yaml.safe_dump(fake), encoding="utf-8"
    )
    (sandbox / "adapters/example-ai.py").write_text(
        """def parse(source_id, raw_document):
    assert source_id == "reference"
    identity, notice, rates = raw_document.text.splitlines()
    mid, name = identity.split(" | ")
    proof = raw_document.evidence(identity, "Reference / Identity")
    rate = raw_document.evidence(rates, "Reference / Rates")
    return [{
        "model_id": mid, "catalog": True,
        "values": {"display_name": name, "category": "text"},
        "proof": dict.fromkeys(("model_id", "display_name", "category"), proof),
        "reviews": {"knowledge_cutoff": {
            "status": "not_published", "reason": notice,
            "evidence": raw_document.evidence(notice, "Reference / Disclosure"),
        }},
        "prices": [
            {"status": "ok", "component": component, "amount_usd": amount,
             "currency": "USD", "unit": "per_1m_tokens", "service_tier": "standard",
             "region": None, "condition": {}, "evidence": rate}
            for component, amount in zip(("input", "output"), rates.split(" | "))
        ],
    }]
""",
        encoding="utf-8",
    )
    fixture = sandbox / "tests/fixtures/example-ai"
    fixture.mkdir(parents=True)
    body = b"aurora-one | Aurora One\nDate withheld in public reference.\n1 | 2\n"
    (fixture / "reference.txt").write_bytes(body)
    sha, _, _ = capture_body(body)
    (fixture / "manifest.json").write_text(
        json.dumps(
            [
                {
                    "url": url,
                    "utc": "2026-12-18T10:00:00+00:00",
                    "status": 200,
                    "sha256": sha,
                    "file": "reference.txt",
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        adapters, "__path__", [str(sandbox / "adapters"), *adapters.__path__]
    )
    cfgs = vendors(sandbox / "vendors") | vendors()
    assert set(cfgs) == {"example-ai", *vendors()}

    def factory(config, root, record):
        folder = sandbox / "tests/fixtures" / config["vendor"]
        return Replay(
            folder if folder.exists() else ROOT / "tests/fixtures" / config["vendor"], root, record
        )

    run(tmp_path, configs=cfgs, factory=factory)
    with database(tmp_path) as db:
        example = latest(db, "example-ai")[1]["aurora-one"]
        assert example["knowledge_cutoff"] == {"status": "not_published"}
        assert example["cutoff_reason"] == "Date withheld in public reference."
        assert example["cutoff_checks"][0]["source"] == "reference"

    def failure(config, root, record):
        f = factory(config, root, record)
        if config["vendor"] == "example-ai":

            def offline(*args):
                raise Unavailable("DNS")

            f.get = offline
        return f

    result = run(tmp_path, configs=cfgs, factory=failure)
    assert result["example-ai"]["status"] == "source_unavailable"
    assert all(result[slug]["status"] == "success" for slug in vendors())

    async def check_catalog():
        app = create_app(tmp_path, configs=cfgs, schedule=False)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as client:
            data = (await client.get("/vms/catalog")).json()
            assert data["vendors"]["example-ai"]["last"]["status"] == "success"
            spoof = await client.get("/vms/catalog", headers={"Host": "external.invalid"})
            assert spoof.status_code == 400
            assert (await client.post("/vms/run")).status_code == 403
            assert (await client.get("/raw/unknown")).status_code == 404
            assert all(e["event"] != "removed" for e in data["events"])

    asyncio.run(check_catalog())
