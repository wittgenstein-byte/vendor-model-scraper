"""Alibaba Cloud rule experiments for synthetic HTML and Markdown only."""

import re
from collections import Counter
from datetime import date
from decimal import Decimal
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from . import TEXT_ID, price, prompt_range, put, table_rows, text, token_limit

REGION = "singapore-international"
MODES = {"thinking", "non_thinking"}
LIMITS = {
    "maximum input": "max_input_tokens",
    "max input length": "max_input_tokens",
    "maximum output": "max_output_tokens",
    "max output length": "max_output_tokens",
    "context": "context_window",
}


def catalog_links(catalog, index, host):
    """Return index links for unique catalog slugs, without crawling the index."""
    entries = {
        mid: mid.replace(".", "-")
        for cells, _ in table_rows(catalog.text)
        if re.fullmatch(TEXT_ID, mid := text(cells.get("model id", "")))
    }
    wanted = Counter(entries.values())
    matches = re.findall(r"\]\((https://[^\s)]+)\)", index.text)
    urls = {
        part.path: url
        for url in matches
        if (part := urlsplit(url)).scheme == "https"
        and part.netloc == host
        and not part.query
        and not part.fragment
    }
    return {
        mid: urls[route]
        for mid, slug in entries.items()
        if wanted[slug] == 1 and (route := f"/models/{slug}.md") in urls
    }


def detail(doc, model_id):
    ids = re.findall(r"(?m)^Model ID: `([^\n`]+)`\s*$", doc.text)
    if ids != [model_id]:
        return None
    row = {"model_id": model_id, "rank": 10}
    for cells, line in table_rows(doc.text):
        field = LIMITS.get(text(cells.get("limit", "")).lower())
        mode = text(cells.get("mode", "")).lower()
        value = token_limit(cells.get("value", ""))
        if not field or not value:
            continue
        proof = doc.evidence(line, f"{model_id} / {field} / {mode}")
        if mode == "default":
            put(row, field, value, proof)
        elif mode in MODES and field != "context_window":
            if field not in row.get("values", {}):
                put(row, field, {}, proof)
            row.setdefault("limit_modes", {}).setdefault(field, {})[mode] = {
                **value,
                "evidence": proof,
            }
    return row


def reasoning(control_doc, effort_doc, model_id):
    choices = [
        (cells, line)
        for cells, line in table_rows(control_doc.text)
        if text(cells.get("model id", "")) == model_id
        and text(cells.get("thinking", "")) == "toggle"
    ]
    if len(choices) != 1:
        return None
    row = {"model_id": model_id}
    _, line = choices[0]
    put(
        row,
        "thinking",
        {"supported": True, "control": "toggle"},
        control_doc.evidence(line, f"{model_id} / thinking toggle"),
    )
    effort = [
        (cells, raw)
        for cells, raw in table_rows(effort_doc.text)
        if text(cells.get("model id", "")) == model_id
    ]
    if len(effort) == 1:
        cells, raw = effort[0]
        levels = [
            item.strip()
            for item in text(cells.get("levels", "")).split(",")
            if item.strip()
        ]
        if levels:
            put(
                row,
                "reasoning",
                {
                    "supported": True,
                    "control": "effort",
                    "levels": levels,
                    "default": text(cells.get("default", "")) or None,
                },
                effort_doc.evidence(raw, f"{model_id} / effort"),
            )
    return row


def expanded_rows(table):
    """Expand row spans for one table, dropping structurally ambiguous rows."""
    pending = {}
    headers = ()
    for line in re.findall(r"(?is)<tr\b[^>]*>.*?</tr>", table):
        cells = BeautifulSoup(line, "html.parser").find_all(["td", "th"])
        if cells and all(cell.name == "th" for cell in cells):
            headers = tuple(cell.get_text(strip=True).lower() for cell in cells)
            if not all(headers) or len(set(headers)) != len(headers):
                headers = ()
            pending = {}
            continue
        values = []
        iterator = iter(cells)
        for index in range(len(headers)):
            if index in pending:
                value, remaining = pending[index]
                if remaining == 1:
                    pending.pop(index)
                else:
                    pending[index] = (value, remaining - 1)
                values.append(value)
                continue
            cell = next(iterator, None)
            if cell is None or cell.get("colspan", "1") != "1":
                break
            value = cell.get_text(strip=True)
            rowspan = cell.get("rowspan", "1")
            if not rowspan.isdigit() or not int(rowspan):
                break
            if int(rowspan) > 1:
                pending[index] = (value, int(rowspan) - 1)
            values.append(value)
        if len(values) != len(headers) or next(iterator, None) is not None:
            pending = {}
            continue
        if values:
            yield dict(zip(headers, values, strict=True)), line


def pricing(doc):
    for match in re.finditer(r"(?is)<section\b([^>]*)>(.*?)</section>", doc.text):
        scope, body = match.groups()
        tag = BeautifulSoup("<section" + scope + "></section>", "html.parser").section
        if (tag.get("data-region"), tag.get("data-scope")) != (
            "Singapore",
            "International",
        ):
            continue
        for table in re.findall(r"(?is)<table\b[^>]*>.*?</table>", body):
            for cells, line in expanded_rows(table):
                yield from rates(cells, line, doc)


def rates(cells, line, doc):
    mid = cells.get("model id", "")
    component = cells.get("component")
    tier = cells.get("tier", "").lower()
    raw = cells.get("price", "")
    if (
        not re.fullmatch(TEXT_ID, mid)
        or component not in {"input", "output"}
        or not tier
    ):
        return
    try:
        span = prompt_range(cells.get("prompt tokens", ""))
    except ValueError:
        return
    mode = cells.get("mode", "")
    if mode and mode not in MODES:
        return
    condition = {}
    if span:
        condition["prompt_tokens"] = span
    if mode:
        condition["mode"] = mode
    args = {
        "raw": line,
        "locator": f"{mid} / {REGION} / {component}",
        "component": component,
        "region": REGION,
        "tier": tier,
        "unit": "per_1m_tokens",
        "condition": condition,
    }
    regular = re.fullmatch(r"USD (\d+(?:\.\d+)?)", raw)
    promotion = re.fullmatch(
        r"Original USD (\d+(?:\.\d+)?) \(limited-time (\d+(?:\.\d+)?)% discount\)", raw
    )
    if not regular and not promotion:
        return
    base = (regular or promotion)[1]
    yield mid, price(doc, amount=base, **args)
    if promotion and 0 < (percent := Decimal(promotion[2])) < 100:
        start, end = (cells.get(key) or None for key in ("starts", "ends"))
        try:
            if (
                start
                and date.fromisoformat(start).isoformat() != start
                or end
                and date.fromisoformat(end).isoformat() != end
                or start
                and end
                and start > end
            ):
                return
        except ValueError:
            return
        discounted = Decimal(base) * (Decimal(100) - percent) / Decimal(100)
        args["condition"] = {**condition, "promotion": "limited_time"}
        yield (
            mid,
            {
                **price(doc, amount=discounted, **args),
                "effective_from": start,
                "effective_to": end,
            },
        )


def cached_rate(doc, *, mid, raw, component, ttl, region, tier, condition, candidates):
    match = re.fullmatch(r"(\d+(?:\.\d+)?)%", raw)
    if not match or component not in {"cache_write", "cache_read"}:
        raise ValueError("Cache update requires a positive percentage declaration")
    if component == "cache_write" and ttl not in {"5m", "1h"}:
        raise ValueError("Cache write requires a supported TTL")
    if component == "cache_read" and ttl is not None:
        raise ValueError("Cache hit has no write TTL")
    if Decimal(match[1]) <= 0:
        raise ValueError("Cache update requires a positive percentage declaration")
    inputs = [
        p
        for model, p in candidates
        if model == mid
        and p.get("component") == "input"
        and p.get("status") == "ok"
        and p.get("unit") == "per_1m_tokens"
        and p.get("currency") == "USD"
        and p.get("region") == region
        and p.get("service_tier") == tier
        and p.get("condition") == condition
        and p.get("evidence")
        and not p.get("effective_from")
        and not p.get("effective_to")
    ]
    cache_condition = {
        **condition,
        **({"cache_ttl": ttl} if component == "cache_write" else {}),
    }
    label = f"Write {ttl}" if component == "cache_write" else "Hit"
    declarations = [
        item.strip()
        for item in re.split(r"[;\n]", doc.text)
        if item.strip().startswith(label + " ")
    ]
    expected = f"{label} {raw}"
    locator = f"{mid} / {label}"
    if declarations != [expected] or len(inputs) != 1:
        return {
            "status": "parse_failed",
            "component": component,
            "condition": cache_condition,
            "unit": "per_1m_tokens",
            "service_tier": tier,
            "region": region,
            "raw_value": raw,
            "evidence": doc.evidence(doc.text, locator),
            "error": (
                "Missing or ambiguous cache percentage"
                if declarations != [expected]
                else "Missing or ambiguous input basis"
            ),
        }
    base = inputs[0]
    amount = Decimal(base["amount_usd"]) * Decimal(match[1]) / Decimal(100)
    return {
        **price(
            doc,
            raw=expected,
            locator=locator,
            component=component,
            amount=amount,
            unit="per_1m_tokens",
            region=region,
            tier=tier,
            condition=cache_condition,
        ),
        "raw_value": raw,
        "basis_evidence": base["evidence"],
    }
