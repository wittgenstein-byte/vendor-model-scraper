"""Test-only parsers for invented documents. No production vendor registration."""

import re
from decimal import Decimal

from core.models import normalize_amount, tokens

TIME = "2026-12-21T03:00:00+00:00"
TEXT_ID = r"test[a-z0-9]*(?:[.-][a-z0-9]+)*(?:-\d{6})?"
COUNT = r"(?:\d{1,3}(?:,\d{3})+|\d+)[KM]?"
RANGE = rf"([\[(])({COUNT}),\s*({COUNT})([\])])([KM]?)"


def text(value):
    return (
        re.sub(r"<br\s*/?>", " ", value, flags=re.IGNORECASE)
        .replace(r"\-", "-")
        .strip("` ")
    )


def table_rows(document, *, carry=()):
    """A continuation row inherits identity only within one declared table."""
    headers = ()
    previous = {}
    lines = document.splitlines()
    for index, line in enumerate(lines):
        if not line.strip().startswith("|"):
            headers = ()
            previous = {}
            continue
        content = line.strip().removeprefix("|").removesuffix("|")
        cols = tuple(cell.strip() for cell in content.split("|"))
        if index + 1 < len(lines) and re.fullmatch(r"[|: \t-]+", lines[index + 1]):
            headers = tuple(text(cell).lower() for cell in cols)
            if not all(headers) or len(set(headers)) != len(headers):
                headers = ()
            previous = {}
        elif re.fullmatch(r"[|: \t-]+", line):
            continue
        elif len(cols) == len(headers):
            cells = dict(zip(headers, cols, strict=True))
            for key in carry:
                if key in cells:
                    if cells[key]:
                        previous[key] = cells[key]
                    else:
                        cells[key] = previous.get(key, "")
            yield cells, line
        else:
            previous = {}


def token_limit(raw):
    matched = re.fullmatch(
        rf"({COUNT})(?:\s*(?:tokens|\(includes chain-of-thought\)))?",
        text(raw),
        re.IGNORECASE,
    )
    return tokens(matched[1]) if matched else None


def prompt_range(raw):
    value = text(raw)
    if not value:
        return None
    match = re.fullmatch(RANGE, value, re.IGNORECASE)
    if not match:
        raise ValueError(f"ambiguous prompt range: {raw}")
    left, low, high, right, suffix = match.groups()
    if suffix and any(bound[-1].upper() in "KM" for bound in (low, high)):
        raise ValueError(f"ambiguous prompt scale: {raw}")
    low, high = (tokens(bound + suffix)["value"] for bound in (low, high))
    if low + (left == "(") > high - (right == ")"):
        raise ValueError(f"empty prompt range: {raw}")
    return f"{left}{low},{high}{right}"


def price(doc, *, raw, locator, component, amount, unit, region, tier, condition=None):
    amount, normalized = normalize_amount(Decimal(amount), unit)
    return {
        "component": component,
        "currency": "USD",
        "amount_usd": amount,
        "unit": normalized,
        "raw_unit": unit,
        "raw_value": raw,
        "raw_label": locator,
        "region": region,
        "service_tier": tier,
        "condition": condition or {},
        "status": "ok",
        "evidence": doc.evidence(raw, locator),
    }


def put(row, field, value, proof):
    row.setdefault("values", {})[field] = value
    row.setdefault("proof", {})[field] = proof
