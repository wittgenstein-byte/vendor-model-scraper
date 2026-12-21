import json

import pytest

from core.app import database, run
from core.evidence import evidence_error
from core.sources import Document, archive, vendors
from scripts.acceptance import COLUMNS, REVIEWS, build, csv_read, csv_write, summarize


def test_google_legacy_http_status_and_missing_sources(tmp_path):
    result = run(tmp_path, selected="google", fixture=True)["google"]
    assert result["source_errors"] == 18 and result["model_errors"] == 0
    with database(tmp_path) as db:
        sources = db.execute("SELECT info FROM source_fetches").fetchall()
        failures = [
            json.loads(row[0]) for row in sources if "error" in json.loads(row[0])
        ]
        assert {s["error"] for s in failures} == {"no fixture"}
        assert sum(s["source"] == "detail" for s in failures) == 17
        assert sum(s["source"] == "release_notes" for s in failures) == 1
        db.execute("""UPDATE source_fetches SET info=json_set(info, '$.status', '200')
                      WHERE json_extract(info, '$.status')=200""")
        db.commit()
    folder = tmp_path / "legacy"
    manifest = build(tmp_path, result["run_id"], 9, folder)
    assert manifest["error_counts"] == {"source_errors": 18, "model_errors": 0}
    counts = csv_read(folder / "evidence-counts.csv")
    assert counts and all(row["passed"] == row["expected"] for row in counts)
    with database(tmp_path) as db:
        db.execute("""UPDATE source_fetches SET info=json_set(info, '$.status', '403')
                      WHERE json_extract(info, '$.status')='200'""")
        db.commit()
    rejected = tmp_path / "blocked"
    build(tmp_path, result["run_id"], 9, rejected)
    assert all(
        row["passed"] == "0" for row in csv_read(rejected / "evidence-counts.csv")
    )


def test_repeatable_historical_pack_and_review_validation(tmp_path):
    root = tmp_path / "data"
    folder = tmp_path / "review"
    first = run(root, fixture=True)["google"]["run_id"]
    current = build(root, first, 5005, folder)
    summary = summarize(folder)
    assert summary["AC-08"]["pending"] == 20
    assert summary["AC-08"]["status"] == "pending"
    file = folder / "sample20.csv"
    rows = csv_read(file)
    rows[0].update(
        reviewer="ผู้ตรวจ",
        reviewed_at="2026-12-18T12:00:00+07:00",
        result="different",
        reason="หน้าเปลี่ยน",
    )
    rows[1]["run_id"] = "other-run"
    rows.append(rows[2].copy())
    csv_write(file, (*COLUMNS, *REVIEWS), rows)
    edited = file.read_bytes()
    run(root, fixture=True)
    db_bytes = (root / "catalog.sqlite").read_bytes()
    rebuilt = build(root, first, 5005, tmp_path / "copy")
    assert rebuilt["samples"] == current["samples"]
    assert rebuilt["input_sha256"] == current["input_sha256"]
    assert db_bytes == (root / "catalog.sqlite").read_bytes()
    build(root, first, 5005, folder)
    assert file.read_bytes() == edited
    summary = summarize(folder)
    assert summary["AC-08"]["different"] == 1
    assert summary["AC-08"]["pending"] == 19
    pending = csv_read(folder / "pending.csv")
    assert {r["pending_reason"] for r in pending} >= {
        "duplicate or modified original data",
        "หน้าเปลี่ยน",
    }
    with pytest.raises(ValueError, match=first):
        with database(root) as db:
            db.execute("DELETE FROM snapshots WHERE run_id=?", (first,))
            db.commit()
        build(root, first, 5005, tmp_path / "deleted")


def test_evidence_issues_and_short_samples(tmp_path):
    config = vendors()["google"]
    url = config["sources"][0]["url"]
    sha, body, _ = archive(tmp_path, b"synthetic source")
    doc = Document(url, "http_markdown", body, "2026-12-18T10:00:00Z", sha)
    proof = doc.evidence(body, "Endpoint")
    documents = {(sha, url, doc.at, doc.method)}
    for payload, expected in (
        (proof, None),
        (None, "missing_evidence"),
        ({**proof, "source_url": "https://example.invalid/a"}, "invalid_url"),
        ({**proof, "excerpt": "absent"}, "excerpt_mismatch"),
        ({**proof, "raw_sha256": "a" * 64}, "raw_missing"),
        ({**proof, "fetched_at": "2026-12-19T10:00:00Z"}, "source_mismatch"),
    ):
        assert evidence_error(payload, config, tmp_path, documents, {}) == expected
    (tmp_path / "raw" / (sha + ".gz")).write_bytes(b"damaged gzip")
    assert evidence_error(proof, config, tmp_path, documents, {}) == "raw_invalid"

    with database(tmp_path) as db:
        db.execute(
            "INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?)",
            ("short", "google", doc.at, doc.at, "success", 1, 0, 0, "fixture"),
        )
        model = {
            "model_id": "x",
            "display_name": "=HYPERLINK(1)",
            "category": "text",
            "prices": [],
            "provenance": {},
        }
        db.execute(
            "INSERT INTO snapshots VALUES(?,?,?,?)",
            ("short", "google", "x", json.dumps(model)),
        )
        db.commit()
    folder = tmp_path / "short"
    build(tmp_path, "short", 5005, folder)
    assert summarize(folder)["AC-08"]["errors"] == [
        "Sample population is smaller than 20"
    ]
    row = next(
        r for r in csv_read(folder / "sample3.csv") if r["field"] == "display_name"
    )
    assert row["automatic"] == "missing_evidence"
    assert row["value"].startswith("'=")
