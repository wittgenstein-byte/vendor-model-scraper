"""Pure Markdown parsers for xAI (docs.grok.com/developers) public docs."""

import re
from datetime import datetime
from decimal import Decimal

from core.models import normalize_amount, tokens

MODEL = r"grok-[a-z0-9]+(?:[.-][a-z0-9]+)*"
EFFORT = r"none|minimal|low|medium|high|xhigh|max"
DETAIL_LINK = re.compile(
    r"\[([^\]]+)\]\((?:https://docs\.grok\.com)?/developers/models/([a-zA-Z0-9][a-zA-Z0-9._-]*)(?:\.md)?\)"
)
INDEX_LINK = re.compile(
    r"https://docs\.grok\.com/developers/models/([a-zA-Z0-9][a-zA-Z0-9._-]*)\.md\b"
)
THRESHOLD = re.compile(r"([<>]=?|≤|≥)\s*([\d,]+(?:\.\d+)?)\s*([kKmM])?")
DATE_FORMATS = (
    ("%B %d, %Y", "%Y-%m-%d", "day"),
    ("%b %d, %Y", "%Y-%m-%d", "day"),
    ("%Y-%m-%d", "%Y-%m-%d", "day"),
    ("%B %Y", "%Y-%m", "month"),
    ("%b %Y", "%Y-%m", "month"),
    ("%Y-%m", "%Y-%m", "month"),
    ("%Y", "%Y", "year"),
)
DATE_TOKEN = re.compile(
    r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December"
    r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(?:\d{1,2},\s+)?\d{4}\b"
    r"|\b\d{4}(?:-\d{2}(?:-\d{2})?)?\b",
    re.IGNORECASE,
)
NO_OUTPUT_LIMIT = re.compile(r"\bno\s+text\s+output\s+limit\b", re.IGNORECASE)
EXPLICIT_RECOMMENDATION = re.compile(
    r"\b(?:migrate|switch|upgrade|move|update)\s+(?:your\s+\w+\s+)?to\b|\brecommended\b|\breplacement\b|\buse\s+`?grok-",
    re.IGNORECASE,
)
ROUTING_ONLY = re.compile(
    r"\b(?:rout(?:e[ds]?|ing)|redirect(?:ed|s|ing)?|forward(?:ed|s|ing)?)\s+to\b",
    re.IGNORECASE,
)


def fragment(mid, rank=0):
    return {"model_id": mid, "values": {}, "proof": {}, "rank": rank}


def put(row, key, value, proof):
    row["values"][key] = value
    row["proof"][key] = proof


def clean_label(raw):
    text = re.sub(r"[`*]+", "", raw.strip()).replace("\\", "")
    return re.sub(r"[\s-]+", " ", text).strip().lower()


def strip_fences(text):
    return re.sub(r"(?ms)^```[^\n]*\n.*?^```\s*$", "", text)


def iter_tables(text):
    """Yield (section_heading, headers, [(cells_dict, raw_line), ...]) outside code fences."""
    section = ""
    lines = text.splitlines()
    in_fence = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            i += 1
            continue
        if in_fence:
            i += 1
            continue
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if heading:
            section = heading[2].strip()
            i += 1
            continue
        if (
            line.lstrip().startswith("|")
            and i + 2 < len(lines)
            and re.fullmatch(r"[\s|:-]+", lines[i + 1].strip())
        ):
            headers = [
                clean_label(part)
                for part in line.strip().strip("|").split("|")
            ]
            raw_headers = [part.strip() for part in line.strip().strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                raw_line = lines[i]
                cells = [part.strip() for part in raw_line.strip().strip("|").split("|")]
                if len(cells) == len(headers):
                    rows.append((dict(zip(headers, cells, strict=True)), raw_line))
                i += 1
            if rows:
                yield section, raw_headers, rows
            continue
        i += 1


def parse_date(raw):
    cleaned = " ".join(raw.strip("*` .").split())
    for fmt, output, precision in DATE_FORMATS:
        try:
            parsed = datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
        return {
            "value": parsed.strftime(output),
            "precision": precision,
            "raw": cleaned,
        }
    return None


def parse_threshold(raw):
    match = THRESHOLD.search(raw)
    if not match:
        return None
    op, num, suffix = match.groups()
    op = op.replace("≥", ">=").replace("≤", "<=")
    count = tokens(num + (suffix or ""))["value"]
    return f"{op}{count}"


def split_model_cell(raw):
    text = raw.strip().strip("`*")
    prompt_tokens = None
    for paren in re.findall(r"\(([^)]+)\)", text):
        if "prompt" in paren.lower() or "token" in paren.lower():
            prompt_tokens = parse_threshold(paren)
    lower = text.lower()
    if "retired" in lower:
        lifecycle = "retired"
    elif "deprecated" in lower:
        lifecycle = "deprecated"
    else:
        lifecycle = None
    base = re.split(r"\s*(?:\(|—|--)", text, maxsplit=1)[0].strip().strip("`*")
    match = re.fullmatch(MODEL, base)
    if not match:
        return None, None, None
    mid = match[0]
    if lifecycle is None:
        lifecycle = "preview" if ("preview" in mid or "beta" in mid) else "ga"
    return mid, prompt_tokens, lifecycle


def scale_usd(base_str, factor_str):
    value = (Decimal(base_str) * Decimal(factor_str)).normalize()
    text = format(value, "f")
    if "." not in text:
        return text + ".00"
    whole, frac = text.split(".", 1)
    return f"{whole}.{frac.ljust(2, '0')}"


def make_price(
    doc,
    line,
    locator,
    raw_label,
    raw_value,
    amount,
    component,
    unit="per_1m_tokens",
    service_tier="standard",
    region=None,
    condition=None,
    rank=1,
    basis_evidence=None,
):
    normalized_amount, normalized_unit = normalize_amount(amount, unit)
    entry = {
        "status": "ok",
        "component": component,
        "amount_usd": normalized_amount,
        "currency": "USD",
        "unit": normalized_unit,
        "raw_unit": unit,
        "raw_label": raw_label,
        "raw_value": raw_value,
        "service_tier": service_tier,
        "region": region,
        "condition": {"billing_tier": "paid", **(condition or {})},
        "effective_from": None,
        "effective_to": None,
        "rank": rank,
        "evidence": doc.evidence(line, locator),
    }
    if basis_evidence is not None:
        entry["basis_evidence"] = basis_evidence
    return entry


def parse_text_pricing_rows(doc, rows, source_label, rank):
    grouped = {}
    columns = (
        ("input / 1m tokens", "input", "Input / 1M tokens"),
        ("input", "input", "Input"),
        ("cached input / 1m tokens", "cache_read", "Cached input / 1M tokens"),
        ("cached input", "cache_read", "Cached input"),
        ("output / 1m tokens", "output", "Output / 1M tokens"),
        ("output", "output", "Output"),
    )
    for cells, line in rows:
        mid, prompt_tokens, lifecycle = split_model_cell(cells.get("model", ""))
        if not mid:
            continue
        info = grouped.setdefault(
            mid,
            {
                "first_line": line,
                "lifecycle": lifecycle,
                "context": None,
                "context_line": None,
                "prices": [],
            },
        )
        ctx = cells.get("context", "").strip()
        if ctx and info["context"] is None and re.fullmatch(r"[\d,]+(?:\.\d+)?[kKmM]?", ctx):
            info["context"] = tokens(ctx)
            info["context_line"] = line
        seen_components = set()
        for col_key, component, label in columns:
            if component in seen_components or col_key not in cells:
                continue
            raw_cell = cells[col_key].strip()
            amount = re.search(r"\$(\d+(?:\.\d+)?)", raw_cell)
            if not amount:
                continue
            seen_components.add(component)
            condition = {"prompt_tokens": prompt_tokens} if prompt_tokens else {}
            info["prices"].append(
                make_price(
                    doc,
                    line,
                    f"{source_label} / {mid} / {label}",
                    label,
                    raw_cell,
                    amount[1],
                    component,
                    unit="per_1m_tokens",
                    condition=condition,
                    rank=rank,
                )
            )
    return grouped


def parse_media_pricing_rows(doc, rows, source_label, rank):
    items = {}
    for cells, line in rows:
        mid, _, lifecycle = split_model_cell(cells.get("model", ""))
        if not mid:
            continue
        cost = cells.get("cost", "").strip()
        amount = re.search(r"\$(\d+(?:\.\d+)?)", cost)
        if not amount:
            continue
        lower_cost = cost.lower()
        if "/ image" in lower_cost or "image" in mid:
            category, component, unit = "image", "image", "per_image"
        elif "/ sec" in lower_cost or "video" in mid:
            category, component, unit = "video", "video", "per_second"
        else:
            continue
        items[mid] = {
            "line": line,
            "lifecycle": lifecycle,
            "category": category,
            "price": make_price(
                doc,
                line,
                f"{source_label} / {mid}",
                "Cost",
                cost,
                amount[1],
                component,
                unit=unit,
                rank=rank,
            ),
        }
    return items


def parse_cutoff_notes(doc):
    notes = {}
    for match in re.finditer(
        r"The knowledge cut-?off date of (Grok [\w.-]+|grok-[\w.-]+) is "
        r"([A-Za-z]+ (?:\d{1,2}, )?\d{4}|\d{4}(?:-\d{2}){0,2})\.?",
        doc.text,
        re.IGNORECASE,
    ):
        raw_name, raw_date = match[1], match[2]
        mid = re.sub(r"\s+", "-", raw_name.strip().lower())
        parsed = parse_date(raw_date)
        if parsed:
            notes[mid] = (parsed, match[0])
    return notes


def models(doc):
    linked_details = {}
    for line in strip_fences(doc.text).splitlines():
        for match in DETAIL_LINK.finditer(line):
            label_text, slug = match[1].strip(), match[2].strip()
            if re.fullmatch(MODEL, slug) and slug not in linked_details:
                linked_details[slug] = (label_text, line)

    cutoff_notes = parse_cutoff_notes(doc)
    general_cutoff_excerpt = next((excerpt for _, excerpt in cutoff_notes.values()), None)
    emitted = {}

    for section, _, rows in iter_tables(doc.text):
        sec_lower = section.lower()
        if "text api pricing" in sec_lower or (
            "voice" not in sec_lower
            and "image" not in sec_lower
            and "video" not in sec_lower
            and "model" in rows[0][0]
            and "context" in rows[0][0]
        ):
            for mid, info in parse_text_pricing_rows(
                doc, rows, "Models / Text API Pricing", rank=1
            ).items():
                if mid in emitted:
                    continue
                row = fragment(mid, rank=0)
                row["catalog"] = True
                row["prices"] = info["prices"]
                proof = doc.evidence(info["first_line"], f"Models / {mid}")
                row["proof"]["model_id"] = proof
                if mid in linked_details:
                    name, link_line = linked_details[mid]
                    put(row, "display_name", name, doc.evidence(link_line, f"Models / {mid} / Link"))
                    row["links"] = [("detail", mid)]
                else:
                    put(row, "display_name", mid, proof)
                put(row, "category", "text", proof)
                put(row, "lifecycle", info["lifecycle"], proof)
                if info["context"] is not None:
                    put(
                        row,
                        "context_window",
                        info["context"],
                        doc.evidence(info["context_line"], f"Models / {mid} / Context"),
                    )
                if mid in cutoff_notes:
                    parsed, excerpt = cutoff_notes[mid]
                    row["cutoff_candidates"] = [
                        (
                            {**parsed, "kind": "training"},
                            doc.evidence(excerpt, f"Models / {mid} / Knowledge cutoff"),
                        )
                    ]
                else:
                    review_excerpt = general_cutoff_excerpt or info["first_line"]
                    row.setdefault("reviews", {})["knowledge_cutoff"] = {
                        "status": "not_published",
                        "reason": "ตรวจหน้า models แล้ว ไม่พบการประกาศ knowledge cutoff สำหรับรุ่นนี้",
                        "evidence": doc.evidence(
                            review_excerpt, f"Models / {mid} / Knowledge cutoff review"
                        ),
                    }
                emitted[mid] = row
                yield row
        elif "image" in sec_lower and "video" in sec_lower:
            for mid, info in parse_media_pricing_rows(
                doc, rows, "Models / Image & Video Pricing", rank=1
            ).items():
                if mid in emitted:
                    continue
                row = fragment(mid, rank=0)
                row["catalog"] = True
                row["prices"] = [info["price"]]
                proof = doc.evidence(info["line"], f"Models / {mid}")
                row["proof"]["model_id"] = proof
                if mid in linked_details:
                    name, link_line = linked_details[mid]
                    put(row, "display_name", name, doc.evidence(link_line, f"Models / {mid} / Link"))
                else:
                    put(row, "display_name", mid, proof)
                put(row, "category", info["category"], proof)
                put(row, "lifecycle", info["lifecycle"], proof)
                emitted[mid] = row
                yield row

    yield from parse_deprecations(doc, catalog_ids=set(emitted))


def index(doc):
    """Discover detail pages strictly under https://docs.grok.com/developers/models/."""
    seen = set()
    for match in INDEX_LINK.finditer(doc.text):
        slug = match[1]
        if (
            slug in seen
            or not re.fullmatch(MODEL, slug)
            or "imagine" in slug
            or "voice" in slug
        ):
            continue
        seen.add(slug)
        row = fragment(slug, rank=0)
        row["catalog_links"] = [("detail", slug)]
        yield row


def parse_effort_levels(text):
    levels = list(
        dict.fromkeys(
            m.lower() for m in re.findall(rf"\b({EFFORT})\b", text, re.IGNORECASE)
        )
    )
    default_match = re.search(
        rf'["`*]*({EFFORT})["`*]*\s*\(default\)', text, re.IGNORECASE
    )
    default = default_match[1].lower() if default_match else None
    return levels, default


def detail(doc):
    body = strip_fences(doc.text)
    bullets = {}
    bullet_spans = {}
    for match in re.finditer(r"(?m)^-\s+\*\*([^*]+?):?\*\*:?\s*(.+?)\s*$", body):
        key = clean_label(match[1].rstrip(":"))
        bullets[key] = (match[2].strip(), match[0])
        bullet_spans[key] = (match.start(), match.end())

    declared_raw = ""
    for key in ("model name", "model id", "api model id"):
        if key in bullets:
            declared_raw = bullets[key][0]
            break
    declared = re.findall(MODEL, declared_raw)
    target_ids = doc.model_ids or tuple(declared[:1])

    heading_match = re.search(r"(?m)^#\s+(.+?)\s*$", body)

    for mid in target_ids:
        row = fragment(mid, rank=2)
        if declared != [mid]:
            row["problem"] = "Detail page does not declare the requested API model ID"
            yield row
            continue

        if heading_match:
            put(
                row,
                "display_name",
                heading_match[1].strip(),
                doc.evidence(heading_match[0], f"{mid} / Title"),
            )

        if "aliases" in bullets:
            raw_aliases, line = bullets["aliases"]
            aliases = [
                alias
                for alias in dict.fromkeys(re.findall(MODEL, raw_aliases))
                if alias != mid
            ]
            if aliases:
                put(row, "aliases", aliases, doc.evidence(line, f"{mid} / Aliases"))

        if "context window" in bullets:
            raw_ctx, line = bullets["context window"]
            num = re.search(r"\b([\d,]+(?:\.\d+)?[kKmM]?)\b", raw_ctx)
            if num:
                put(
                    row,
                    "context_window",
                    tokens(num[1]),
                    doc.evidence(line, f"{mid} / Context window"),
                )

        for key in ("max input tokens", "max input", "input limit"):
            if key in bullets:
                raw_in, line = bullets[key]
                num = re.search(r"\b([\d,]+(?:\.\d+)?[kKmM]?)\b", raw_in)
                if num:
                    put(
                        row,
                        "max_input_tokens",
                        tokens(num[1]),
                        doc.evidence(line, f"{mid} / Max input tokens"),
                    )

        for key in ("max output tokens", "max output", "output limit"):
            if key in bullets:
                raw_out, line = bullets[key]
                if NO_OUTPUT_LIMIT.search(raw_out):
                    put(
                        row,
                        "max_output_tokens",
                        {"value": None, "unlimited": True, "raw": raw_out},
                        doc.evidence(line, f"{mid} / Output limit"),
                    )
                elif num := re.search(r"\b([\d,]+(?:\.\d+)?[kKmM]?)\b", raw_out):
                    put(
                        row,
                        "max_output_tokens",
                        tokens(num[1]),
                        doc.evidence(line, f"{mid} / Max output tokens"),
                    )

        for key in ("knowledge cutoff", "knowledge cut off"):
            if key in bullets:
                raw_cut, line = bullets[key]
                parsed = parse_date(raw_cut)
                proof = doc.evidence(line, f"{mid} / Knowledge cutoff")
                if parsed:
                    row.setdefault("cutoff_candidates", []).append(
                        ({**parsed, "kind": "training"}, proof)
                    )
                else:
                    row.setdefault("reviews", {})["knowledge_cutoff"] = {
                        "status": "invalid",
                        "reason": "Invalid xAI cutoff date",
                        "evidence": proof,
                        "issue": "V-08 วันที่ cutoff ไม่ถูกต้อง",
                    }

        # Reasoning bullets on detail page
        r_keys = [
            k
            for k in (
                "reasoning",
                "reasoning efforts (supported)",
                "reasoning efforts (default)",
                "reasoning effort (supported)",
                "reasoning effort (default)",
            )
            if k in bullets
        ]
        if r_keys:
            start = min(bullet_spans[k][0] for k in r_keys)
            end = max(bullet_spans[k][1] for k in r_keys)
            excerpt = body[start:end].strip()
            supported_raw = bullets.get("reasoning", ("", ""))[0].lower()
            levels_raw = (
                bullets.get("reasoning efforts (supported)")
                or bullets.get("reasoning effort (supported)")
                or ("", "")
            )[0]
            default_raw = (
                bullets.get("reasoning efforts (default)")
                or bullets.get("reasoning effort (default)")
                or ("", "")
            )[0]
            levels, inline_default = parse_effort_levels(levels_raw)
            default_match = re.search(rf"\b({EFFORT})\b", default_raw, re.IGNORECASE)
            default = default_match[1].lower() if default_match else inline_default
            if levels:
                put(
                    row,
                    "reasoning",
                    {
                        "supported": True,
                        "control": "effort",
                        "levels": levels,
                        "default": default,
                        "raw": excerpt,
                    },
                    doc.evidence(excerpt, f"{mid} / Capabilities / Reasoning"),
                )
            elif supported_raw.startswith("no"):
                put(
                    row,
                    "reasoning",
                    {
                        "supported": False,
                        "control": "none",
                        "levels": [],
                        "default": None,
                        "raw": excerpt,
                    },
                    doc.evidence(excerpt, f"{mid} / Capabilities / Reasoning"),
                )
            elif supported_raw.startswith("yes"):
                put(
                    row,
                    "reasoning",
                    {
                        "supported": True,
                        "control": "always_on",
                        "levels": [],
                        "default": None,
                        "raw": excerpt,
                    },
                    doc.evidence(excerpt, f"{mid} / Capabilities / Reasoning"),
                )

        # Transposed pricing table on detail page (rank 2: below pricing.md rank 3, above models.md rank 1)
        prices = []
        comp_map = {
            "input": "input",
            "cached input": "cache_read",
            "output": "output",
        }
        for section, raw_headers, rows in iter_tables(doc.text):
            if "pricing" not in section.lower():
                continue
            if not raw_headers or clean_label(raw_headers[0]) != "type":
                continue
            for cells, line in rows:
                row_type = clean_label(cells.get("type", ""))
                component = comp_map.get(row_type)
                if not component:
                    continue
                for col_header in raw_headers[1:]:
                    col_key = clean_label(col_header)
                    raw_val = cells.get(col_key, "").strip()
                    amount = re.search(r"\$(\d+(?:\.\d+)?)", raw_val)
                    if not amount:
                        continue
                    threshold = parse_threshold(col_header)
                    condition = {"prompt_tokens": threshold} if threshold else {}
                    prices.append(
                        make_price(
                            doc,
                            line,
                            f"{mid} / Pricing / {cells.get('type', '').strip()} ({col_header})",
                            col_header,
                            raw_val,
                            amount[1],
                            component,
                            unit="per_1m_tokens",
                            condition=condition,
                            rank=2,
                        )
                    )
        if prices:
            row["prices"] = prices

        yield row


def parse_tool_rows(doc, rows):
    for cells, line in rows:
        raw_name = cells.get("tool name", "")
        raw_cost = cells.get("cost / 1k calls", "").strip()
        if not raw_name or "$" not in raw_cost:
            continue
        tool_ids = re.findall(r"`([a-z][a-z0-9_]+)`", raw_name)
        if not tool_ids:
            continue
        tool = tool_ids[0]
        # Itemized per-1k rates like "$5 / 1k posts, $10 / 1k profiles"
        item_rates = re.findall(
            r"\$(\d+(?:\.\d+)?)\s*/\s*1k\s+([a-z]+)", raw_cost, re.IGNORECASE
        )
        if item_rates:
            for amount, plural in item_rates:
                singular = plural.lower().rstrip("s")
                unit_amount, _ = normalize_amount(amount, "per_1k_calls")
                yield {
                    "model_id": "",
                    "tool_rate": {
                        "status": "ok",
                        "component": "other",
                        "amount_usd": unit_amount,
                        "currency": "USD",
                        "unit": f"per_{singular}",
                        "raw_unit": f"per_1k_{plural.lower()}",
                        "raw_label": f"{cells.get('tool', tool)} ({plural.lower()})",
                        "raw_value": raw_cost,
                        "service_tier": "standard",
                        "region": None,
                        "condition": {
                            "billing_tier": "paid",
                            "tool": tool,
                            "item": singular,
                        },
                        "effective_from": None,
                        "effective_to": None,
                        "rank": 3,
                        "evidence": doc.evidence(
                            line, f"Pricing / Tool invocation costs / {tool} / {singular}"
                        ),
                    },
                }
            continue
        amount = re.search(r"\$(\d+(?:\.\d+)?)", raw_cost)
        if amount:
            yield {
                "model_id": "",
                "tool_rate": make_price(
                    doc,
                    line,
                    f"Pricing / Tool invocation costs / {tool}",
                    cells.get("tool", tool),
                    raw_cost,
                    amount[1],
                    "tool_call",
                    unit="per_1k_calls",
                    condition={"tool": tool},
                    rank=3,
                ),
            }


def pricing(doc):
    text_groups = {}
    media_items = {}
    tool_fragments = []
    us_section_rows = []

    for section, _, rows in iter_tables(doc.text):
        sec_lower = section.lower()
        if "grok build" in sec_lower or "voice" in sec_lower or "files" in sec_lower or "download" in sec_lower:
            continue
        if "text api pricing" in sec_lower:
            text_groups.update(
                parse_text_pricing_rows(doc, rows, "Pricing / Text API Pricing", rank=3)
            )
        elif "image" in sec_lower and "video" in sec_lower:
            media_items.update(
                parse_media_pricing_rows(doc, rows, "Pricing / Image & Video Pricing", rank=3)
            )
        elif "tool invocation" in sec_lower:
            tool_fragments.extend(parse_tool_rows(doc, rows))
        elif "us regional endpoint" in sec_lower:
            us_section_rows.extend(rows)

    # FR-15: Require text API pricing rows; empty/broken table yields [] -> adapter_broken.
    if not text_groups:
        return

    for mid, info in text_groups.items():
        if not info["prices"]:
            continue
        row = fragment(mid, rank=3)
        row["prices"] = info["prices"]
        row["standard_text_prices"] = True
        yield row

    for mid, info in media_items.items():
        row = fragment(mid, rank=3)
        row["prices"] = [info["price"]]
        yield row

    yield from tool_fragments

    # Batch API discount section: "**20% off standard rates**\n\n- grok-4.7\n..."
    batch_sec = re.search(
        r"(?ms)^##\s+Batch API pricing\b(.*?)(?=^##\s+|\Z)", doc.text
    )
    if batch_sec:
        for block in re.finditer(
            r"\*\*(\d+)%\s+off\s+standard\s+rates\*\*\s*\r?\n((?:\s*\r?\n|\s*-\s+[^\r\n]+\r?\n?)+)",
            batch_sec[1],
            re.IGNORECASE,
        ):
            pct = int(block[1])
            factor = format((Decimal(100 - pct) / Decimal(100)).normalize(), "f")
            excerpt = block[0].strip()
            for mid in re.findall(rf"(?m)^\s*-\s+({MODEL})\s*$", block[2]):
                line_excerpt = (
                    excerpt
                    if len(excerpt) <= 300 and mid in excerpt
                    else f"**{pct}% off standard rates**"
                )
                yield {
                    "model_id": mid,
                    "batch_discount": (
                        factor,
                        f"{pct}% off standard rates",
                        doc.evidence(line_excerpt, f"Pricing / Batch API / {mid}"),
                    ),
                }

    # Priority processing multiplier (applies to text API models only)
    priority_sec = re.search(
        r"(?ms)^##\s+Priority processing pricing\b(.*?)(?=^##\s+|\Z)", doc.text
    )
    if priority_sec:
        match = re.search(
            r"Priority requests are billed at a \*\*([\d.]+)x\*\* premium over standard rates\.",
            priority_sec[1],
            re.IGNORECASE,
        )
        if match:
            yield {
                "model_id": "",
                "priority_multiplier": (
                    match[1],
                    f"{match[1]}x standard rates",
                    doc.evidence(match[0], "Pricing / Priority processing"),
                ),
            }

    # US regional endpoint pricing (e.g., 1.1x for explicitly listed models only)
    if us_section_rows:
        factor = None
        eligible_ids = []
        factor_line = None
        models_line = None
        for cells, line in us_section_rows:
            vals = list(cells.values())
            if len(vals) < 3:
                continue
            row_key = clean_label(vals[0])
            us_cell = vals[2]
            if "token pricing" in row_key and (m := re.search(r"([\d.]+)x", us_cell)):
                factor = m[1]
                factor_line = line
            elif "models" in row_key:
                eligible_ids = re.findall(rf"`({MODEL})`", us_cell)
                models_line = line
        if factor and eligible_ids and factor_line and models_line:
            start = doc.text.find(factor_line)
            end = doc.text.find(models_line, start)
            if start != -1 and end != -1 and (end + len(models_line) - start) <= 300:
                excerpt = doc.text[start : end + len(models_line)]
            else:
                excerpt = models_line
            for mid in eligible_ids:
                yield {
                    "model_id": mid,
                    "regional_multiplier": (
                        "us",
                        factor,
                        f"{factor}x standard rates",
                        doc.evidence(excerpt, f"Pricing / US regional endpoint / {mid}"),
                    ),
                }


def reasoning(doc):
    for section, _, rows in iter_tables(doc.text):
        if "summary" not in section.lower():
            continue
        for cells, line in rows:
            raw_model = cells.get("model", "")
            mid_match = re.search(MODEL, raw_model)
            if not mid_match:
                continue
            mid = mid_match[0]
            param = cells.get("reasoning parameter", "") or cells.get("parameter", "")
            levels, default = parse_effort_levels(param)
            if not levels:
                continue
            row = fragment(mid, rank=1)
            put(
                row,
                "reasoning",
                {
                    "supported": True,
                    "control": "effort",
                    "levels": levels,
                    "default": default,
                    "raw": line,
                },
                doc.evidence(line, f"Reasoning / Summary table / {mid}"),
            )
            yield row


def announcement(doc):
    for section, _, rows in iter_tables(doc.text):
        if "at a glance" not in section.lower():
            continue
        fields = {}
        for cells, line in rows:
            prop = clean_label(cells.get("property", ""))
            val = cells.get("value", "").strip()
            if prop:
                fields[prop] = (val, line)
        model_raw, _ = fields.get("model name", ("", ""))
        mid_match = re.search(MODEL, model_raw)
        if not mid_match:
            continue
        mid = mid_match[0]
        row = fragment(mid, rank=1)

        if "context window" in fields:
            raw_ctx, line = fields["context window"]
            if num := re.search(r"\b([\d,]+(?:\.\d+)?[kKmM]?)\b", raw_ctx):
                put(
                    row,
                    "context_window",
                    tokens(num[1]),
                    doc.evidence(line, f"{mid} / At a glance / Context window"),
                )

        if "knowledge cutoff" in fields:
            raw_cut, line = fields["knowledge cutoff"]
            parsed = parse_date(raw_cut)
            proof = doc.evidence(line, f"{mid} / At a glance / Knowledge cutoff")
            if parsed:
                row.setdefault("cutoff_candidates", []).append(
                    ({**parsed, "kind": "training"}, proof)
                )
            else:
                row.setdefault("reviews", {})["knowledge_cutoff"] = {
                    "status": "invalid",
                    "reason": "Invalid xAI cutoff date",
                    "evidence": proof,
                    "issue": "V-08 วันที่ cutoff ไม่ถูกต้อง",
                }

        if "output limit" in fields:
            raw_out, line = fields["output limit"]
            proof = doc.evidence(line, f"{mid} / At a glance / Output limit")
            if NO_OUTPUT_LIMIT.search(raw_out):
                put(
                    row,
                    "max_output_tokens",
                    {"value": None, "unlimited": True, "raw": raw_out},
                    proof,
                )
            elif num := re.search(r"\b([\d,]+(?:\.\d+)?[kKmM]?)\b", raw_out):
                put(row, "max_output_tokens", tokens(num[1]), proof)

        if "reasoning" in fields:
            raw_r, line = fields["reasoning"]
            levels, default = parse_effort_levels(raw_r)
            if levels:
                put(
                    row,
                    "reasoning",
                    {
                        "supported": True,
                        "control": "effort",
                        "levels": levels,
                        "default": default,
                        "raw": line,
                    },
                    doc.evidence(line, f"{mid} / At a glance / Reasoning"),
                )

        yield row


def parse_deprecations(doc, catalog_ids=None):
    """Parse retirement/deprecation notices strictly per SRS §3.7."""
    for section, _, rows in iter_tables(doc.text):
        sec_lower = section.lower()
        if not any(word in sec_lower for word in ("deprecat", "retire", "shutdown")):
            continue
        for cells, line in rows:
            raw_model = (
                cells.get("model")
                or cells.get("retired model")
                or cells.get("deprecated model")
                or cells.get("model id")
                or ""
            )
            mid_match = re.search(MODEL, raw_model)
            if not mid_match:
                continue
            mid = mid_match[0]
            row = fragment(mid, rank=5)
            proof = doc.evidence(line, f"{section} / {mid}")
            status_cell = cells.get("status", "").lower()
            status_text = status_cell or section.lower()
            if "retire" in status_text or "shut down" in status_text:
                put(row, "lifecycle", "retired", proof)
            elif "deprecat" in status_text:
                put(row, "lifecycle", "deprecated", proof)

            dep = {}
            for key_name, col_val in cells.items():
                if "model" in key_name or not any(
                    w in key_name for w in ("shutdown", "retire", "date")
                ):
                    continue
                target_field = (
                    "earliest_shutdown_date"
                    if "earliest" in key_name
                    else "confirmed_shutdown_date"
                )
                date_hit = DATE_TOKEN.search(col_val)
                parsed = parse_date(date_hit[0]) if date_hit else None
                if parsed:
                    dep.setdefault(target_field, []).append(("ok", parsed, proof))
                elif re.search(
                    r"\b(?:tbd|none|not announced|n/a)\b|^[—-]+$",
                    col_val.strip(),
                    re.IGNORECASE,
                ):
                    dep.setdefault(target_field, []).append(
                        ("not_published", None, proof)
                    )

            for key_name, col_val in cells.items():
                if key_name in (
                    "model",
                    "retired model",
                    "deprecated model",
                    "model id",
                ) or not any(
                    w in key_name
                    for w in ("replacement", "recommend", "migrat", "redirect", "rout")
                ):
                    continue
                ids = [m for m in dict.fromkeys(re.findall(MODEL, col_val)) if m != mid]
                has_routing = bool(ROUTING_ONLY.search(col_val))
                has_explicit_rec = bool(EXPLICIT_RECOMMENDATION.search(col_val))
                is_explicit = has_explicit_rec or (
                    ("replacement" in key_name or "recommend" in key_name)
                    and not has_routing
                )
                is_routing_only = has_routing and not has_explicit_rec
                if ids and is_explicit:
                    dep.setdefault("replacement_models", []).append(
                        (
                            "ok",
                            {"values": ids},
                            [{"model_id": target, "evidence": proof} for target in ids],
                        )
                    )
                elif is_routing_only or re.search(
                    r"\b(?:none|n/a|not announced)\b", col_val, re.IGNORECASE
                ):
                    dep.setdefault("replacement_models", []).append(
                        ("not_published", None, proof)
                    )

            if dep:
                row["deprecation"] = dep
            yield row


def combine(fragments):
    """Distribute shared pricing rules and resolve declared aliases purely."""
    catalog_text = {
        r["model_id"]: r
        for r in fragments
        if r.get("catalog") and r.get("values", {}).get("category") == "text"
    }
    standard_by_model = {
        r["model_id"]: [
            p
            for p in r.get("prices", [])
            if p.get("service_tier") == "standard"
            and p.get("region") is None
            and p.get("unit") == "per_1m_tokens"
        ]
        for r in fragments
        if r.get("standard_text_prices")
    }
    tool_rates = [r["tool_rate"] for r in fragments if "tool_rate" in r]
    batch_discounts = {
        r["model_id"]: r["batch_discount"]
        for r in fragments
        if "batch_discount" in r
    }
    priority = next(
        (r["priority_multiplier"] for r in fragments if "priority_multiplier" in r),
        None,
    )
    regional = {}
    for r in fragments:
        if "regional_multiplier" in r:
            regional.setdefault(r["model_id"], []).append(r["regional_multiplier"])

    # Map declared aliases (strictly from verified fragment values) -> canonical catalog model_id
    alias_to_canonical = {}
    for r in fragments:
        for alias in r.get("values", {}).get("aliases", []):
            if alias not in catalog_text:
                alias_to_canonical[alias] = r["model_id"]
    for r in fragments:
        mid = r["model_id"]
        if mid in alias_to_canonical and not r.get("catalog"):
            r["model_id"] = alias_to_canonical[mid]

    # Distribute tool rates, Batch (0.8x), Priority (2x), and US regional (1.1x)
    for mid, cat_row in catalog_text.items():
        derived = []
        for rate in tool_rates:
            derived.append(dict(rate))
        base_prices = standard_by_model.get(mid, [])
        if mid in batch_discounts:
            factor, raw_val, proof = batch_discounts[mid]
            for base in base_prices:
                derived.append(
                    {
                        **base,
                        "service_tier": "batch",
                        "region": None,
                        "amount_usd": scale_usd(base["amount_usd"], factor),
                        "raw_value": raw_val,
                        "raw_unit": "multiple_of_standard",
                        "evidence": proof,
                        "basis_evidence": base["evidence"],
                    }
                )
        if priority:
            factor, raw_val, proof = priority
            for base in base_prices:
                derived.append(
                    {
                        **base,
                        "service_tier": "priority",
                        "region": None,
                        "amount_usd": scale_usd(base["amount_usd"], factor),
                        "raw_value": raw_val,
                        "raw_unit": "multiple_of_standard",
                        "evidence": proof,
                        "basis_evidence": base["evidence"],
                    }
                )
        for region_code, factor, raw_val, proof in regional.get(mid, ()):
            for base in base_prices:
                derived.append(
                    {
                        **base,
                        "service_tier": "standard",
                        "region": region_code,
                        "amount_usd": scale_usd(base["amount_usd"], factor),
                        "raw_value": raw_val,
                        "raw_unit": "multiple_of_standard",
                        "evidence": proof,
                        "basis_evidence": base["evidence"],
                    }
                )
        if derived:
            cat_row.setdefault("prices", []).extend(derived)


_DETAIL_SOURCE_URL = re.compile(
    r"^https://docs\.grok\.com/developers/models/([a-zA-Z0-9][a-zA-Z0-9._-]*)\.md$"
)


def _xai_catalog_link(mid, model):
    for field in ("display_name", "model_id"):
        ev = (model.get("provenance") or {}).get(field) or {}
        src_url = ev.get("source_url") or ""
        if src_url != "https://docs.grok.com/developers/models.md":
            continue
        locator = ev.get("locator") or ""
        for match in DETAIL_LINK.finditer(ev.get("excerpt") or ""):
            slug = match[2].strip()
            if not re.fullmatch(MODEL, slug):
                continue
            if slug == mid or locator.endswith("/ Link"):
                return {
                    "url": f"https://docs.grok.com/developers/models/{slug}",
                    "kind": "page",
                    "basis": "catalog_link",
                    "base_url": src_url,
                }
    return None


def _xai_detail_sources(mid, sources):
    found = []
    for src in sources:
        url = src.get("url") or ""
        match = _DETAIL_SOURCE_URL.fullmatch(url)
        if (
            match
            and src.get("source") == "detail"
            and src.get("status") in (200, "200")
            and src.get("sha")
            and mid in (src.get("model_ids") or ())
        ):
            found.append((match[1], url, src["sha"]))
    return found


def _xai_declares_id(text, mid):
    body = strip_fences(text)
    for match in re.finditer(r"(?m)^-\s+\*\*([^*]+?):?\*\*:?\s*(.+?)\s*$", body):
        key = clean_label(match[1].rstrip(":"))
        if key in ("model name", "model id", "api model id"):
            return re.findall(MODEL, match[2].strip()) == [mid]
    return False


def needed_raw_shas(models, sources):
    shas = set()
    for mid, model in models.items():
        if _xai_catalog_link(mid, model):
            continue
        for _, _, sha in _xai_detail_sources(mid, sources):
            shas.add(sha)
    return shas


# The official HTML pages below list these exact model IDs even though the
# Markdown catalog currently renders the corresponding rows as plain text.
_VERIFIED_HTML_IDS = frozenset({
    "grok-4.3",
    "grok-4.5",
    "grok-4.6",
    "grok-4.20-0309-non-reasoning",
    "grok-4.20-0309-reasoning",
    "grok-4.20-multi-agent-0309",
    "grok-imagine-image",
    "grok-imagine-video",
    "grok-imagine-video-1.5-lite",
})


def resolve_model_pages(models, sources, raw_docs):
    result = {}
    for mid, model in models.items():
        cat = _xai_catalog_link(mid, model)
        if cat:
            result[mid] = {"candidates": [cat], "reason": ""}
            continue
        candidates = []
        seen = set()
        for slug, url, sha in _xai_detail_sources(mid, sources):
            if not _xai_declares_id(raw_docs.get(sha) or "", mid):
                continue
            target = f"https://docs.grok.com/developers/models/{slug}"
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
        if not candidates and mid in _VERIFIED_HTML_IDS:
            candidates.append({
                "url": f"https://docs.grok.com/developers/models/{mid}",
                "kind": "page",
                "basis": "verified_html",
            })
        result[mid] = {
            "candidates": candidates,
            "reason": "" if candidates else "no_model_page",
        }
    return result


def parse(source_id, raw_document):
    parsers = {
        "models": models,
        "index": index,
        "detail": detail,
        "pricing": pricing,
        "reasoning": reasoning,
        "announcement": announcement,
        "deprecations": parse_deprecations,
    }
    return list(parsers[source_id](raw_document))
