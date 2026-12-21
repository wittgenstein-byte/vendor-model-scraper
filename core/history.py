import json
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

from .models import (
    DEPRECATION_FIELDS,
    FIELDS,
    META,
    active,
    canonical,
    grade,
    identity,
    percent,
)

PUBLISHED = {"ok", "conflict", "not_published"}


def latest(db, vendor):
    row = db.execute(
        "SELECT * FROM runs WHERE vendor=? AND status='success' ORDER BY started DESC, rowid DESC LIMIT 1",
        (vendor,),
    ).fetchone()
    if row is None:
        return None, {}
    return dict(row), {
        r["model_id"]: json.loads(r["model"])
        for r in db.execute(
            "SELECT model_id,model FROM snapshots WHERE run_id=? AND vendor=?",
            (row["run_id"], vendor),
        )
    }


def broken(models, count):
    if not models or len(models) * 2 < count or any(not m["model_id"] for m in models):
        return True
    text = [m for m in models if m["category"] == "text"]
    return bool(
        text
        and not any(
            {"input", "output"}
            <= {p["component"] for p in model["prices"] if p["status"] == "ok"}
            for model in text
        )
    )


def comparable_cutoff(field):
    def values(value):
        return sorted(
            (item["kind"], item["value"], item["precision"])
            for item in value.get("values", ())
        )

    status = field["status"]
    if status == "conflict":
        return status, sorted(values(choice["value"]) for choice in field["choices"])
    return status, values(field)


def cutoff_evidence(model):
    field = model.get("knowledge_cutoff", {})
    if field.get("status") == "conflict":
        return [choice["evidence"] for choice in field["choices"]]
    provenance = model.get("provenance", {})
    if provenance.get("cutoff_by_kind"):
        return [
            {"kind": kind, "evidence": proof}
            for kind, proof in provenance["cutoff_by_kind"].items()
        ]
    return provenance.get("knowledge_cutoff")


def comparable_deprecation(value):
    if not value:
        return None
    if value.get("status") == "conflict":
        return sorted(
            canonical(comparable_deprecation(c["value"])) for c in value["choices"]
        )
    return value.get("value", value.get("values"))


def deprecation_evidence(model, key):
    field = model.get(key) or {}
    if field.get("status") == "conflict":
        return [c["evidence"] for c in field["choices"]]
    return model["provenance"].get(key)


def last_published(db, vendor, mid, key, prior):
    if prior.get(key, {}).get("status") in PUBLISHED:
        return prior
    row = db.execute(
        """SELECT s.model FROM snapshots s JOIN runs r
           ON s.run_id=r.run_id AND s.vendor=r.vendor
           WHERE s.vendor=? AND s.model_id=? AND r.status='success'
             AND json_extract(s.model, ?) IN ('ok', 'conflict', 'not_published')
           ORDER BY r.started DESC, r.rowid DESC LIMIT 1""",
        (vendor, mid, f"$.{key}.status"),
    ).fetchone()
    return json.loads(row[0]) if row else {}


def comparable_mode_limits(value):
    conflicts = value.get("mode_conflicts")
    if not conflicts:
        return value
    return {
        **value,
        "mode_conflicts": {
            mode: sorted(item["value"] for item in choices)
            for mode, choices in conflicts.items()
        },
    }


def save(db, run, vendor, models, previous, at):
    """Caller commits this entire vendor in one transaction."""
    day = at[:10]
    current = {m["model_id"]: m for m in models}

    def change(
        mid,
        kind,
        field,
        old,
        new,
        evidence,
        pct=None,
        old_evidence=None,
        previous_observation=None,
    ):
        data = {
            "run_id": run,
            "vendor": vendor,
            "model_id": mid,
            "change": kind,
            "field": field,
            "old_value": old,
            "new_value": new,
            "change_pct": pct,
            "evidence": evidence,
            "old_evidence": old_evidence or (evidence if new is None else None),
            "new_evidence": evidence if new is not None else None,
            "validation": current.get(mid, previous.get(mid))["validation"]["result"],
        }
        if previous_observation:
            data["previous_observation"] = previous_observation
        db.execute(
            "INSERT INTO model_changes VALUES(?,?,?,?)",
            (run, vendor, mid, canonical(data)),
        )

    for mid in current.keys() | previous.keys():
        model = current.get(mid)
        prior = previous.get(mid)
        if not model or not prior:
            change(
                mid,
                "new_model" if model else "removed_model",
                "model_id",
                mid if prior else None,
                mid if model else None,
                (model or prior)["provenance"]["model_id"],
            )
        else:
            if (
                model.get("earliest_shutdown_date", {}).get("status")
                == "source_unavailable"
                and prior["lifecycle"] in {"deprecated", "retired"}
                and model["lifecycle"] not in {"deprecated", "retired"}
            ):
                model["lifecycle"] = prior["lifecycle"]
                if "lifecycle" in prior["provenance"]:
                    model["provenance"]["lifecycle"] = prior["provenance"]["lifecycle"]
            for field in (*META, *FIELDS):
                if field == "knowledge_cutoff":
                    before, after = prior[field], model[field]
                    if comparable_cutoff(before) == comparable_cutoff(after):
                        continue
                    previous_observation = None
                    if (
                        before["status"] not in PUBLISHED
                        and after["status"] in PUBLISHED
                    ):
                        observed = last_published(db, vendor, mid, field, prior)
                        if observed:
                            previous_observation = {
                                "value": observed[field],
                                "evidence": cutoff_evidence(observed),
                            }
                    change(
                        mid,
                        "field_changed",
                        field,
                        before,
                        after,
                        cutoff_evidence(model),
                        old_evidence=cutoff_evidence(prior),
                        previous_observation=previous_observation,
                    )
                    continue
                before, after = prior[field], model[field]
                if field in ("max_input_tokens", "max_output_tokens"):
                    if comparable_mode_limits(before) == comparable_mode_limits(after):
                        continue
                elif before == after:
                    continue
                change(
                    mid,
                    "lifecycle_changed" if field == "lifecycle" else "field_changed",
                    field,
                    before,
                    after,
                    model["provenance"].get(field),
                    old_evidence=prior["provenance"].get(field),
                )
            for field in DEPRECATION_FIELDS:
                after = model.get(field)
                if not after:
                    continue
                if (
                    field == "earliest_shutdown_date"
                    and after["status"] in {"parse_failed", "not_published"}
                    and model.get("confirmed_shutdown_date", {}).get("status") == "ok"
                    and not deprecation_evidence(model, field)
                ):
                    observed = last_published(db, vendor, mid, field, prior)
                    if observed.get(field, {}).get("status") == "ok":
                        model[field] = observed[field]
                        model["provenance"][field] = deprecation_evidence(
                            observed, field
                        )
                    continue
                if after["status"] not in PUBLISHED:
                    continue
                observed = last_published(db, vendor, mid, field, prior)
                before = observed.get(field)
                if comparable_deprecation(before) != comparable_deprecation(after):
                    change(
                        mid,
                        "field_changed",
                        field,
                        before,
                        after,
                        deprecation_evidence(model, field),
                        old_evidence=deprecation_evidence(observed, field)
                        if observed
                        else None,
                    )

    observations = {
        (r["model_id"], r["price_key"]): r
        for r in db.execute(
            "SELECT * FROM price_observations WHERE vendor=?", (vendor,)
        )
    }
    found = set()
    blocked = set()

    def event(mid, key, kind, old, new, last):
        sample = new or old
        before = old["amount_usd"] if old else None
        after = new["amount_usd"] if new else None
        pct = percent(before, after)
        data = {
            k: sample.get(k)
            for k in ("component", "condition", "service_tier", "unit", "region")
        }
        data.update(
            event_id=uuid.uuid4().hex,
            run_id=run,
            vendor=vendor,
            model_id=mid,
            event=kind,
            detected_at=at,
            old_amount_usd=before,
            new_amount_usd=after,
            change_pct=pct,
            last_seen_old_at=last,
            vendor_effective_date=new.get("effective_from") if new else None,
            old_evidence=old.get("evidence") if old else None,
            new_evidence=new.get("evidence") if new else None,
        )
        for side, price in (("old", old), ("new", new)):
            if price and price.get("basis_evidence"):
                data[f"{side}_basis_evidence"] = price["basis_evidence"]
        db.execute(
            "INSERT INTO price_events VALUES(?,?,?,?,?,?,?,?)",
            (data["event_id"], run, vendor, mid, key, kind, at, canonical(data)),
        )
        if kind != "scheduled":
            if pct and abs(Decimal(pct)) > 50 and mid in current:
                current[mid]["validation"]["messages"].append("V-11 ราคาเปลี่ยนเกิน 50%")
                grade(current[mid])
            change(
                mid,
                "price_changed",
                sample["component"]
                + " / "
                + sample["service_tier"]
                + " "
                + canonical(sample["condition"]),
                before,
                after,
                sample["evidence"],
                pct,
                old.get("evidence") if old else None,
            )

    for mid, m in current.items():
        if m["prices_status"] != "ok" or any(
            x.startswith(("V-01 ", "V-02 ", "V-13 ", "V-12 "))
            for x in m["validation"]["messages"]
        ):
            blocked.add(mid)
            continue
        for p in sorted(m["prices"], key=lambda p: p.get("effective_from") or ""):
            key = identity(p)
            obs = observations.get((mid, key))
            old = json.loads(obs["price"]) if obs else None
            last = obs["last_seen"] if obs else None
            if not active(p, day):
                if (p.get("effective_from") or "") > day:
                    unique = canonical([key, p["effective_from"], p["amount_usd"]])
                    if not db.execute(
                        "SELECT 1 FROM price_events WHERE vendor=? AND model_id=? AND price_key=? AND event='scheduled'",
                        (vendor, mid, unique),
                    ).fetchone():
                        present = next(
                            (
                                q
                                for q in m["prices"]
                                if identity(q) == key and active(q, day)
                            ),
                            None,
                        )
                        event(
                            mid,
                            unique,
                            "scheduled",
                            present or old,
                            p,
                            at if present else last,
                        )
                continue
            if (mid, key) in found:
                continue
            found.add((mid, key))
            if not obs:
                event(mid, key, "added", None, p, None)
            elif obs["removed"]:
                event(mid, key, "restored", old, p, last)
            elif Decimal(old["amount_usd"]) != Decimal(p["amount_usd"]):
                kind = (
                    "increase"
                    if Decimal(p["amount_usd"]) > Decimal(old["amount_usd"])
                    else "decrease"
                )
                event(mid, key, kind, old, p, last)
            db.execute(
                "INSERT OR REPLACE INTO price_observations VALUES(?,?,?,?,?,0)",
                (vendor, mid, key, at, canonical(p)),
            )

    for (mid, key), obs in observations.items():
        if not obs["removed"] and (mid, key) not in found and mid not in blocked:
            event(mid, key, "removed", json.loads(obs["price"]), None, obs["last_seen"])
            db.execute(
                "UPDATE price_observations SET removed=1 WHERE vendor=? AND model_id=? AND price_key=?",
                (vendor, mid, key),
            )
    db.executemany(
        "INSERT INTO snapshots VALUES(?,?,?,?)",
        [(run, vendor, m["model_id"], canonical(m)) for m in models],
    )


def cleanup(db, root, at, snapshot_days=365, raw_days=90):
    dt = datetime.fromisoformat(at)
    cutoff = (dt - timedelta(days=snapshot_days)).isoformat()
    db.execute(
        """DELETE FROM snapshots WHERE (vendor,run_id) IN (
          SELECT vendor,run_id FROM runs WHERE started<?)
        AND run_id != (SELECT run_id FROM runs r WHERE r.vendor=snapshots.vendor
          AND r.status='success' ORDER BY started DESC, rowid DESC LIMIT 1)""",
        (cutoff,),
    )
    keep = set()
    for r in db.execute("SELECT info FROM price_events"):
        row = json.loads(r[0])
        for key in (
            "old_evidence",
            "new_evidence",
            "old_basis_evidence",
            "new_basis_evidence",
        ):
            keep.update(evidence_hashes(row.get(key)))
    for r in db.execute("SELECT price FROM price_observations WHERE removed=0"):
        price = json.loads(r[0])
        keep.update(evidence_hashes(price.get("evidence")))
        keep.update(evidence_hashes(price.get("basis_evidence")))
    for row in db.execute(
        """SELECT info FROM model_changes WHERE json_extract(info, '$.field')
           IN ('knowledge_cutoff','earliest_shutdown_date','confirmed_shutdown_date','replacement_models')"""
    ):
        change = json.loads(row[0])
        keep.update(evidence_hashes(change.get("old_evidence")))
        keep.update(evidence_hashes(change.get("new_evidence")))
        keep.update(
            evidence_hashes(change.get("previous_observation", {}).get("evidence"))
        )
    for row in db.execute(
        """SELECT s.model FROM snapshots s JOIN runs r ON r.run_id=s.run_id AND r.vendor=s.vendor
           WHERE r.run_id=(SELECT run_id FROM runs WHERE vendor=s.vendor AND status='success'
                           ORDER BY started DESC, rowid DESC LIMIT 1)"""
    ):
        model = json.loads(row[0])
        keep.update(evidence_hashes(cutoff_evidence(model)))
        keep.update(check["sha"] for check in model.get("cutoff_checks", ()))
        for field in DEPRECATION_FIELDS:
            keep.update(evidence_hashes(deprecation_evidence(model, field)))
        for name, proof in model.get("provenance", {}).items():
            if name.startswith(
                ("max_input_tokens_by_mode.", "max_output_tokens_by_mode.")
            ):
                keep.update(evidence_hashes(proof))
        for field in ("max_input_tokens", "max_output_tokens"):
            for choices in model.get(field, {}).get("mode_conflicts", {}).values():
                keep.update(evidence_hashes(choices))
        for price in model.get("prices", []):
            for choice in (price, *price.get("choices", [])):
                if choice.get("basis_evidence"):
                    keep.update(evidence_hashes(choice.get("evidence")))
                    keep.update(evidence_hashes(choice["basis_evidence"]))
    expired = (dt - timedelta(days=raw_days)).isoformat()
    for r in db.execute(
        "SELECT sha FROM source_fetches WHERE sha IS NOT NULL GROUP BY sha HAVING max(fetched_at)<?",
        (expired,),
    ):
        sha = r[0]
        if (
            sha not in keep
            and len(sha) == 64
            and all(c in "0123456789abcdef" for c in sha)
        ):
            (root / "raw" / (sha + ".gz")).unlink(missing_ok=True)


def evidence_hashes(evidence):
    if isinstance(evidence, list):
        for item in evidence:
            yield from evidence_hashes(item)
    elif evidence:
        proof = evidence.get("evidence", evidence)
        yield proof["raw_sha256"]
