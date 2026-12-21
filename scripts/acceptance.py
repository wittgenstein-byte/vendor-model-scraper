"""Build and summarize a local acceptance pack for one vendor in a saved run."""

import argparse
import csv
import hashlib
import json
import random
import re
import sqlite3
import subprocess
from collections import Counter, defaultdict
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from core.evidence import PROOF_FIELDS, evidence_error, requires_price_basis
from core.history import error_counts
from core.models import DEPRECATION_FIELDS, FIELDS, canonical
from core.sources import ROOT, SECRET, allowed, read_raw, vendors

DEFAULT_VENDOR = "google"
TARGETS = {
    "google": ("gemini-3-flash-preview", "gemini-3.1-pro-preview-customtools"),
    "openai": (
        "gpt-6-luna",
        "gpt-6.3-astra",
        "gpt-6.2-sol",
        "gpt-image-2",
        "gpt-daybreak-red-latest",
        "gpt-daybreak-blue-latest",
        "gpt-rosalind-research",
    ),
}
REVIEWS = ("reviewer", "reviewed_at", "result", "reason")
FORMS = {"AC-01": "catalog.csv", "AC-02": "sample3.csv", "AC-08": "sample20.csv"}


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def write_json(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n", "utf-8"
    )


def snapshot(root, run_id, vendor=DEFAULT_VENDOR):
    uri = (root / "catalog.sqlite").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        keys = (run_id, vendor)
        run = db.execute(
            "SELECT * FROM runs WHERE run_id=? AND vendor=?", keys
        ).fetchone()
        models = [
            json.loads(row[0])
            for row in db.execute(
                "SELECT model FROM snapshots WHERE run_id=? AND vendor=? ORDER BY model_id",
                keys,
            )
        ]
        if (
            run is None
            or run["status"] != "success"
            or not models
            or len(models) != run["models"]
        ):
            raise ValueError(
                f"Run {run_id}: missing or incomplete successful {vendor} snapshot"
            )
        payloads = {}
        for key, table in (
            ("sources", "source_fetches"),
            ("changes", "model_changes"),
            ("events", "price_events"),
        ):
            payloads[key] = [
                json.loads(row[0])
                for row in db.execute(
                    f"SELECT info FROM {table} WHERE run_id=? AND vendor=? ORDER BY rowid",
                    keys,
                )
            ]
    return dict(run), models, payloads


def claims(model):
    provenance = model["provenance"]
    fields = dict.fromkeys(
        (
            "model_id",
            "display_name",
            "category",
            *FIELDS,
            *DEPRECATION_FIELDS,
            *sorted(provenance),
        )
    )
    for field in fields:
        if field in {"prices", "cutoff_by_kind"}:
            continue
        value = model.get(field)
        if field.startswith("reasoning."):
            value = model.get("reasoning", {}).get(field.split(".", 1)[1])
        if field.startswith(
            ("max_input_tokens_by_mode.", "max_output_tokens_by_mode.")
        ):
            group, mode = field.split(".", 1)
            value = model.get(group, {}).get(mode)
        proof = provenance.get(field)
        status = value.get("status", "") if isinstance(value, dict) else ""
        expected = (
            status in ("ok", "conflict")
            or proof is not None
            or field in {"model_id", "display_name", "category"}
        )
        if status == "conflict":
            for choice in value["choices"]:
                candidate = choice["value"]
                if field == "replacement_models":
                    yield from replacements(
                        field, candidate, choice.get("evidence"), "conflict"
                    )
                else:
                    yield field, "conflict", candidate, choice.get("evidence"), True
        elif (
            field == "knowledge_cutoff" and status == "ok" and len(value["values"]) > 1
        ):
            for item in value["values"]:
                yield (
                    field,
                    "cutoff_kind",
                    item,
                    provenance.get("cutoff_by_kind", {}).get(item["kind"]),
                    True,
                )
        elif field == "replacement_models" and status == "ok":
            yield from replacements(field, value, proof, "replacement")
        elif value is not None or expected:
            yield field, "value", value, proof, expected
    for field in ("max_input_tokens", "max_output_tokens"):
        for mode, choices in model.get(field, {}).get("mode_conflicts", {}).items():
            for choice in choices:
                yield (
                    f"{field}_by_mode.{mode}",
                    "conflict",
                    choice["value"],
                    choice["evidence"],
                    True,
                )
    if "reasoning.default" in provenance:
        yield (
            "reasoning.default",
            "value",
            model["reasoning"]["default"],
            provenance["reasoning.default"],
            True,
        )
    for price in model["prices"]:
        for entry in price.get("choices", [price]):
            value = {
                k: entry.get(k)
                for k in (
                    "component",
                    "unit",
                    "amount_usd",
                    "currency",
                    "service_tier",
                    "region",
                    "condition",
                    "effective_from",
                    "effective_to",
                    "status",
                )
            }
            field = "prices." + entry["component"]
            expected = entry.get("status") == "ok"
            yield field, "price", value, entry.get("evidence"), expected
            if requires_price_basis(entry):
                yield field, "price_basis", value, entry.get("basis_evidence"), True
    for review in model.get("cutoff_checks", []):
        yield (
            "knowledge_cutoff",
            "review",
            {k: review.get(k) for k in ("source", "reason", "locator")},
            review.get("evidence"),
            True,
        )


def replacements(field, value, proof, group):
    indexed = {
        item["model_id"]: item["evidence"]
        for item in (proof or [])
        if isinstance(item, dict)
    }
    for model_id in value["values"]:
        yield field, group, model_id, indexed.get(model_id), True


def literal(value):
    if value is None:
        return ""
    value = value if isinstance(value, str) else canonical(value)
    value = SECRET.sub(b"[REDACTED]", value.encode()).decode()
    if re.match(r"^[\t\r\n]|^[\s]*[=+@-]", value) and not re.fullmatch(
        r"-?\d+(\.\d+)?", value
    ):
        return "'" + value
    return value


def csv_write(path, columns, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(
            file, columns, extrasaction="ignore", quoting=csv.QUOTE_ALL
        )
        writer.writeheader()
        writer.writerows({k: literal(v) for k, v in row.items()} for row in rows)


def csv_read(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames or len(reader.fieldnames) != len(
            set(reader.fieldnames)
        ):
            raise ValueError(f"{path.name}: invalid headers")
        rows = list(reader)
        if any(None in row or None in row.values() for row in rows):
            raise ValueError(f"{path.name}: invalid row")
        return rows


def catalog(root, run, models, sources, config):
    index = next(
        (
            s
            for s in reversed(sources)
            if s["source"] == "models" and s.get("status") == 200
        ),
        None,
    )
    rows = []
    indexed = set()
    by_id = {m["model_id"]: m for m in models}
    if index and allowed(index["url"], config):
        try:
            body = read_raw(root, index["sha"])
        except (OSError, ValueError, EOFError):
            body = ""
        entries = re.findall(
            r"(?m)^- \[([^\]]+)\]\(/api/docs/models/([\w.-]+)\.md\)", body
        )
        entries.extend(
            re.findall(
                r"(?m)^- \[([^\]]+)\]\(/api/docs/pricing#[^)]+\).*?Model ID: `([\w.-]+)`",
                body,
            )
        )
        if config["vendor"] == "anthropic":
            for line in body.splitlines():
                if not line.lstrip().startswith("|") or not re.search(
                    r"\bClaude\b", line
                ):
                    continue
                ids = re.findall(r"`(claude-[\w.-]+)`", line)
                entries.extend((line.strip(), mid) for mid in ids)
                if not ids and not re.search(
                    r"\b(?:API model ID|Model ID)\b", line, re.IGNORECASE
                ):
                    rows.append(
                        {
                            "model_id": "",
                            "automatic": "unparsed_source",
                            "reference": line.strip(),
                            "source_url": index["url"],
                            "raw_sha256": index["sha"],
                            "fetched_at": index["fetched_at"],
                        }
                    )
        for label, model_id in entries:
            state = "review_exclusion"
            if model_id in indexed:
                state = "duplicate_source"
            elif model_id in by_id:
                state = (
                    "present" if by_id[model_id]["category"] == "text" else "non_text"
                )
            indexed.add(model_id)
            rows.append(
                {
                    "model_id": model_id,
                    "automatic": state,
                    "reference": label,
                    "source_url": index["url"],
                    "raw_sha256": index["sha"],
                    "fetched_at": index["fetched_at"],
                }
            )
        for section, text in enumerate(body.split("## Previous models", 1)):
            soup = BeautifulSoup(text, "html.parser")
            for tr in soup.select("tr"):
                cells = tr.find_all(["td", "th"])
                if len(cells) < 2:
                    continue
                label = " ".join(cells[0].stripped_strings)
                for model_id in re.findall(r"`([\w./-]+)`", cells[-1].get_text()):
                    if model_id in indexed:
                        state = "duplicate_source"
                    elif model_id in by_id:
                        state = (
                            "present"
                            if by_id[model_id]["category"] == "text"
                            else "non_text"
                        )
                    else:
                        state = "previous_model" if section else "review_exclusion"
                    indexed.add(model_id)
                    rows.append(
                        {
                            "model_id": model_id,
                            "automatic": state,
                            "reference": label,
                            "source_url": index["url"],
                            "raw_sha256": index["sha"],
                            "fetched_at": index["fetched_at"],
                        }
                    )
    if not indexed:
        rows.append(
            {
                "model_id": "",
                "automatic": "catalog_unavailable",
                "reference": "Catalog raw missing or unreadable",
            }
        )
    for model in models:
        mid = model["model_id"]
        proof = model["provenance"].get("model_id", {})
        if mid not in indexed:
            rows.append(
                dict(
                    model_id=mid,
                    automatic="dashboard_only",
                    reference=proof.get("locator"),
                    **proof,
                )
            )
        for alias in model.get("aliases", []):
            rows.append(
                dict(
                    model_id=mid,
                    automatic="alias",
                    reference=alias,
                    **model["provenance"].get("aliases", {}),
                )
            )
    for number, row in enumerate(rows):
        row["run_id"] = run
        row["item_id"] = digest(
            [run, "catalog", row["model_id"], row["reference"], number]
        )[:24]
        row["field"] = "model_id"
        row["value"] = by_id.get(row["model_id"], {}).get("lifecycle")
    return rows


COLUMNS = (
    "run_id",
    "item_id",
    "model_id",
    "field",
    "kind",
    "value",
    "reference",
    "reason_from_snapshot",
    *PROOF_FIELDS,
    "automatic",
)


def build(root, run_id, seed, out, source_commit="unknown", vendor=DEFAULT_VENDOR):
    config = vendors(include_disabled=True)[vendor]
    run, models, payloads = snapshot(root, run_id, vendor)
    sources = payloads["sources"]
    methods = {s["id"]: s["method"] for s in config["sources"]}
    signatures = {
        (s.get("sha"), s.get("url"), s.get("fetched_at"), methods[s["source"]])
        for s in sources
        if s.get("status") in (200, "200") and s.get("source") in methods
    }
    cache, values, counts = {}, [], defaultdict(Counter)
    for model in models:
        mid = model["model_id"]
        occurrences = Counter()
        for field, kind, value, proof, expected in claims(model):
            key = [run_id, mid, field, kind, value]
            fingerprint = digest(key)
            occurrences[fingerprint] += 1
            error = None
            if expected:
                error = evidence_error(proof, config, root, signatures, cache)
                if not error and not allowed(proof["source_url"], config):
                    error = "outside_source_scope"
                count = counts[field, kind]
                count["expected"] += 1
                count["found"] += bool(proof)
                count["passed"] += not error
            status = value.get("status") if isinstance(value, dict) else None
            auto = (error or "pass") if expected else (status or "unverified")
            data = {k: (proof or {}).get(k) for k in PROOF_FIELDS}
            if data["source_url"] and not allowed(data["source_url"], config):
                data["source_url"] = ""
            values.append(
                dict(
                    run_id=run_id,
                    item_id=digest([fingerprint, occurrences[fingerprint]])[:24],
                    model_id=mid,
                    field=field,
                    kind=kind,
                    value=value,
                    automatic=auto,
                    reason_from_snapshot=model.get("cutoff_reason")
                    if field == "knowledge_cutoff"
                    else "",
                    **data,
                )
            )
    pop3 = [m["model_id"] for m in models if m["category"] == "text"]
    pop20 = [
        v
        for v in values
        if v["kind"] not in {"review", "price_basis"}
        and (
            v["automatic"] == "pass"
            or (v["field"], v["kind"]) in counts
            and v["automatic"]
            in {
                "missing_evidence",
                "invalid_url",
                "raw_missing",
                "raw_invalid",
                "source_mismatch",
                "excerpt_mismatch",
                "outside_source_scope",
            }
        )
    ]
    picked3 = random.Random(seed).sample(pop3, min(3, len(pop3)))
    picked20 = random.Random(seed).sample(pop20, min(20, len(pop20)))
    forms = {
        "AC-01": catalog(root, run_id, models, sources, config),
        "AC-02": [v for mid in picked3 for v in values if v["model_id"] == mid],
        "AC-08": picked20,
    }
    expected_reviews = {
        ac: [{key: literal(row.get(key)) for key in COLUMNS} for row in rows]
        for ac, rows in forms.items()
    }
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=normal"],
        check=False,
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    manifest = {
        "run_id": run_id,
        "vendor": vendor,
        "seed": seed,
        "tool_commit": proc.stdout.strip() or "unknown",
        "tool_working_tree": bool(dirty.stdout),
        "scrape_commit": source_commit,
        "error_counts": error_counts(run, sum("error" in s for s in sources)),
        "input_sha256": digest([run, models, payloads]),
        "raw_status": {
            sha: error or "pass" for sha, (_, error) in sorted(cache.items())
        },
        "populations": {"AC-02": pop3, "AC-08": [v["item_id"] for v in pop20]},
        "samples": {"AC-02": picked3, "AC-08": [v["item_id"] for v in picked20]},
        "review_sha256": digest(expected_reviews),
    }
    for field in ("started", "finished"):
        timestamp = datetime.fromisoformat(run[field])
        manifest[field] = {
            "utc": timestamp.astimezone(UTC).isoformat(),
            "thai": timestamp.astimezone(ZoneInfo("Asia/Bangkok")).isoformat(),
        }
    out.mkdir(parents=True, exist_ok=True)
    existing = out / "manifest.json"
    if existing.exists():
        old = json.loads(existing.read_text("utf-8"))
        keys = (
            "vendor",
            "run_id",
            "seed",
            "input_sha256",
            "review_sha256",
            "raw_status",
        )
        if any(old[k] != manifest[k] for k in keys):
            raise ValueError(
                "Existing pack differs; use a new output folder to preserve reviews"
            )
        return old
    if any(out.iterdir()):
        raise ValueError("Use an empty output folder")
    for ac, rows in forms.items():
        csv_write(out / FORMS[ac], (*COLUMNS, *REVIEWS), rows)
    csv_write(
        out / "targeted.csv",
        (*COLUMNS, *REVIEWS),
        [v for v in values if v["model_id"] in TARGETS.get(vendor, ())],
    )
    csv_write(
        out / "evidence.csv",
        COLUMNS,
        [
            v
            for v in values
            if v["automatic"]
            not in {
                "unverified",
                "not_applicable",
                "source_unavailable",
                "parse_failed",
            }
        ],
    )
    csv_write(
        out / "evidence-counts.csv",
        ("field", "kind", "expected", "found", "passed", "missing", "failed"),
        [
            dict(
                field=field,
                kind=kind,
                **count,
                missing=count["expected"] - count["found"],
                failed=count["found"] - count["passed"],
            )
            for (field, kind), count in sorted(counts.items())
        ],
    )
    write_completeness(out, models)
    write_json(out / "review-original.json", expected_reviews)
    write_json(out / "run.json", {**run, **payloads})
    write_json(out / "manifest.json", manifest)
    return manifest


def write_completeness(out, models):
    totals = defaultdict(Counter)
    gap_rows = []
    for model in models:
        if model["category"] != "text":
            continue
        for field in (*FIELDS, "prices"):
            if field == "prices":
                status = (
                    "missing_pair"
                    if model.get("price_reason")
                    else model.get("prices_status", "missing")
                )
                reason = model.get("price_reason")
            else:
                status = model.get(field, {}).get("status", "missing")
                reason = (
                    model.get("cutoff_reason") if field == "knowledge_cutoff" else None
                )
            totals[field][status] += 1
            if status != "ok":
                gap_rows.append(
                    {
                        "model_id": model["model_id"],
                        "field": field,
                        "status": status,
                        "reason": reason or status,
                    }
                )
    csv_write(
        out / "completeness.csv",
        ("field", "expected", "confirmed", "statuses"),
        [
            {
                "field": field,
                "expected": sum(counts.values()),
                "confirmed": counts["ok"],
                "statuses": dict(counts),
            }
            for field, counts in totals.items()
        ],
    )
    csv_write(
        out / "field-gaps.csv", ("model_id", "field", "status", "reason"), gap_rows
    )


def summarize(out):
    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    originals = json.loads((out / "review-original.json").read_text("utf-8"))
    if digest(originals) != manifest["review_sha256"]:
        raise ValueError(
            "Original review data changed; restore the original acceptance pack"
        )
    summary, pending = {}, []
    for ac, name in FORMS.items():
        reviews = csv_read(out / name)
        wanted = {row["item_id"]: row for row in originals[ac]}
        seen = Counter(row.get("item_id") for row in reviews)
        errors = [f"Unknown item {item}" for item in seen.keys() - wanted.keys()]
        result = Counter()
        for row in reviews:
            item = row.get("item_id")
            if item not in wanted:
                continue
            problem = ""
            outcome = row.get("result", "").strip().lower()
            if seen[item] != 1 or any(row.get(k) != v for k, v in wanted[item].items()):
                problem = "duplicate or modified original data"
            elif outcome in {"pass", "different"}:
                try:
                    reviewed = datetime.fromisoformat(row.get("reviewed_at", ""))
                    valid_time = reviewed.tzinfo is not None
                except ValueError:
                    valid_time = False
                if (
                    not row.get("reviewer", "").strip()
                    or not valid_time
                    or (outcome == "different" and not row.get("reason", "").strip())
                ):
                    problem = (
                        "reviewer, ISO time with offset, or difference reason missing"
                    )
                elif outcome == "pass" and (
                    ac == "AC-08"
                    and row["automatic"] != "pass"
                    or row["automatic"]
                    in {"source_unavailable", "catalog_unavailable", "parse_failed"}
                ):
                    problem = "automatic check requires a new run or evidence"
            else:
                problem = "review pending" if not outcome else "invalid review result"
            if problem or outcome == "different":
                pending.append(
                    {
                        **wanted[item],
                        "criterion": ac,
                        "pending_reason": problem or row["reason"],
                    }
                )
            if not problem:
                result[outcome] += 1
        for item in sorted(wanted.keys() - seen.keys()):
            errors.append(f"Missing item {item}")
            pending.append(
                {**wanted[item], "criterion": ac, "pending_reason": "missing row"}
            )
        minimum = {"AC-02": 3, "AC-08": 20}.get(ac)
        if minimum and len(manifest["samples"][ac]) < minimum:
            errors.append(f"Sample population is smaller than {minimum}")
        left = len(wanted) - result["pass"] - result["different"]
        summary[ac] = {
            "expected": len(wanted),
            "reviewed": result["pass"] + result["different"],
            "different": result["different"],
            "pending": left,
            "errors": errors,
            "status": "pass"
            if wanted and not (left or errors or result["different"])
            else "pending",
        }
    write_json(out / "summary.json", summary)
    csv_write(out / "pending.csv", ("criterion", *COLUMNS, "pending_reason"), pending)
    return summary


def capture(root, out):
    from fastapi.testclient import TestClient
    from playwright.sync_api import sync_playwright

    from web.app import create_app

    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    vendor = manifest["vendor"]
    run, models, payloads = snapshot(root, manifest["run_id"], vendor)
    if digest([run, models, payloads]) != manifest["input_sha256"]:
        raise ValueError("Snapshot differs from the acceptance manifest")
    config = vendors(include_disabled=True)[vendor]
    data = {
        **payloads,
        "models": models,
        "runs": [{**run, **manifest.get("error_counts", {})}],
        "directory": {vendor: {"name": config["display_name"], "mode": "enabled"}},
        "busy": False,
        "demo": False,
        "vendors": {
            vendor: {
                "last": run,
                "name": config["display_name"],
                "scope": config["pricing_scope"],
                "domains": config["official_domains"],
            }
        },
    }
    data["sources"] = [
        dict(s, run_id=run["run_id"], vendor=vendor) for s in payloads["sources"]
    ]
    client = TestClient(create_app(root, schedule=False))
    available = {m["model_id"] for m in models}
    targets = dict.fromkeys([*manifest["samples"]["AC-02"], *TARGETS.get(vendor, ())])
    with (
        sync_playwright() as playwright,
        playwright.chromium.launch(channel="chrome") as browser,
    ):
        page = browser.new_page(viewport={"width": 1440, "height": 960})

        def serve(route):
            request = route.request
            if request.method != "GET" or not request.url.startswith(
                "http://testserver/"
            ):
                route.abort()
                return
            path = request.url.removeprefix("http://testserver")
            if path == "/catalog":
                route.fulfill(json=data)
            else:
                response = client.get(path)
                route.fulfill(
                    status=response.status_code,
                    headers=dict(response.headers),
                    body=response.content,
                )

        page.route("**/*", serve)
        for view, image in (
            ("home", "D-01"),
            ("models", "D-02"),
            ("runs", "D-06"),
            *((f"detail/{vendor}%2F{mid}", mid) for mid in targets if mid in available),
        ):
            # Reload each route so a previous view cannot satisfy the readiness check.
            page.goto("http://testserver/?capture=" + image + "#" + view)
            page.locator("#view tbody").first.wait_for()
            if view.startswith("detail/"):
                page.locator("#view").get_by_text(image, exact=True).first.wait_for()
            if view == "models":
                page.locator("#query").wait_for()
            assert page.evaluate("db.runs[0].run_id") == run["run_id"]
            page.screenshot(path=out / (image + ".png"))
            if view.startswith("detail/"):
                with page.expect_download() as download:
                    page.locator('#view [data-action="csv"]').first.click()
                download.value.save_as(out / (image + "-detail.csv"))
    return {
        "run_id": run["run_id"],
        "captured_models": [mid for mid in targets if mid in available],
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("build")
    prepare.add_argument("run_id")
    prepare.add_argument(
        "--vendor",
        choices=sorted(vendors(include_disabled=True)),
        default=DEFAULT_VENDOR,
    )
    prepare.add_argument("--data", type=Path, default=ROOT / "data")
    prepare.add_argument("--seed", type=int, required=True)
    prepare.add_argument("--scrape-commit", default="unknown")
    prepare.add_argument("--out", type=Path, required=True)
    report = commands.add_parser("summarize")
    report.add_argument("--out", type=Path, required=True)
    images = commands.add_parser("capture")
    images.add_argument("--data", type=Path, default=ROOT / "data")
    images.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    try:
        if args.command == "build":
            result = build(
                args.data,
                args.run_id,
                args.seed,
                args.out,
                args.scrape_commit,
                args.vendor,
            )
        elif args.command == "summarize":
            result = summarize(args.out)
        else:
            result = capture(args.data, args.out)
    except (ValueError, OSError, sqlite3.Error) as exc:
        cli.exit(2, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
