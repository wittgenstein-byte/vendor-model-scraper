"""Shared normalization, evidence checks, and SRS section 9 validation."""

import json
import re
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from itertools import pairwise

from .evidence import evidence_error, requires_price_basis

FIELDS = (
    "context_window",
    "max_input_tokens",
    "max_output_tokens",
    "knowledge_cutoff",
    "reasoning",
)
TOKEN_FIELDS = ("context_window", "max_input_tokens", "max_output_tokens")
SHUTDOWN_FIELDS = ("earliest_shutdown_date", "confirmed_shutdown_date")
DEPRECATION_FIELDS = (*SHUTDOWN_FIELDS, "replacement_models")
META = ("display_name", "category", "aliases", "lifecycle")
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]*")
DATE_FORMATS = {"day": "%Y-%m-%d", "month": "%Y-%m", "year": "%Y"}


def valid_date(value, precision):
    try:
        fmt = DATE_FORMATS[precision]
        return datetime.strptime(value, fmt).strftime(fmt) == value
    except (TypeError, ValueError, KeyError):
        return False


def valid_cutoff_date(item, day):
    value = item.get("value")
    return valid_date(value, item.get("precision")) and "2020" <= value <= day


def merge_cutoff(model, rows, missing, failures, verified, day, issues, configured):
    key = "knowledge_cutoff"
    choices = {}
    invalid = False
    checks = []
    for row in rows:
        review = row.get("reviews", {}).get(key)
        if review:
            proof = review.get("evidence")
            if verified(proof):
                checks.append({**review, "source": row["source"]})
            else:
                invalid = True
            if review["status"] == "invalid":
                invalid = True
                issues.append(review.get("issue", "V-14 ตรวจสอบข้อมูลไม่ได้"))
        value = row.get("values", {}).get(key)
        candidates = row.get("cutoff_candidates")
        if candidates is None:
            candidates = [
                (item, row.get("proof", {}).get(key))
                for item in (value or {}).get("values", [])
            ]
        for item, proof in candidates:
            date_ok = valid_cutoff_date(item, day)
            if not date_ok:
                issues.append("V-08 วันที่ cutoff ไม่ถูกต้อง")
            if verified(proof) and date_ok:
                identity = (item["kind"], item["value"], item["precision"])
                choices.setdefault(
                    identity, {"value": {"values": [item]}, "evidence": proof}
                )
            else:
                invalid = True

    model["cutoff_checks"] = [
        {
            "source": check["source"],
            "url": check["evidence"]["source_url"],
            "sha": check["evidence"]["raw_sha256"],
            "fetched_at": check["evidence"]["fetched_at"],
            "locator": check["evidence"]["locator"],
            "reason": check.get("reason"),
            "evidence": check["evidence"],
        }
        for check in checks
    ]
    if not invalid and choices:
        if len({kind for kind, _, _ in choices}) != len(choices):
            issues.append(f"W {key} ข้อมูลขัดกัน")
            return {"status": "conflict", "choices": list(choices.values())}
        values = [choice["value"]["values"][0] for choice in choices.values()]
        proofs = [choice["evidence"] for choice in choices.values()]
        model["provenance"][key] = proofs[0]
        if len(proofs) > 1:
            model["provenance"]["cutoff_by_kind"] = dict(
                zip((item["kind"] for item in values), proofs, strict=True)
            )
        return {"status": "ok", "values": values}

    reviewed = {check["source"] for check in checks if check["status"] == "checked"}
    unpublished = [
        check
        for check in checks
        if check["status"] == "not_published"
        and set(check.get("requires", ())) <= reviewed
    ]
    if invalid:
        status = "parse_failed"
        reasons = [check["reason"] for check in checks if check["status"] == "invalid"]
    elif key in missing:
        status = "source_unavailable"
        reasons = [
            f"{failure['source']} · {failure['reason']}"
            for failure in failures
            if key in failure["fields"]
        ]
    elif (
        unpublished
        or configured
        or any(key in row.get("unpublished", ()) for row in rows)
    ):
        status = "not_published"
        reasons = [check["reason"] for check in unpublished]
    else:
        status = "parse_failed"
        reasons = [check["reason"] for check in checks if check.get("reason")]
    model["cutoff_reason"] = (
        " · ".join(dict.fromkeys(reasons))
        or {
            "source_unavailable": "เข้าถึงเอกสารที่ต้องใช้ไม่ได้ ตรวจสาเหตุในหน้าสถานะการทำงาน",
            "not_published": "ตรวจแหล่งข้อมูลแล้ว ไม่พบการประกาศสำหรับรุ่นนี้",
            "parse_failed": "ยังยืนยันวันที่หรือหลักฐานจากเอกสารของรุ่นนี้ไม่ได้",
        }[status]
    )
    if status != "not_published":
        issues.append(f"W {key} {status}")
    return {"status": status}


def merge_deprecation(key, rows, missing, verified, provenance):
    choices = {}
    revisions = {}
    unpublished = None
    invalid = False
    for row in rows:
        for candidate in row.get("deprecation", {}).get(key, []):
            status, value, proof = candidate
            if status == "parse_failed":
                invalid = True
                continue
            if status == "not_published":
                if verified(proof):
                    unpublished = proof
                else:
                    invalid = True
                continue
            if key in SHUTDOWN_FIELDS:
                valid = valid_date(value["value"], value["precision"]) and verified(
                    proof
                )
                identity = value["value"]
            else:
                valid = bool(proof) and all(
                    MODEL_ID.fullmatch(item["model_id"])
                    and verified(item["evidence"])
                    and item["model_id"] in item["evidence"]["excerpt"]
                    for item in proof
                )
                identity = tuple(value["values"])
            if valid:
                target = (
                    revisions if row.get("supersedes_deprecation") == key else choices
                )
                target.setdefault(identity, {"value": value, "evidence": proof})
            else:
                invalid = True
    choices = revisions or choices
    if len(choices) > 1:
        return {"status": "conflict", "choices": list(choices.values())}
    if choices and not invalid:
        choice = next(iter(choices.values()))
        provenance[key] = choice["evidence"]
        return {"status": "ok", **choice["value"]}
    if unpublished and not invalid and key not in missing:
        provenance[key] = unpublished
        return {"status": "not_published"}
    if invalid:
        return {"status": "parse_failed"}
    return {"status": "source_unavailable" if key in missing else "parse_failed"}


def comparable_value(value):
    if isinstance(value, dict):
        return {
            k: v
            for k, v in value.items()
            if k != "raw" and not (k == "approximate" and v is False)
        }
    return value


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def tokens(raw, base=None):
    text = raw.strip().replace(",", "").upper()
    if text.endswith(("K", "M")):
        factor = (base or 1000) ** (1 if text[-1] == "K" else 2)
        return {"value": int(Decimal(text[:-1]) * factor), "approximate": base is None}
    return {"value": int(text)}


def normalize_amount(value, unit):
    amount = Decimal(value)
    factor, target = {
        "per_1k_tokens": (1000, "per_1m_tokens"),
        "per_token": (1000000, "per_1m_tokens"),
        "per_1k_calls": (Decimal("0.001"), "per_call"),
    }.get(unit, (1, unit))
    return format(amount * factor, "f"), target


def identity(p):
    return canonical(
        [p.get(k) for k in ("component", "unit", "service_tier", "region", "condition")]
    )


def active(p, day):
    return (
        (p.get("effective_from") or "")
        <= day
        <= (p.get("effective_to") or "9999-12-31")
    )


def percent(old, new):
    if old is None or new is None or not Decimal(old):
        return None
    return format(
        ((Decimal(new) / Decimal(old) - 1) * 100).quantize(Decimal("0.01")), "f"
    )


def prompt_token_bounds(condition):
    """Translate explicit pricing bands into inclusive integer endpoints."""
    if not isinstance(condition, str):
        return None
    if interval := re.fullmatch(r"([\[(])(\d+),(\d+)([\])])", condition):
        left, start, end, right = interval.groups()
        low, high = int(start) + (left == "("), int(end) - (right == ")")
        return (low, high) if low <= high else None
    if bound := re.fullmatch(r"(<=|<|>=|>)(\d+)", condition):
        op, value = bound[1], int(bound[2])
        if op.startswith("<"):
            high = value - (op == "<")
            return (0, high) if high >= 0 else None
        return value + (op == ">"), None
    return None


def validate(model, day, issues):
    def check(ok, code, description):
        if not ok:
            issues.append(f"V-{code:02} {description}")
        return ok

    check(
        MODEL_ID.fullmatch(model["model_id"]),
        10,
        "รูปแบบ model ID",
    )
    context = model["context_window"].get("value")
    if context is not None:
        check(1000 <= context <= 20000000, 7, "context window นอกช่วง")
        limits = [model[f].get("value") for f in FIELDS[1:3]]
        limits.append(model.get("max_output_tokens_default"))
        for field in ("max_input_tokens", "max_output_tokens"):
            limits.extend(model[field].get("by_mode", {}).values())
        check(
            all(n <= context for n in limits if n is not None),
            6,
            "จำนวน token เกิน context",
        )
    for cutoff in model["knowledge_cutoff"].get("values", []):
        if not check(valid_cutoff_date(cutoff, day), 8, "วันที่ cutoff ไม่ถูกต้อง"):
            model["knowledge_cutoff"] = {"status": "parse_failed"}
            model["provenance"].pop("knowledge_cutoff", None)
            model["cutoff_reason"] = "วันที่ไม่ผ่าน V-08"
            break
    reasoning = model["reasoning"]
    if reasoning.get("default") is not None and reasoning.get("control") in (
        "level",
        "effort",
    ):
        check(
            reasoning["default"] in reasoning.get("levels", []),
            9,
            "ค่าเริ่มต้น reasoning ไม่อยู่ในรายการ",
        )
    groups = defaultdict(dict)
    bands = defaultdict(lambda: defaultdict(set))
    schedule = defaultdict(dict)
    for p in model["prices"]:
        if p["status"] != "ok":
            continue
        unit = p["unit"]
        amount = Decimal(p["amount_usd"])
        if not check(p.get("currency") == "USD", 12, "รองรับเฉพาะ USD"):
            p["status"] = "parse_failed"
        if unit == "per_1m_tokens" and not check(
            Decimal("0.001") <= amount <= 1000, 1, "ราคาต่อ 1M token นอกช่วง"
        ):
            p["status"] = "parse_failed"
        if unit == "per_call" and not check(
            Decimal("0.0001") <= amount <= 10, 2, "ราคาต่อครั้งนอกช่วง"
        ):
            p["status"] = "parse_failed"
        if not active(p, day) or p["status"] != "ok":
            continue
        cond = dict(p.get("condition") or {})
        group = (unit, p["service_tier"], p["region"])
        groups[group + (canonical(cond),)][p["component"]] = amount
        prompt = cond.pop("prompt_tokens", None)
        if bounds := prompt_token_bounds(prompt):
            key = group + (p["component"], canonical(cond))
            bands[key][bounds].add(amount)
        elif not prompt and (window := cond.pop("time_window", None)) in {
            "peak",
            "off_peak",
        }:
            key = group + (p["component"], canonical(cond))
            schedule[key][window] = amount
    for group in groups.values():
        if "input" in group:
            if "output" in group:
                check(group["output"] >= group["input"], 3, "output ต่ำกว่า input")
            if "cache_read" in group:
                check(
                    group["cache_read"] < group["input"], 4, "cache read ไม่ต่ำกว่า input"
                )
    for ranges in bands.values():
        ordered = sorted(
            ranges, key=lambda bounds: (bounds[0], bounds[1] is None, bounds[1])
        )
        for lower, upper in pairwise(ordered):
            if (
                lower[1] is not None
                and lower[1] + 1 == upper[0]
                and (len(ranges[lower]) == len(ranges[upper]) == 1)
            ):
                check(
                    next(iter(ranges[upper])) >= next(iter(ranges[lower])),
                    5,
                    f"ราคาขั้นบนต่ำกว่าขั้นปกติ ({lower[1]} → {upper[0]} tokens)",
                )
    for step in schedule.values():
        if "peak" in step and "off_peak" in step:
            check(step["peak"] >= step["off_peak"], 5, "ราคาช่วง peak ต่ำกว่า off-peak")
    if model["category"] == "text":
        missing = {"input", "output"} - {k for g in groups.values() for k in g}
        if missing:
            model["price_reason"] = (
                "ไม่มีราคาที่มีหลักฐาน ใช้ได้กับ ID นี้ ณ วันที่ของรอบ สำหรับ "
                + ", ".join(sorted(missing))
            )
            check(False, 13, model["price_reason"])
        else:
            model.pop("price_reason", None)
    model["prices_status"] = "ok" if model["prices"] else "parse_failed"
    if any(p["status"] != "ok" for p in model["prices"]):
        model["prices_status"] = (
            "conflict"
            if any(p["status"] == "conflict" for p in model["prices"])
            else "parse_failed"
        )
    model["validation"] = {"messages": list(dict.fromkeys(issues))}
    grade(model)


def grade(m):
    messages = m["validation"]["messages"]
    warning = ("V-03", "V-04", "V-05", "V-11", "W ")
    m["validation"]["result"] = (
        "error"
        if any(not x.startswith(warning) for x in messages)
        else "warning"
        if messages
        else "pass"
    )


def merge(config, fragments, failed, root, documents, day, failures=None):
    """Only catalog rows create models. A fragment never gives a parser write access."""
    by_id = defaultdict(list)
    for f in fragments:
        by_id[f["model_id"]].append(f)
    cache = {}
    failures = failures or {}
    result = []
    deprecation_fields = dict.fromkeys(
        key
        for source in config.get("sources", [])
        for key in source["provides"]
        if key in DEPRECATION_FIELDS
    )
    for mid, rows in by_id.items():
        if not any(r.get("catalog") for r in rows):
            continue
        issues = []

        def verified(e, issues=issues):
            error = evidence_error(e, config, root, documents, cache)
            if error:
                issues.append(
                    {
                        "missing_evidence": "V-14 หลักฐานไม่ครบ",
                        "invalid_url": "V-15 URL นอกโดเมน",
                    }.get(error, "V-14 หลักฐานไม่ตรงต้นฉบับ")
                )
            return error is None

        m = {
            "vendor": config["vendor"],
            "model_id": mid,
            "aliases": [],
            "lifecycle": "unknown",
            "provenance": {},
            "prices": [],
        }
        meta = next(r for r in rows if r.get("catalog"))
        if not verified(meta.get("proof", {}).get("model_id")):
            raise ValueError("V-14 invalid model ID provenance")
        m["provenance"]["model_id"] = meta["proof"]["model_id"]
        unavailable = set(failed.get("*", [])) | set(failed.get(mid, []))
        ranked = sorted(rows, key=lambda r: -r.get("rank", 0))
        for key in (*META, *FIELDS):
            if key in FIELDS and m["category"] in ("video", "image"):
                m[key] = {"status": "not_applicable"}
                continue
            if key == "knowledge_cutoff":
                m[key] = merge_cutoff(
                    m,
                    ranked,
                    unavailable,
                    [*failures.get("*", ()), *failures.get(mid, ())],
                    verified,
                    day,
                    issues,
                    key in config.get("not_published", ()),
                )
                continue
            verified_rows = []
            for row in ranked:
                if key not in row.get("values", {}):
                    continue
                value = row["values"][key]
                e = row.get("proof", {}).get(key)
                if verified(e):
                    verified_rows.append({"value": value, "evidence": e})
            if key in TOKEN_FIELDS and any(
                c["value"].get("value") is not None
                and not c["value"].get("approximate")
                for c in verified_rows
            ):
                verified_rows = [
                    c
                    for c in verified_rows
                    if not (
                        c["value"].get("value") is not None
                        and c["value"].get("approximate")
                    )
                ]
            choices = []
            seen_values = []
            for candidate in verified_rows:
                norm = comparable_value(candidate["value"])
                if norm not in seen_values:
                    seen_values.append(norm)
                    choices.append(candidate)
            if choices:
                best = choices[0]
                m["provenance"][key] = best["evidence"]
                if key in META:
                    m[key] = best["value"]
                elif len(choices) > 1:
                    m[key] = {"status": "conflict", "choices": choices}
                    issues.append(f"W {key} ข้อมูลขัดกัน")
                else:
                    m[key] = dict(status="ok", **best["value"])
            elif key in FIELDS:
                status = "parse_failed"
                if key in unavailable:
                    status = "source_unavailable"
                elif key in config.get("not_published", []) or any(
                    key in r.get("unpublished", []) for r in rows
                ):
                    status = "not_published"
                if any(key in r.get("values", {}) for r in rows):
                    status = "parse_failed"
                m[key] = {"status": status}
                if status in ("parse_failed", "source_unavailable"):
                    issues.append(f"W {key} {status}")
            elif key in ("display_name", "category"):
                raise ValueError("V-14 invalid catalog metadata")
        for key in deprecation_fields:
            value = merge_deprecation(key, rows, unavailable, verified, m["provenance"])
            m[key] = value
            if value["status"] == "conflict":
                issues.append(f"W {key} ข้อมูลขัดกัน")
        entries = defaultdict(list)
        for row in rows:
            for p in row.get("prices", []):
                key = identity(p), p.get("effective_from"), p.get("effective_to")
                if not verified(p.get("evidence")) or (
                    requires_price_basis(p) and not verified(p.get("basis_evidence"))
                ):
                    p["status"] = "parse_failed"
                    p.pop("evidence", None)
                    p.pop("amount_usd", None)
                entries[key].append(p)
        for prices in entries.values():
            prices.sort(key=lambda p: -p.get("rank", 0))
            good = [p for p in prices if p["status"] == "ok"]
            best = (good or prices)[0]
            if len({Decimal(p["amount_usd"]) for p in good}) > 1:
                best = {**best, "status": "conflict", "choices": good}
                issues.append("W ราคาขัดกัน")
            m["prices"].append(best)
        out = m["max_output_tokens"]
        if "default" in out:
            m["max_output_tokens_default"] = out["default"]
        if "by_mode" in out:
            m["max_output_tokens_by_mode"] = out["by_mode"]
        for r in ranked:
            if "reasoning_always_on" in r and m["reasoning"]["status"] == "ok":
                always_on, proof = r["reasoning_always_on"]
                if verified(proof):
                    m["reasoning"]["always_on"] = always_on
                    m["provenance"]["reasoning.always_on"] = proof
            if "reasoning_default" in r and m["reasoning"]["status"] == "ok":
                default, proof = r["reasoning_default"]
                if verified(proof) and default in m["reasoning"].get("levels", []):
                    m["reasoning"]["default"] = default
                    m["provenance"]["reasoning.default"] = proof
            if (
                "max_output_default" in r
                and out["status"] == "ok"
                and "default" not in out
            ):
                default, proof = r["max_output_default"]
                if (
                    isinstance(default, int)
                    and not isinstance(default, bool)
                    and default > 0
                    and verified(proof)
                ):
                    out["default"] = default
                    m["max_output_tokens_default"] = default
                    m["provenance"]["max_output_tokens_default"] = proof
            for name, info in r.get("modes", {}).items():
                if out["status"] == "ok" and verified(info["evidence"]):
                    out.setdefault("by_mode", {})[name] = info["value"]
                    m["max_output_tokens_by_mode"] = out["by_mode"]
                    m["provenance"]["max_output_tokens_by_mode." + name] = info[
                        "evidence"
                    ]
        for field in ("max_input_tokens", "max_output_tokens"):
            merge_limit_modes(m, field, ranked, verified, issues)
        validate(m, day, issues)
        result.append(m)
    return result


def merge_limit_modes(model, field, rows, verified, issues):
    """Validate individual mode proofs without substituting them for the default."""
    value = model[field]
    choices = defaultdict(dict)
    for row in rows:
        for mode, info in row.get("limit_modes", {}).get(field, {}).items():
            amount, proof = info.get("value"), info.get("evidence")
            if type(amount) is int and amount > 0 and verified(proof):
                choices[mode].setdefault(amount, proof)
            else:
                issues.append(f"V-14 หลักฐานไม่ครบสำหรับ {field}.{mode}")
    if value["status"] != "ok":
        return
    evidence = model["provenance"]
    for mode, claims in choices.items():
        path = f"{field}_by_mode.{mode}"
        if mode in value.get("by_mode", {}):
            prior = value["by_mode"][mode]
            claims.setdefault(prior, evidence.get(path) or evidence[field])
        if len(claims) > 1:
            issues.append(f"W {field}.{mode} ข้อมูลขัดกัน")
            value.get("by_mode", {}).pop(mode, None)
            evidence.pop(path, None)
            value.setdefault("mode_conflicts", {})[mode] = [
                {"value": amount, "evidence": proof} for amount, proof in claims.items()
            ]
        else:
            ((amount, proof),) = claims.items()
            value.setdefault("by_mode", {})[mode] = amount
            model[f"{field}_by_mode"] = value["by_mode"]
            evidence[path] = proof
