"""Pure parser for Perplexity Agent API Markdown docs. No network or persistence."""

import re
from datetime import datetime
from decimal import Decimal

from core.models import FIELDS, normalize_amount, tokens

MODEL_ID_RE = re.compile(r"`([a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*)`")
BRACKET_RE = re.compile(
    r"(?<![A-Za-z0-9$.])(?:\\?\$|€|£|¥)?(\d+(?:\.\d+)?)\s*"
    r"\(\s*\\?(<=|>=|≤|≥|<|>)\s*([\d,]+)\s*([kKmM])?\s*\)"
)
PCT_OFF_RE = re.compile(r"(\d+(?:\.\d+)?)%\s+off\s+input", re.IGNORECASE)
PLAIN_NUM_RE = re.compile(r"^(?:\\?\$)?(\d+(?:\.\d+)?)$")
NON_USD_RE = re.compile(r"(€|£|¥|\b(?:EUR|GBP|CNY|RMB|JPY)\b)")
NON_USD_CODES = {"€": "EUR", "£": "GBP", "¥": "CNY"}
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
CONTEXT_RE = re.compile(
    r"([\d,]+)-token context window|context window of ([\d,]+)", re.IGNORECASE
)
OUTPUT_RE = re.compile(r"(?:returns\s+)?up to ([\d,]+) output tokens", re.IGNORECASE)
REASONING_RE = re.compile(
    r"accepts\s+([^.\n]+?)\s+reasoning effort", re.IGNORECASE
)
EFFECTIVE_TO_RE = re.compile(
    r"rates(?:\s+for\s+[^\n]*?)?\s+apply through\s+([A-Za-z]+ \d{1,2}, \d{4})\.",
    re.IGNORECASE,
)
TIER_RATE_RE = re.compile(
    r"`(flex|priority)` uses [^\n]*?at ([\d.]+)[×x] the listed token prices\.",
    re.IGNORECASE,
)
FLEX_EXCLUDED_RE = re.compile(
    r"list `flex`[^\n]*?`service_tier` to `flex` returns HTTP 400",
    re.IGNORECASE,
)


def fragment(mid, rank=0):
    return {"model_id": mid, "values": {}, "proof": {}, "rank": rank}


def put(row, key, value, proof):
    row["values"][key] = value
    row["proof"][key] = proof


def strip_quote(line):
    return re.sub(r"^(?:[ \t]*>[ \t]?)+", "", line).strip()


def clean_decimal(value):
    return format(Decimal(value).normalize(), "f")


def norm_header(raw):
    text = raw.replace("\\$", "$").strip().strip("*").strip()
    return re.sub(r"\s+", " ", text).lower()


def word_tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def detect_currency(raw, header=""):
    for text in (raw, header):
        if match := NON_USD_RE.search(text):
            sym = match[1]
            return NON_USD_CODES.get(sym, sym.upper())
    return "USD"


def iso_date(raw):
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw.strip(), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def iter_tables(raw_lines):
    """Yield (cells_by_norm_header, orig_headers_by_norm, raw_line) for markdown tables."""
    i = 0
    total = len(raw_lines)
    while i + 2 < total:
        s0 = strip_quote(raw_lines[i])
        s1 = strip_quote(raw_lines[i + 1])
        if (
            s0.startswith("|")
            and s0.endswith("|")
            and s1.startswith("|")
            and re.fullmatch(r"[\s|:-]+", s1)
        ):
            orig = [part.strip() for part in s0.strip("|").split("|")]
            fields = [norm_header(part) for part in orig]
            orig_map = dict(zip(fields, orig, strict=True))
            i += 2
            while i < total:
                raw = raw_lines[i]
                stripped = strip_quote(raw)
                if not (stripped.startswith("|") and stripped.endswith("|")):
                    break
                cells = [part.strip() for part in stripped.strip("|").split("|")]
                if len(cells) == len(fields):
                    yield dict(zip(fields, cells, strict=True)), orig_map, raw
                i += 1
        else:
            i += 1


def iter_sentences(raw_line):
    """Yield verbatim sentence substrings from a single raw markdown line."""
    content_start = len(raw_line) - len(raw_line.lstrip(" \t>"))
    content = raw_line[content_start:]
    if not content:
        return
    pos = 0
    for match in re.finditer(r"(?<=[.!?])\s+(?=[A-Z`])", content):
        part = content[pos : match.start()].strip()
        if part:
            yield part
        pos = match.end()
    tail = content[pos:].strip()
    if tail:
        yield tail


def extract_section(text, heading_prefix):
    """Return lines strictly inside a level-2 Markdown section (up to the next ##)."""
    lines = text.splitlines()
    start = None
    for idx, line in enumerate(lines):
        if line.strip() == heading_prefix:
            start = idx + 1
            break
    if start is None:
        return []
    end = len(lines)
    for idx in range(start, len(lines)):
        if lines[idx].startswith("## "):
            end = idx
            break
    return lines[start:end]


def extract_subsection(lines, heading_prefix):
    """Return lines strictly inside a level-3 Markdown section (up to next ###/##)."""
    start = None
    for idx, line in enumerate(lines):
        if line.strip() == heading_prefix:
            start = idx + 1
            break
    if start is None:
        return []
    end = len(lines)
    for idx in range(start, len(lines)):
        if lines[idx].startswith(("### ", "## ")):
            end = idx
            break
    return lines[start:end]


def split_tabs(lines):
    """Split Available Models lines into (tab_name, tab_lines) blocks."""
    tabs = []
    current_name = None
    current_lines = []
    for line in lines:
        if match := re.match(r"^\s*>\s*\[tab\]\s*(.+?)\s*$", line):
            if current_name is not None:
                tabs.append((current_name, current_lines))
            current_name = match[1]
            current_lines = []
        elif current_name is not None:
            current_lines.append(line)
    if current_name is not None:
        tabs.append((current_name, current_lines))
    if not tabs and lines:
        return [("Available Models", lines)]
    return tabs


def name_matches_slug(phrase, mid):
    """True if phrase's alphanumeric tokens specifically identify mid (no family-only match)."""
    provider, slug = mid.split("/", 1)
    slug_toks = word_tokens(slug)
    phrase_toks = word_tokens(phrase)
    if not phrase_toks or phrase_toks[-1] == "models":
        return False
    return phrase_toks == slug_toks or phrase_toks == [provider, *slug_toks]


def find_display_name(mid, docs_cell, row_line, tab_lines, doc, tab_name, single_in_tab):
    """Extract a verbatim display name from the Docs link, tab prose, or model_id."""
    if link := LINK_RE.search(docs_cell or ""):
        link_text = link[1].strip()
        if name_matches_slug(link_text, mid):
            return link_text, doc.evidence(row_line, f"{tab_name} / {mid} / display_name")

    provider, slug = mid.split("/", 1)
    slug_toks = word_tokens(slug)
    sep = r"[\s.-]+"
    patterns = [
        re.compile(
            r"(?<![A-Za-z0-9/])"
            + re.escape(provider)
            + sep
            + sep.join(re.escape(tok) for tok in slug_toks)
            + r"(?![A-Za-z0-9/])",
            re.IGNORECASE,
        ),
        re.compile(
            r"(?<![A-Za-z0-9/])"
            + sep.join(re.escape(tok) for tok in slug_toks)
            + r"(?![A-Za-z0-9/])",
            re.IGNORECASE,
        ),
    ]
    if single_in_tab and len(slug_toks) >= 4:
        # Match longest human prefix before checkpoint/size suffix (e.g. Nemotron 3.5 Super).
        for n in range(len(slug_toks) - 1, 2, -1):
            patterns.append(
                re.compile(
                    r"(?<![A-Za-z0-9/])"
                    + sep.join(re.escape(tok) for tok in slug_toks[:n])
                    + r"(?![A-Za-z0-9/])",
                    re.IGNORECASE,
                )
            )
    for pat in patterns:
        for raw in tab_lines:
            stripped = strip_quote(raw)
            if not stripped or stripped.startswith(("|", "[card]", "[!", "`")):
                continue
            for sentence in iter_sentences(raw):
                if match := pat.search(sentence):
                    start = match.start()
                    if start > 0 and sentence[start - 1] in ("/", "`", "-"):
                        continue
                    return match[0], doc.evidence(
                        sentence, f"{tab_name} / {mid} / display_name"
                    )

    return mid, doc.evidence(row_line, f"{tab_name} / {mid} / display_name")


def match_sentence_models(sentence, tab_models):
    """Find models in tab_models uniquely named by the sentence."""
    matched = []
    for mid in tab_models:
        provider, slug = mid.split("/", 1)
        slug_toks = word_tokens(slug)
        if f"`{mid}`" in sentence:
            matched.append(mid)
            continue
        sep = r"[\s.-]+"
        candidates = [
            sep.join(re.escape(tok) for tok in slug_toks),
            re.escape(provider) + sep + sep.join(re.escape(tok) for tok in slug_toks),
        ]
        if len(slug_toks) >= 4:
            candidates.append(sep.join(re.escape(tok) for tok in slug_toks[:3]))
        if any(
            re.search(rf"(?<![A-Za-z0-9/]){pat}(?![A-Za-z0-9/])", sentence, re.IGNORECASE)
            for pat in candidates
        ):
            matched.append(mid)
    return matched


def parse_tier_rules(doc):
    """Parse flex/priority multipliers and explicit flex-excluded models from ## Service tiers."""
    section_lines = extract_section(doc.text, "## Service tiers")
    multipliers = {}
    flex_excluded = set()
    for raw_line in section_lines:
        for sentence in iter_sentences(raw_line):
            if match := TIER_RATE_RE.search(sentence):
                tier = match[1].lower()
                multipliers[tier] = (
                    Decimal(match[2]),
                    doc.evidence(sentence, f"Service tiers / {tier}"),
                )
            if FLEX_EXCLUDED_RE.search(sentence):
                flex_excluded.update(MODEL_ID_RE.findall(sentence))
    return multipliers, flex_excluded


def parse_effective_to(doc):
    """Parse per-model pricing expiration dates (e.g. 'apply through December 31, 2026')."""
    expirations = {}
    for raw_line in doc.text.splitlines():
        for sentence in iter_sentences(raw_line):
            if match := EFFECTIVE_TO_RE.search(sentence):
                day = iso_date(match[1])
                if not day:
                    continue
                for mid in MODEL_ID_RE.findall(sentence):
                    expirations[mid] = (
                        day,
                        doc.evidence(sentence, f"Pricing / {mid} / effective_to"),
                    )
    return expirations


def make_price(
    *,
    component,
    amount_usd,
    currency,
    unit,
    raw_unit,
    raw_label,
    raw_value,
    service_tier,
    condition,
    evidence,
    effective_from=None,
    effective_to=None,
    basis_evidence=None,
    rank=0,
):
    entry = {
        "status": "ok",
        "component": component,
        "amount_usd": amount_usd,
        "currency": currency,
        "unit": unit,
        "raw_unit": raw_unit,
        "raw_label": raw_label,
        "raw_value": raw_value,
        "service_tier": service_tier,
        "region": None,
        "condition": condition,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "rank": rank,
        "evidence": evidence,
    }
    if basis_evidence is not None:
        entry["basis_evidence"] = basis_evidence
    return entry


def parse_token_cell(
    doc, raw_line, tab_name, mid, orig_header, raw_cell, component, eff_to, eff_proof
):
    """Parse a direct numeric or multi-bracket token pricing cell."""
    cleaned = raw_cell.strip()
    if not cleaned or cleaned in ("—", "-", "–"):
        return []
    currency = detect_currency(cleaned, orig_header)
    proof = doc.evidence(raw_line, f"{tab_name} / {mid} / {orig_header}")
    brackets = list(BRACKET_RE.finditer(cleaned))
    if brackets:
        out = []
        for match in brackets:
            raw_amt, op, bound, scale = match.groups()
            norm_op = op.replace("≤", "<=").replace("≥", ">=")
            mult = 1000 if scale and scale.lower() == "k" else 1_000_000 if scale else 1
            limit = int(bound.replace(",", "")) * mult
            amount, unit = normalize_amount(raw_amt, "per_1m_tokens")
            out.append(
                make_price(
                    component=component,
                    amount_usd=amount,
                    currency=currency,
                    unit=unit,
                    raw_unit="per_1m_tokens",
                    raw_label=orig_header,
                    raw_value=cleaned,
                    service_tier="standard",
                    condition={
                        "billing_tier": "paid",
                        "prompt_tokens": f"{norm_op}{limit}",
                    },
                    evidence=proof,
                    effective_to=eff_to,
                    basis_evidence=eff_proof,
                )
            )
        return out

    plain = PLAIN_NUM_RE.match(cleaned) or re.match(
        r"^(?:€|£|¥|EUR|GBP|CNY|RMB|JPY)\s*(\d+(?:\.\d+)?)$", cleaned
    )
    if plain:
        amount, unit = normalize_amount(plain[1], "per_1m_tokens")
        return [
            make_price(
                component=component,
                amount_usd=amount,
                currency=currency,
                unit=unit,
                raw_unit="per_1m_tokens",
                raw_label=orig_header,
                raw_value=cleaned,
                service_tier="standard",
                condition={"billing_tier": "paid"},
                evidence=proof,
                effective_to=eff_to,
                basis_evidence=eff_proof,
            )
        ]
    return []


def models(doc):
    section_lines = extract_section(doc.text, "## Available Models")
    if not section_lines:
        return
    tier_multipliers, flex_excluded = parse_tier_rules(doc)
    expirations = parse_effective_to(doc)
    column_map = (
        ("input", "input"),
        ("output", "output"),
        ("cache read", "cache_read"),
        ("cache write", "cache_write"),
    )

    for tab_name, tab_lines in split_tabs(section_lines):
        table_entries = list(iter_tables(tab_lines))
        single_in_tab = (
            sum(
                1
                for cells, _, _ in table_entries
                if MODEL_ID_RE.search(cells.get("model", ""))
            )
            == 1
        )
        tab_rows = {}
        for cells, orig_headers, raw_line in table_entries:
            model_cell = cells.get("model", "")
            mid_match = MODEL_ID_RE.search(model_cell)
            if not mid_match:
                continue
            mid = mid_match[1]
            row = fragment(mid, rank=1)
            row["catalog"] = True
            row_proof = doc.evidence(raw_line, f"{tab_name} / {mid}")
            row["proof"]["model_id"] = row_proof
            display_name, display_proof = find_display_name(
                mid,
                cells.get("docs", ""),
                raw_line,
                tab_lines,
                doc,
                tab_name,
                single_in_tab,
            )
            put(row, "display_name", display_name, display_proof)
            put(row, "category", "text", row_proof)
            put(row, "lifecycle", "ga", row_proof)

            eff_to, eff_proof = expirations.get(mid, (None, None))
            standard_prices = []
            pct_discounts = []
            for col_key, cell_val in cells.items():
                component = next(
                    (comp for prefix, comp in column_map if col_key.startswith(prefix)),
                    None,
                )
                if component is None:
                    continue
                orig_header = orig_headers[col_key]
                if pct := PCT_OFF_RE.search(cell_val):
                    pct_discounts.append(
                        (component, Decimal(pct[1]), orig_header, cell_val.strip())
                    )
                    continue
                standard_prices.extend(
                    parse_token_cell(
                        doc,
                        raw_line,
                        tab_name,
                        mid,
                        orig_header,
                        cell_val,
                        component,
                        eff_to,
                        eff_proof,
                    )
                )

            input_prices = [p for p in standard_prices if p["component"] == "input"]
            for component, pct_off, orig_header, raw_cell in pct_discounts:
                factor = (Decimal(100) - pct_off) / Decimal(100)
                proof = doc.evidence(raw_line, f"{tab_name} / {mid} / {orig_header}")
                for base in input_prices:
                    derived_amt = clean_decimal(Decimal(base["amount_usd"]) * factor)
                    standard_prices.append(
                        make_price(
                            component=component,
                            amount_usd=derived_amt,
                            currency=base["currency"],
                            unit=base["unit"],
                            raw_unit="multiple_of_input",
                            raw_label=orig_header,
                            raw_value=raw_cell,
                            service_tier="standard",
                            condition=dict(base["condition"]),
                            evidence=proof,
                            effective_from=base["effective_from"],
                            effective_to=base["effective_to"],
                            basis_evidence=base["evidence"],
                        )
                    )

            all_prices = list(standard_prices)
            tiers_cell = cells.get("service tiers", "")
            listed_tiers = set(re.findall(r"`([a-z0-9_-]+)`", tiers_cell.lower()))
            for tier_name in ("flex", "priority"):
                if tier_name not in listed_tiers or tier_name not in tier_multipliers:
                    continue
                mult, tier_proof = tier_multipliers[tier_name]
                extra_cond = (
                    {"note": "returns HTTP 400 (invalid request)"}
                    if tier_name == "flex" and mid in flex_excluded
                    else {}
                )
                for base in standard_prices:
                    derived_amt = clean_decimal(Decimal(base["amount_usd"]) * mult)
                    all_prices.append(
                        make_price(
                            component=base["component"],
                            amount_usd=derived_amt,
                            currency=base["currency"],
                            unit=base["unit"],
                            raw_unit="multiple_of_standard",
                            raw_label=base["raw_label"],
                            raw_value=f"{clean_decimal(mult)}× Standard",
                            service_tier=tier_name,
                            condition={**base["condition"], **extra_cond},
                            evidence=tier_proof,
                            effective_from=base["effective_from"],
                            effective_to=base["effective_to"],
                            basis_evidence=base["evidence"],
                        )
                    )

            row["prices"] = all_prices
            tab_rows[mid] = row

        # Extract per-model specs and reasoning published in tab prose/cards/notes.
        for raw_line in tab_lines:
            stripped = strip_quote(raw_line)
            if not stripped or stripped.startswith("|"):
                continue
            for sentence in iter_sentences(raw_line):
                ctx_match = CONTEXT_RE.search(sentence)
                out_match = OUTPUT_RE.search(sentence)
                if ctx_match or out_match:
                    targets = match_sentence_models(sentence, tab_rows)
                    if len(targets) == 1:
                        target = targets[0]
                        if ctx_match:
                            raw_ctx = ctx_match[1] or ctx_match[2]
                            put(
                                tab_rows[target],
                                "context_window",
                                tokens(raw_ctx),
                                doc.evidence(
                                    sentence, f"{tab_name} / {target} / context_window"
                                ),
                            )
                        if out_match:
                            put(
                                tab_rows[target],
                                "max_output_tokens",
                                tokens(out_match[1]),
                                doc.evidence(
                                    sentence,
                                    f"{tab_name} / {target} / max_output_tokens",
                                ),
                            )
                if r_match := REASONING_RE.search(sentence):
                    levels = list(
                        dict.fromkeys(re.findall(r"`([a-z0-9_-]+)`", r_match[1].lower()))
                    )
                    targets = match_sentence_models(sentence[: r_match.start()], tab_rows)
                    if levels and len(targets) == 1:
                        target = targets[0]
                        put(
                            tab_rows[target],
                            "reasoning",
                            {
                                "supported": True,
                                "control": "effort",
                                "levels": levels,
                                "default": None,
                                "raw": sentence,
                            },
                            doc.evidence(sentence, f"{tab_name} / {target} / reasoning"),
                        )

        for row in tab_rows.values():
            unpublished = [field for field in FIELDS if field not in row["values"]]
            if unpublished:
                row["unpublished"] = unpublished
            yield row


def parse_tool_name(tool_cell, desc_cell):
    """Map Agent API Tool Pricing row label + description to canonical condition dict."""
    plain_label = re.sub(r"[*`]", "", tool_cell).strip()
    backticked = re.findall(r"`([a-z0-9_-]+)`", tool_cell.lower())
    condition = {"billing_tier": "paid"}
    if "sdk web search" in plain_label.lower():
        condition["tool"] = "sandbox_sdk_web_search"
    elif backticked:
        condition["tool"] = backticked[0]
    else:
        slug = re.sub(r"[^a-z0-9]+", "_", plain_label.lower()).strip("_")
        if not slug:
            return None, None
        condition["tool"] = slug
    if st := re.search(r'`search_type:\s*"([a-z0-9_-]+)"`', desc_cell, re.IGNORECASE):
        condition["search_type"] = st[1].lower()
    return plain_label, condition


def pricing(doc):
    """Parse ONLY the Agent API -> Tool Pricing table from getting-started/pricing.md."""
    agent_lines = extract_section(doc.text, "## Agent API Pricing")
    tool_lines = extract_subsection(agent_lines, "### Tool Pricing")
    if not tool_lines:
        return
    tool_prices = []
    for cells, _, raw_line in iter_tables(tool_lines):
        tool_cell = cells.get("tool", "")
        price_cell = cells.get("price", "")
        desc_cell = cells.get("description", "")
        if not tool_cell or not price_cell:
            continue
        plain_label, condition = parse_tool_name(tool_cell, desc_cell)
        if not plain_label:
            continue
        currency = detect_currency(price_cell)
        amount_match = re.search(r"(?:\\?\$|€|£|¥)\s*([\d,]+(?:\.\d+)?)", price_cell)
        if not amount_match:
            continue
        raw_amount = amount_match[1].replace(",", "")
        low_price = price_cell.lower()
        if "20-minute block" in low_price:
            component = "other"
            raw_unit = "per_20m_block"
            condition["session_minutes"] = 20
        elif "1,000" in low_price or "1000" in low_price or "/1k" in low_price:
            component = "tool_call"
            raw_unit = "per_1k_calls"
        elif "invocation" in low_price or "call" in low_price:
            component = "tool_call"
            raw_unit = "per_call"
        else:
            continue
        amount, norm_unit = normalize_amount(raw_amount, raw_unit)
        tool_prices.append(
            make_price(
                component=component,
                amount_usd=amount,
                currency=currency,
                unit=norm_unit,
                raw_unit=raw_unit,
                raw_label=plain_label,
                raw_value=price_cell.replace("\\$", "$"),
                service_tier="standard",
                condition=condition,
                evidence=doc.evidence(
                    raw_line, f"Agent API Pricing / Tool Pricing / {plain_label}"
                ),
            )
        )
    if tool_prices:
        yield {"model_id": "", "shared_tools": True, "prices": tool_prices}


def combine(fragments):
    """Distribute shared Agent API tool pricing to all catalog models."""
    tools = [
        price
        for row in fragments
        if row.get("shared_tools")
        for price in row.get("prices", [])
    ]
    if not tools:
        return
    for row in fragments:
        if row.get("catalog"):
            row.setdefault("prices", []).extend(
                {**price, "condition": dict(price["condition"])} for price in tools
            )


_OWN_MODEL_LINK = re.compile(
    r"^(?:https://docs\.perplexity\.ai)?/docs/agent-api/models/([a-zA-Z0-9][a-zA-Z0-9._-]*)(?:#([a-zA-Z0-9][a-zA-Z0-9._-]*))?$"
)


def needed_raw_shas(models, sources):
    return set()


def resolve_model_pages(models, sources, raw_docs):
    result = {}
    for mid, model in models.items():
        candidates = []
        saw_external = False
        for field in ("model_id", "display_name"):
            ev = (model.get("provenance") or {}).get(field) or {}
            src_url = ev.get("source_url") or ""
            if src_url != "https://docs.perplexity.ai/docs/agent-api/models.md":
                continue
            for _, target in LINK_RE.findall(ev.get("excerpt") or ""):
                own = _OWN_MODEL_LINK.fullmatch(target)
                if own:
                    slug, frag = own[1], own[2]
                    url = f"https://docs.perplexity.ai/docs/agent-api/models/{slug}"
                    if frag:
                        url += f"#{frag}"
                    candidates.append(
                        {
                            "url": url,
                            "kind": "section" if frag else "page",
                            "basis": "catalog_link",
                            "base_url": src_url,
                        }
                    )
                elif target.startswith(("http://", "https://")) and not target.startswith(
                    "https://docs.perplexity.ai/"
                ):
                    saw_external = True
        if candidates:
            result[mid] = {"candidates": candidates, "reason": ""}
        else:
            result[mid] = {
                "candidates": [],
                "reason": "external_domain" if saw_external else "no_model_page",
            }
    return result


def parse(source_id, raw_document):
    parsers = {
        "models": models,
        "pricing": pricing,
    }
    return list(parsers[source_id](raw_document))
