"""Pure parsers for public OpenAI model, pricing and lifecycle documentation."""

import re
from datetime import datetime
from decimal import Decimal

from bs4 import BeautifulSoup

from core.models import normalize_amount, tokens

MODEL_LINK = re.compile(r"^- \[([^\]]+)\]\(/api/docs/models/([\w.-]+)\.md\)")
INLINE_ID = re.compile(
    r"^- \[([^\]]+)\]\(/api/docs/pricing#[^)]+\).*?Model ID: `([\w.-]+)`"
)
EFFORT = r"none|minimal|low|medium|high|xhigh|max"
LIMITS = {
    "context_window": r"- ([\d,]+) context window",
    "max_input_tokens": r"- Maximum input tokens: ([\d,]+)",
    "max_output_tokens": r"- ([\d,]+) max output tokens",
}


def fragment(mid):
    return {"model_id": mid, "values": {}, "proof": {}}


def put(row, key, value, evidence):
    row["values"][key] = value
    row["proof"][key] = evidence


def catalog(doc):
    section = ""
    seen = set()
    for line in doc.text.splitlines():
        if line.startswith("## "):
            section = line[3:]
        link = MODEL_LINK.match(line) or INLINE_ID.match(line)
        if not link or "Shut down." in line:
            continue
        name, mid = link.groups()
        if mid in seen or section in {
            "Open-weight models",
            "Embedding models",
            "Realtime & audio",
        }:
            continue
        if re.search(
            r"(?:^|-)(?:audio|live|realtime|transcribe|tts|whisper|moderation)(?:-|$)",
            mid,
        ):
            continue
        category = (
            "image" if "image" in mid else "video" if mid.startswith("sora") else "text"
        )
        row = fragment(mid)
        row["catalog"] = True
        proof = doc.evidence(line, f"{section} / {mid}")
        row["proof"]["model_id"] = proof
        put(row, "display_name", name, proof)
        put(row, "category", category, proof)
        if "Deprecated." in line or section == "Deprecated models":
            put(row, "lifecycle", "deprecated", proof)
        elif "preview" in mid:
            put(row, "lifecycle", "preview", proof)
        if category == "text" and link.re is MODEL_LINK:
            row["links"] = [("detail", mid)]
        seen.add(mid)
        yield row


def date_value(raw):
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%Y-%m-%d"):
        try:
            value = datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
        return {"value": value, "precision": "day", "raw": raw}


def effort(row, doc):
    intro, _, details = doc.text.partition("## Model details")
    for paragraph in intro.split("\n\n"):
        match = re.search(
            r"(?:reasoning[._ ]effort\x60? supports|supports reasoning\.effort|"
            r"for a fixed \[reasoning effort\]\([^)]+\), choose|supports (?=\x60low\x60))"
            r"[^.]{0,185}",
            paragraph,
            re.IGNORECASE,
        )
        if not match:
            continue
        raw = match[0]
        levels = list(dict.fromkeys(re.findall(rf"\b({EFFORT})\b", raw)))
        if levels:
            default = re.search(rf"\b({EFFORT})\x60? \(default\)", raw)
            put(
                row,
                "reasoning",
                {
                    "control": "effort",
                    "supported": True,
                    "levels": levels,
                    "default": default[1] if default else None,
                    "raw": raw,
                },
                doc.evidence(raw, "Reasoning effort"),
            )
            return
    negative = re.search(
        r"without a reasoning step|non-reasoning model", intro, re.IGNORECASE
    )
    if negative:
        put(
            row,
            "reasoning",
            {
                "control": "none",
                "supported": False,
                "levels": [],
                "default": None,
                "raw": negative[0],
            },
            doc.evidence(negative[0], "Reasoning"),
        )
        return
    # A capability bullet alone does not identify the API controls or default.
    section = details.split("\n## ", 1)[0]
    support = re.search(r"(?m)^- Reasoning token support[ \t]*$", section)
    if support:
        put(
            row,
            "reasoning",
            {
                "supported": True,
                "control": None,
                "levels": [],
                "default": None,
                "raw": support[0],
            },
            doc.evidence(support[0], "Model details / Reasoning token support"),
        )


def detail(doc):
    match = re.search(r"(?m)^Model ID: \x60([\w.-]+)\x60", doc.text)
    if not match or match[1] not in doc.model_ids:
        return
    row = fragment(match[1])
    for key, pattern in LIMITS.items():
        found = re.search(
            "^" + pattern + r"\s*$", doc.text, re.MULTILINE | re.IGNORECASE
        )
        if found:
            put(
                row,
                key,
                tokens(found[1]),
                doc.evidence(found[0], "Model details / " + key),
            )
    cutoff = re.search(r"(?m)^- ([A-Za-z]+ \d{1,2}, \d{4}) knowledge cutoff", doc.text)
    if cutoff and (value := date_value(cutoff[1])):
        put(
            row,
            "knowledge_cutoff",
            {"values": [dict(value, kind="training")]},
            doc.evidence(cutoff[0], "Model details / Knowledge cutoff"),
        )
    effort(row, doc)
    tools = re.search(r"(?ms)^## Supported tools\s+(.*?)(?=^## |\Z)", doc.text)
    if tools:
        row["tools"] = {
            m[1]: doc.evidence(m[0], "Supported tools")
            for m in re.finditer(r"(?m)^- (\w+)$", tools[1])
        }
    yield row


def price(doc, line, label, amount, tier, condition, component, unit="per_1m_tokens"):
    value, normalized = normalize_amount(amount, unit)
    return {
        "component": component,
        "unit": normalized,
        "amount_usd": value,
        "currency": "USD",
        "condition": {"billing_tier": "paid", **condition},
        "raw_label": label,
        "raw_value": "$" + amount,
        "raw_unit": unit,
        "service_tier": tier,
        "region": None,
        "status": "ok",
        "effective_from": None,
        "effective_to": None,
        "evidence": doc.evidence(line, f"{tier} / {label}"),
    }


def tool_rates(doc, line, cells):
    name = {"Web search (incl. images)": "web_search", "Tool call": "file_search"}.get(
        cells[1]
    )
    rate = re.search(r"\$([\d.]+) / 1k calls", cells[-1])
    if name and rate:
        yield price(
            doc,
            line,
            cells[0],
            rate[1],
            "standard",
            {"tool": name},
            "tool_call",
            "per_1k_calls",
        )
    if cells[0] == "Containers" and "20-minute session" in line:
        for size, amount in re.findall(r"(\d+) GB \$([\d.]+)", line):
            yield price(
                doc,
                line,
                cells[1],
                amount,
                "standard",
                {"tool": "container", "size_gb": int(size), "session_minutes": 20},
                "tool_call",
                "per_session",
            )


def rates(doc, line, labels, cells, tier, threshold):
    mid = cells[labels.index("Model")]
    long_rate = "(long context)" in mid
    variable = long_rate or "(short context)" in mid
    mid = mid.split(" (")[0].strip("\x60")
    if not re.fullmatch(r"[\w.-]+", mid):
        return
    modality = cells[labels.index("Modality")] if "Modality" in labels else None
    row = fragment(mid)
    row["prices"] = []
    for label, cell in zip(labels, cells, strict=True):
        if not re.fullmatch(r"\$\d+(?:\.\d+)?", cell):
            continue
        name = label.lower()
        condition = {}
        if name.startswith(("long context ", "short context ")) or variable:
            if not threshold:
                continue
            operator = ">" if long_rate or name.startswith("long ") else "<="
            condition["prompt_tokens"] = operator + threshold
            name = re.sub(r"^(short|long) context ", "", name)
        if name in ("30m write", "12h write"):
            component = "cache_write"
            condition["cache_ttl"] = name.split()[0]
        elif name in ("input", "output", "cached input"):
            component = "cache_read" if name == "cached input" else name
        else:
            continue
        if modality:
            condition["modality"] = modality.lower()
            if modality == "Image" and component != "cache_read":
                component = "image_" + component
        item = price(doc, line, label, cell[1:], tier, condition, component)
        row["prices"].append(item)
    if row["prices"]:
        yield row


def pricing(doc):
    section, tier, labels = "", "standard", []
    threshold = re.search(r"up to ([\d,]+) input tokens", doc.text)
    boundary = threshold[1].replace(",", "") if threshold else None
    for line in doc.text.splitlines():
        anchor = re.match(r'<a id="([\w-]+)"', line.strip())
        if anchor and anchor[1] != "background-completion-windows":
            section = anchor[1]
            labels = []
        if line.strip() in {
            "Standard",
            "Fast",
            "Ultrafast",
            "Batch",
            "#### Batch",
            "#### Flex",
        }:
            tier = line.split()[-1].lower()
        if not line.startswith("|"):
            continue
        cells = [s.strip() for s in line.strip("|").split("|")]
        if section == "built-in-tools" and len(cells) == 3:
            for rate in tool_rates(doc, line, cells):
                yield {"model_id": "", "tool_rate": rate}
        if section not in (
            "text-tokens",
            "image-generation",
            "image-tokens",
            "specialized-models",
        ):
            continue
        if "Model" in cells:
            labels = cells
        elif labels and len(cells) == len(labels):
            yield from rates(doc, line, labels, cells, tier, boundary)
    yield from background_windows(doc)
    yield from endpoint_premiums(doc)
    yield from future_rates(doc, boundary)


def background_windows(doc):
    """Only explicitly named models qualify for completion-window discounts."""
    pattern = re.compile(
        r"^For (GPT[^\n]+?), model token rates for \[eligible background requests\]"
        r"\([^)]+\) are (\d+)% below Standard for the (\d+)[‑-]hour completion window "
        r"and (\d+)% below Standard for the (\d+)[‑-]hour completion window\.$",
        re.MULTILINE,
    )
    for match in pattern.finditer(doc.text):
        names = match[1].replace("‑", "-").replace(", and ", ", ").split(", ")
        windows = [(int(match[3]), int(match[2])), (int(match[5]), int(match[4]))]
        if windows[0][0] == windows[1][0] or not all(
            hours > 0 and 0 < discount < 100 for hours, discount in windows
        ):
            continue
        for name in names:
            if not re.fullmatch(r"GPT-\d+(?:\.\d+)? [A-Za-z]+", name):
                continue
            mid = name.lower().replace(" ", "-")
            yield {
                "model_id": mid,
                "background": (
                    name,
                    windows,
                    doc.evidence(
                        match[0][-300:],
                        f"{mid} / eligible background requests",
                        "background-completion-windows",
                    ),
                ),
            }


def endpoint_premiums(doc):
    """Apply only joint premiums with an explicit model and total rate."""
    for match in re.finditer(
        r"Regional processing \(data residency\) adds \d+% for models released on or "
        r"after [A-Za-z]+ \d+, \d{4}\. FedRAMP adds \d+%\. For (GPT[‑-]\d+(?:\.\d+)? "
        r"[A-Za-z]+), the total premium is (\d+)% when both apply\.",
        doc.text,
    ):
        name = match[1].replace("‑", "-")
        mid = name.lower().replace(" ", "-")
        if int(match[2]) > 0:
            yield {
                "model_id": mid,
                "joint_premium": (
                    name,
                    int(match[2]),
                    doc.evidence(match[0], f"{mid} / data residency and FedRAMP"),
                ),
            }


def adjusted_prices(base, adjustments):
    if (
        base["service_tier"] != "standard"
        or base["unit"] != "per_1m_tokens"
        or base["component"] not in {"input", "output", "cache_read", "cache_write"}
        or base["condition"].keys() - {"billing_tier", "prompt_tokens", "cache_ttl"}
    ):
        return
    for condition, percent, proof in adjustments:
        amount = Decimal(base["amount_usd"]) * (100 + percent) / 100
        direction = "below" if percent < 0 else "above"
        yield {
            **base,
            "condition": {**base["condition"], **condition},
            "amount_usd": format(amount, "f"),
            "raw_value": f"{abs(percent)}% {direction} Standard",
            "raw_unit": "premium_over_standard"
            if percent > 0
            else "discount_from_standard",
            "evidence": proof,
            "basis_evidence": base["evidence"],
        }


def future_rates(doc, boundary):
    announcement = re.search(
        r"Promotional Ultrafast pricing for GPT-([\d.]+) Astra and Sol ends "
        r"([A-Za-z]+ \d+, \d{4}) \(Pacific time\)\. Starting ([A-Za-z]+ \d+), "
        r"Ultrafast costs (\d+)× the Standard rate for these models\.",
        doc.text,
    )
    if not announcement or not boundary:
        return
    end = date_value(announcement[2])
    start = date_value(announcement[3] + ", " + announcement[2][-4:])
    if not start or not end or start["value"] <= end["value"]:
        return
    for suffix in ("astra", "sol"):
        mid = f"gpt-{announcement[1]}-{suffix}"
        yield {
            "model_id": mid,
            "promotion": (
                end["value"],
                start["value"],
                announcement[4],
                doc.evidence(announcement[0], "Ultrafast / " + mid),
            ),
        }


def reasoning(doc):
    # Only explicit per-model defaults qualify. Code samples are not defaults.
    for match in re.finditer(
        r"`([\w.-]+)` defaults to `(\w+)` reasoning effort", doc.text
    ):
        yield {
            "model_id": match[1],
            "effort_default": (match[2], doc.evidence(match[0], "Reasoning effort")),
        }


def apply_promotion(row, standard, promotion):
    end, start, factor, evidence = promotion
    future = []
    for rate in row["prices"]:
        if rate["service_tier"] != "ultrafast":
            continue
        base = standard.get((row["model_id"], rate["raw_label"]))
        if not base:
            continue
        rate["effective_to"] = end
        future.append(
            {
                **rate,
                "effective_from": start,
                "effective_to": None,
                "amount_usd": format(
                    Decimal(base["amount_usd"]) * Decimal(factor), "f"
                ),
                "raw_value": factor + "× Standard",
                "raw_unit": "multiple_of_standard",
                "evidence": evidence,
                "basis_evidence": base["evidence"],
            }
        )
    row["prices"].extend(future)


def deprecations(doc):
    for table in re.findall(r"<table\b.*?</table>", doc.text, re.DOTALL):
        if "Shutdown date" not in table or "Affected model" not in table:
            continue
        for tr in re.findall(r"<tr\b.*?</tr>", table, re.DOTALL):
            cells = BeautifulSoup(tr, "html.parser").select("td")
            if len(cells) < 4:
                continue
            date = date_value(cells[0].get_text(strip=True))
            replacements = [c.get_text(strip=True) for c in cells[3].select("code")]
            for code in cells[1].select("code"):
                mid = code.get_text(strip=True)
                row = fragment(mid)
                fields = row["deprecation"] = {}
                proof = doc.evidence(tr, "Shutdown date / " + mid)
                if date and mid in proof["excerpt"]:
                    fields["confirmed_shutdown_date"] = [("ok", date, proof)]
                if replacements and all(r in proof["excerpt"] for r in replacements):
                    proofs = [{"model_id": r, "evidence": proof} for r in replacements]
                    fields["replacement_models"] = [
                        ("ok", {"values": replacements}, proofs)
                    ]
                yield row


def combine(fragments):
    """Join model-specific declarations without borrowing another ID's rates."""
    names = {
        r["model_id"]: r["values"]["display_name"].replace("‑", "-")
        for r in fragments
        if r.get("catalog")
    }
    adjustments = {}
    for row in fragments:
        mid = row["model_id"]
        if "background" in row:
            name, discounts, proof = row["background"]
            if names.get(mid) == name:
                adjustments.setdefault(mid, []).extend(
                    ({"background_window_hours": hours}, -discount, proof)
                    for hours, discount in discounts
                )
        if "joint_premium" in row:
            name, premium, proof = row["joint_premium"]
            if names.get(mid) == name:
                adjustments.setdefault(mid, []).append(
                    ({"endpoint": "data_residency+fedramp"}, premium, proof)
                )
    standard = {
        (r["model_id"], p["raw_label"]): p
        for r in fragments
        for p in r.get("prices", [])
        if p["service_tier"] == "standard"
    }
    promotions = {r["model_id"]: r["promotion"] for r in fragments if "promotion" in r}
    defaults = {
        r["model_id"]: r["effort_default"] for r in fragments if "effort_default" in r
    }
    fees = [row["tool_rate"] for row in fragments if "tool_rate" in row]
    for row in fragments:
        mid = row["model_id"]
        if mid in promotions and row.get("prices"):
            apply_promotion(row, standard, promotions[mid])
        if row.get("prices") and mid in adjustments:
            extra = [
                price
                for base in row["prices"]
                for price in adjusted_prices(base, adjustments[mid])
            ]
            row["prices"].extend(extra)
        effort_info = row.get("values", {}).get("reasoning")
        if mid in defaults and effort_info and not effort_info.get("default"):
            default, proof = defaults[mid]
            if default in effort_info["levels"]:
                row["reasoning_default"] = (default, proof)
        tools = row.get("tools", {})
        for fee in fees:
            name = fee["condition"]["tool"]
            names = (
                ("hosted_shell", "code_interpreter") if name == "container" else (name,)
            )
            proof = next((tools[key] for key in names if key in tools), None)
            if proof:
                row.setdefault("prices", []).append(dict(fee, basis_evidence=proof))


_MODEL_PAGE_LINK = re.compile(
    r"\[[^\]]+\]\(((?:https://developers\.openai\.com)?/api/docs/models/([\w.-]+)\.md)\)"
)
_PRICING_LINK = re.compile(r"\]\((?:https://developers\.openai\.com)?/api/docs/pricing(?:#|\))")
_DETAIL_SOURCE_URL = re.compile(
    r"^https://developers\.openai\.com/api/docs/models/([\w.-]+)\.md$"
)
_NON_MODEL_SLUGS = frozenset({"all", "compare"})


def _openai_catalog_link(mid, model):
    saw_pricing = False
    for field in ("model_id", "display_name"):
        ev = (model.get("provenance") or {}).get(field) or {}
        url = ev.get("source_url") or ""
        if not url.endswith("/api/docs/models/all.md"):
            continue
        excerpt = ev.get("excerpt") or ""
        if match := _MODEL_PAGE_LINK.search(excerpt):
            slug = match[2]
            if slug in _NON_MODEL_SLUGS:
                continue
            inline_id = re.search(r"Model ID: `([\w.-]+)`", excerpt)
            if inline_id and inline_id[1] != mid:
                continue
            return (
                {
                    "url": f"https://developers.openai.com/api/docs/models/{slug}",
                    "kind": "page",
                    "basis": "catalog_link",
                    "base_url": url,
                },
                "",
            )
        if _PRICING_LINK.search(excerpt):
            saw_pricing = True
    return None, ("pricing_link_only" if saw_pricing else "")


def _openai_detail_sources(mid, sources):
    found = []
    for src in sources:
        url = src.get("url") or ""
        match = _DETAIL_SOURCE_URL.fullmatch(url)
        if (
            match
            and match[1] not in _NON_MODEL_SLUGS
            and src.get("source") == "detail"
            and src.get("status") in (200, "200")
            and src.get("sha")
            and mid in (src.get("model_ids") or ())
        ):
            found.append((match[1], url, src["sha"]))
    return found


def resolve_model_pages(models, sources, raw_docs):
    result = {}
    for mid, model in models.items():
        cat, reason = _openai_catalog_link(mid, model)
        if cat:
            result[mid] = {"candidates": [cat], "reason": ""}
            continue
        candidates = []
        seen = set()
        for slug, url, sha in _openai_detail_sources(mid, sources):
            text = raw_docs.get(sha) or ""
            decl = re.search(r"(?m)^Model ID: \x60([\w.-]+)\x60", text)
            if not decl or decl[1] != mid:
                continue
            target = f"https://developers.openai.com/api/docs/models/{slug}"
            if target not in seen:
                seen.add(target)
                candidates.append(
                    {
                        "url": target,
                        "kind": "page",
                        "basis": "detail_doc",
                        "base_url": url,
                    }
                )
        result[mid] = {
            "candidates": candidates,
            "reason": "" if candidates else (reason or "no_model_page"),
        }
    return result


def parse(source_id, raw_document):
    parsers = {
        "models": catalog,
        "pricing": pricing,
        "detail": detail,
        "deprecations": deprecations,
        "reasoning": reasoning,
    }
    return list(parsers[source_id](raw_document))
