"""DeepSeek API public English documentation parser. No network or persistence."""

import re
from itertools import pairwise

from bs4 import BeautifulSoup

from core.models import normalize_amount, tokens

TOKEN_BASE = 1024
MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
FOOTNOTE_REF = re.compile(r"\((\d+)\)\s*$")
TOKEN_COUNT_RE = re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\s*([kKmM])?\b")
EFFORT_NAME_RE = re.compile(r"\b(minimal|low|medium|high|xhigh|max|ultra)\b")
CURRENCY_SYMBOLS = {
    "$": "USD",
    "¥": "CNY",
    "￥": "CNY",
    "€": "EUR",
    "£": "GBP",
}
CURRENCY_CODES = {
    "USD": "USD",
    "CNY": "CNY",
    "RMB": "CNY",
    "EUR": "EUR",
    "GBP": "GBP",
    "JPY": "JPY",
    "HKD": "HKD",
    "元": "CNY",
}


def fragment(mid, rank=0):
    return {"model_id": mid, "values": {}, "proof": {}, "rank": rank}


def put(row, key, value, proof):
    row["values"][key] = value
    row["proof"][key] = proof


def clean_label(raw):
    text = FOOTNOTE_REF.sub("", raw.strip().strip("*` "))
    return re.sub(r"\s+", " ", text).strip().lower()


def strip_footnote(raw):
    text = raw.strip().strip("*` ")
    match = FOOTNOTE_REF.search(text)
    if match:
        return text[: match.start()].strip(), match[1]
    return text, None


def pipe_cells_with_spans(line):
    """Return list of (start, end, stripped_text) for each pipe-delimited cell."""
    cells = []
    # Find all '|' positions
    pipes = [m.start() for m in re.finditer(r"\|", line)]
    if len(pipes) < 2:
        return cells
    for left, right in pairwise(pipes):
        raw = line[left + 1 : right]
        stripped = raw.strip()
        if stripped:
            offset = raw.find(stripped)
            start = left + 1 + offset
            end = start + len(stripped)
        else:
            start = left + 1
            end = left + 1
        cells.append((start, end, stripped))
    return cells


def row_excerpt(line, col_idx, label_cols):
    """Slice a verbatim <=300-char excerpt from line containing the target cell."""
    spans = pipe_cells_with_spans(line)
    if col_idx >= len(spans):
        return line.strip()[:300]
    val_start, val_end, val_text = spans[col_idx]
    candidates = []
    if label_cols >= 2:
        c_start, _, c_text = spans[label_cols - 2]
        if c_text and c_text != spans[label_cols - 1][2]:
            candidates.append(c_start)
    if label_cols >= 1:
        c_start, _, c_text = spans[label_cols - 1]
        if c_text:
            candidates.append(c_start)
    if spans and spans[0][2]:
        candidates.append(spans[0][0])

    for start in candidates:
        if start <= val_start and val_end - start <= 300:
            excerpt = line[start:val_end].strip()
            if excerpt and val_text in excerpt and len(excerpt) <= 300:
                return excerpt

    if val_end - val_start <= 300:
        win_start = max(0, val_end - 300)
        excerpt = line[win_start:val_end].strip()
        if excerpt and val_text in excerpt and len(excerpt) <= 300:
            return excerpt
    return line[val_start : val_start + 300].strip()


def html_row_excerpt(raw_tr, cell_text):
    """Return a verbatim <=300-char excerpt from raw_tr containing cell_text."""
    stripped = raw_tr.strip()
    if len(stripped) <= 300:
        return stripped
    idx = stripped.find(cell_text)
    if idx != -1:
        end = idx + len(cell_text)
        start = max(0, end - 300)
        return stripped[start:end].strip()
    return stripped[:300].strip()


def extract_markdown_model_tables(text):
    """Parse transposed Markdown Model Details tables (models as columns)."""
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if not lines[i].lstrip().startswith("|"):
            i += 1
            continue
        block = []
        while i < len(lines) and lines[i].lstrip().startswith("|"):
            block.append(lines[i])
            i += 1
        if len(block) < 3:
            continue
        if not re.fullmatch(r"[\s|:-]+", block[1].strip()):
            continue
        header_spans = pipe_cells_with_spans(block[0])
        header_texts = [item[2] for item in header_spans]
        if not header_texts or clean_label(header_texts[0]) != "model":
            continue
        label_cols = 0
        while label_cols < len(header_texts) and (
            clean_label(header_texts[label_cols]) in {"model", ""}
        ):
            label_cols += 1
        if label_cols == 0 or label_cols >= len(header_texts):
            continue
        model_cols = []
        for col_idx in range(label_cols, len(header_texts)):
            mid, fn_ref = strip_footnote(header_texts[col_idx])
            if mid and MODEL_ID_RE.fullmatch(mid):
                model_cols.append((col_idx, mid, fn_ref, block[0]))
        if not model_cols:
            continue

        prev_labels = [""] * label_cols
        body_rows = []
        for raw_line in block[2:]:
            spans = pipe_cells_with_spans(raw_line)
            if len(spans) <= label_cols:
                continue
            row_labels = []
            for c in range(label_cols):
                text_c = spans[c][2]
                if text_c:
                    prev_labels[c] = text_c
                    row_labels.append(text_c)
                else:
                    row_labels.append(prev_labels[c])
            cells = [item[2] for item in spans]
            body_rows.append((tuple(row_labels), cells, raw_line, False))
        yield label_cols, model_cols, body_rows


def extract_html_model_tables(text):
    """Fallback parser for HTML transposed tables with explicit colspan/rowspan."""
    for table_match in re.finditer(
        r"<table\b[^>]*>.*?</table>", text, re.IGNORECASE | re.DOTALL
    ):
        table_html = table_match[0]
        raw_trs = [
            m[0]
            for m in re.finditer(
                r"<tr\b[^>]*>.*?</tr>", table_html, re.IGNORECASE | re.DOTALL
            )
        ]
        soup = BeautifulSoup(table_html, "html.parser")
        tr_tags = soup.find_all("tr")
        if len(tr_tags) < 2:
            continue
        grid = []
        rowspans = {}
        for r_idx, tr in enumerate(tr_tags):
            raw_tr = raw_trs[r_idx] if r_idx < len(raw_trs) else str(tr)
            row = []
            c_idx = 0
            for cell in tr.find_all(["th", "td"], recursive=False):
                while (r_idx, c_idx) in rowspans:
                    row.append(rowspans.pop((r_idx, c_idx)))
                    c_idx += 1
                colspan = max(1, int(cell.get("colspan", 1)))
                rowspan = max(1, int(cell.get("rowspan", 1)))
                val = " ".join(cell.get_text(" ", strip=True).split())
                for dc in range(colspan):
                    row.append(val)
                    for dr in range(1, rowspan):
                        rowspans[(r_idx + dr, c_idx + dc)] = val
                c_idx += colspan
            while (r_idx, c_idx) in rowspans:
                row.append(rowspans.pop((r_idx, c_idx)))
                c_idx += 1
            grid.append((row, raw_tr))

        header_row, header_raw = grid[0]
        if not header_row or clean_label(header_row[0]) != "model":
            continue
        label_cols = 0
        while label_cols < len(header_row) and clean_label(header_row[label_cols]) in {
            "model",
            "",
        }:
            label_cols += 1
        if label_cols == 0 or label_cols >= len(header_row):
            continue
        model_cols = []
        for col_idx in range(label_cols, len(header_row)):
            mid, fn_ref = strip_footnote(header_row[col_idx])
            if mid and MODEL_ID_RE.fullmatch(mid):
                model_cols.append((col_idx, mid, fn_ref, header_raw))
        if not model_cols:
            continue
        body_rows = [
            (tuple(cells[:label_cols]), cells, raw_tr, True)
            for cells, raw_tr in grid[1:]
            if len(cells) > label_cols
        ]
        yield label_cols, model_cols, body_rows


def parse_token_value(raw):
    match = TOKEN_COUNT_RE.search(raw)
    if not match:
        return None
    combined = match[1] + (match[2] or "")
    return tokens(combined, TOKEN_BASE)


def parse_price_cell(raw, fallback_currency=None):
    """Parse a price cell into (currency, amount_str). Never convert currencies."""
    text = raw.strip().strip("*` ")
    if not text or text.lower() in {"-", "—", "n/a", "none", "free"}:
        return None

    # Leading currency symbol: $0.15, ¥2.00, ￥2.00, €0.50, £0.40
    sym = re.match(r"^([$¥￥€£])\s*(\d+(?:\.\d+)?)\b", text)
    if sym:
        return CURRENCY_SYMBOLS[sym[1]], sym[2]

    # Leading currency code: USD 0.15, CNY 2.00, RMB 2, EUR 0.50
    code_pre = re.match(
        r"^(USD|CNY|RMB|EUR|GBP|JPY|HKD)\s*(\d+(?:\.\d+)?)\b",
        text,
        re.IGNORECASE,
    )
    if code_pre:
        return CURRENCY_CODES[code_pre[1].upper()], code_pre[2]

    # Trailing currency code or Chinese Yuan symbol: 2.00 CNY, 2.00 RMB, 2.00 元
    code_post = re.match(
        r"^(\d+(?:\.\d+)?)\s*(?:(USD|CNY|RMB|EUR|GBP|JPY|HKD)\b|(元))",
        text,
        re.IGNORECASE,
    )
    if code_post:
        unit_tok = code_post[2] or code_post[3]
        key = unit_tok if unit_tok == "元" else unit_tok.upper()
        return CURRENCY_CODES[key], code_post[1]

    # Bare number only if row/header declares a non-USD currency (never fabricate USD)
    bare = re.fullmatch(r"(\d+(?:\.\d+)?)", text)
    if bare and fallback_currency and fallback_currency != "USD":
        return fallback_currency, bare[1]
    return None


def detect_non_usd_context(text):
    """Detect if the pricing table or header explicitly declares a non-USD currency."""
    if re.search(r"[¥￥元]|\b(?:CNY|RMB)\b", text):
        return "CNY"
    if re.search(r"€|\bEUR\b", text):
        return "EUR"
    if re.search(r"£|\bGBP\b", text):
        return "GBP"
    return None


def parse_time_window_footnote(doc):
    """Extract peak schedule & Chinese public holiday off-peak exception footnote."""
    for line in doc.text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if re.search(r"peak hours", stripped, re.IGNORECASE) and re.search(
            r"off-peak", stripped, re.IGNORECASE
        ):
            windows = [
                re.sub(r"\s*[-–—]\s*", "-", m)
                for m in re.findall(r"\d{2}:\d{2}\s*[-–—]\s*\d{2}:\d{2}", stripped)
            ]
            tz = "UTC" if re.search(r"\bUTC\b", stripped) else ""
            days = (
                "Mon-Fri"
                if re.search(
                    r"Monday\s+through\s+Friday|Mon[-–—]Fri", stripped, re.IGNORECASE
                )
                else ""
            )
            holiday = bool(
                re.search(r"Chinese\s+public\s+holidays?", stripped, re.IGNORECASE)
            )
            weekends = bool(re.search(r"weekends?", stripped, re.IGNORECASE))
            peak_parts = [" & ".join(windows)]
            if tz:
                peak_parts.append(tz)
            if days:
                peak_parts.append(days)
            schedule = " ".join(p for p in peak_parts if p)
            if holiday:
                schedule += " excl. Chinese public holidays"
            off_notes = []
            if weekends:
                off_notes.append("weekends")
            if holiday:
                off_notes.append("Chinese public holidays")
            if off_notes:
                schedule += "; " + " & ".join(off_notes) + " off-peak"
            if not schedule:
                schedule = stripped[:200]
            excerpt = stripped[:300]
            return schedule, doc.evidence(
                excerpt, "Pricing footnote / Peak & off-peak schedule"
            )
    return None, None


def parse_legacy_aliases(doc, model_ids):
    """Extract legacy routed aliases from pricing footnote (1) with verbatim proof."""
    found = {}
    for line in doc.text.splitlines():
        stripped = line.strip()
        if not re.search(r"legacy names?", stripped, re.IGNORECASE):
            continue
        target = next(
            (mid for mid in model_ids if f"`{mid}`" in stripped or mid in stripped),
            None,
        )
        if not target:
            continue
        legacy_match = re.search(
            r"The legacy names? [^\r\n]+", stripped, re.IGNORECASE
        )
        if not legacy_match:
            continue
        sentence = legacy_match[0].strip()
        if len(sentence) > 300:
            sentence = sentence[:300].strip()
        aliases = [
            alias
            for alias in re.findall(r"`([A-Za-z0-9][A-Za-z0-9._:/-]*)`", sentence)
            if alias != target and MODEL_ID_RE.fullmatch(alias)
        ]
        if aliases:
            found[target] = (
                list(dict.fromkeys(aliases)),
                doc.evidence(sentence, f"Pricing footnote / {target} legacy aliases"),
            )
    return found


def classify_pricing_row(labels):
    """Map transposed row label columns to (component, raw_unit, time_window, raw_label)."""
    joined = " | ".join(dict.fromkeys(part for part in labels if part))
    lower_parts = [clean_label(part) for part in labels]
    if not lower_parts or not lower_parts[0].startswith("pricing"):
        return None
    metric = lower_parts[1] if len(lower_parts) >= 2 else ""
    window_raw = lower_parts[2] if len(lower_parts) >= 3 else ""

    if "cache hit" in metric or "cache read" in metric or "cached" in metric:
        component = "cache_read"
    elif "cache miss" in metric or "input" in metric:
        component = "input"
    elif "output" in metric:
        component = "output"
    else:
        return None

    raw_unit = "per_1k_tokens" if re.search(r"\b1k\b", metric) else "per_1m_tokens"
    if "off-peak" in window_raw or "off peak" in window_raw:
        time_window = "off_peak"
    elif "peak" in window_raw:
        time_window = "peak"
    else:
        time_window = None

    return component, raw_unit, time_window, joined


def pricing(doc):
    tables = list(extract_markdown_model_tables(doc.text))
    if not tables and "<table" in doc.text.lower():
        tables = list(extract_html_model_tables(doc.text))
    if not tables:
        return

    schedule_text, schedule_proof = parse_time_window_footnote(doc)
    fallback_currency = detect_non_usd_context(doc.text)

    for label_cols, model_cols, body_rows in tables:
        model_ids = [mid for _, mid, _, _ in model_cols]
        legacy_aliases = parse_legacy_aliases(doc, model_ids)

        rows_by_id = {}
        for col_idx, mid, _, header_raw in model_cols:
            is_html = header_raw.lstrip().startswith("<")
            header_excerpt = (
                html_row_excerpt(header_raw, mid)
                if is_html
                else row_excerpt(header_raw, col_idx, label_cols)
            )
            proof = doc.evidence(header_excerpt, f"Model Details / {mid}")
            row = fragment(mid, rank=1)
            row["catalog"] = True
            row["proof"]["model_id"] = proof
            put(row, "display_name", mid, proof)
            put(row, "category", "text", proof)
            put(row, "lifecycle", "ga", proof)
            row["prices"] = []
            if mid in legacy_aliases:
                aliases, alias_proof = legacy_aliases[mid]
                put(row, "aliases", aliases, alias_proof)
            rows_by_id[mid] = row

        for labels, cells, raw_line, is_html in body_rows:
            row_key = clean_label(labels[0]) if labels else ""
            pricing_info = classify_pricing_row(labels)

            for col_idx, mid, _, _ in model_cols:
                if col_idx >= len(cells):
                    continue
                cell = cells[col_idx]
                if not cell:
                    continue
                row = rows_by_id[mid]
                excerpt = (
                    html_row_excerpt(raw_line, cell)
                    if is_html
                    else row_excerpt(raw_line, col_idx, label_cols)
                )

                if row_key == "model version":
                    put(
                        row,
                        "display_name",
                        cell.strip("*` "),
                        doc.evidence(excerpt, f"Model Details / {mid} / MODEL VERSION"),
                    )
                elif row_key == "context length":
                    parsed = parse_token_value(cell)
                    if parsed:
                        put(
                            row,
                            "context_window",
                            parsed,
                            doc.evidence(
                                excerpt, f"Model Details / {mid} / CONTEXT LENGTH"
                            ),
                        )
                elif row_key == "max output":
                    parsed = parse_token_value(cell)
                    if parsed:
                        put(
                            row,
                            "max_output_tokens",
                            parsed,
                            doc.evidence(
                                excerpt, f"Model Details / {mid} / MAX OUTPUT"
                            ),
                        )
                elif row_key == "thinking mode":
                    if "thinking_mode" in cell.lower():
                        row["_uses_thinking_guide"] = True
                elif pricing_info is not None:
                    component, raw_unit, time_window, raw_label = pricing_info
                    parsed_price = parse_price_cell(cell, fallback_currency)
                    if not parsed_price:
                        continue
                    currency, amount_raw = parsed_price
                    amount_str, norm_unit = normalize_amount(amount_raw, raw_unit)
                    condition = {"billing_tier": "paid"}
                    if time_window:
                        condition["time_window"] = time_window
                        if schedule_text:
                            condition["time_window_schedule"] = schedule_text
                    entry = {
                        "status": "ok",
                        "component": component,
                        "amount_usd": amount_str,
                        "currency": currency,
                        "unit": norm_unit,
                        "raw_unit": raw_unit,
                        "raw_label": raw_label,
                        "raw_value": cell,
                        "service_tier": "standard",
                        "region": None,
                        "condition": condition,
                        "effective_from": None,
                        "effective_to": None,
                        "rank": 1,
                        "evidence": doc.evidence(
                            excerpt, f"Pricing / {mid} / {raw_label}"
                        ),
                    }
                    if time_window and schedule_proof:
                        entry["basis_evidence"] = schedule_proof
                    row["prices"].append(entry)

        yield from rows_by_id.values()


def thinking(doc):
    """Parse reasoning effort levels, default, toggle, and alias mappings."""
    effort_line = None
    levels = []
    toggle_supported = False

    for line in doc.text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [item[2] for item in pipe_cells_with_spans(line)]
        if not cells:
            continue
        first = clean_label(cells[0])
        if first.startswith("thinking mode toggle"):
            if re.search(r"enabled/disabled|disables thinking", line, re.IGNORECASE):
                toggle_supported = True
        elif first.startswith("thinking effort control"):
            effort_line = line
            # OpenAI / Anthropic columns declare actual thinking levels: low/high/max
            match = re.search(
                r'"(?:reasoning_effort|effort)"\s*:\s*"([^"]+)"', line
            )
            if match:
                levels = [
                    lvl.lower()
                    for lvl in EFFORT_NAME_RE.findall(match[1].lower())
                    if lvl.lower() != "none"
                ]
                levels = list(dict.fromkeys(levels))

    # Extract effort alias mapping table (Requested effort | Actual mapped effort)
    effort_aliases = {}
    actual_from_map = []
    lines = doc.text.splitlines()
    for idx, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            continue
        cells = [clean_label(item[2]) for item in pipe_cells_with_spans(line)]
        if cells == ["requested effort", "actual mapped effort"]:
            for body_line in lines[idx + 2 :]:
                if not body_line.lstrip().startswith("|"):
                    break
                row_cells = [
                    clean_label(item[2]) for item in pipe_cells_with_spans(body_line)
                ]
                if len(row_cells) == 2 and all(row_cells):
                    req, actual = row_cells
                    if actual not in actual_from_map:
                        actual_from_map.append(actual)
                    if req != actual:
                        effort_aliases[req] = actual
            break

    if not levels and actual_from_map:
        levels = actual_from_map

    default_match = re.search(
        r"\(1\)\s*Thinking mode is enabled by default,\s*with the default effort being\s*`(\w+)`[^\r\n]*",
        doc.text,
        re.IGNORECASE,
    )
    default = default_match[1].lower() if default_match else None
    default_line = default_match[0].strip() if default_match else None

    if not levels:
        return

    # Build a verbatim <=300-char excerpt covering both effort control & default
    excerpt = None
    if effort_line and default_line:
        e_idx = doc.text.find(effort_line)
        d_idx = doc.text.find(default_line)
        if e_idx != -1 and d_idx != -1 and d_idx >= e_idx:
            span = doc.text[e_idx : d_idx + len(default_line)].strip()
            if len(span) <= 300:
                excerpt = span
    if not excerpt:
        excerpt = (default_line or effort_line or "").strip()[:300]

    proof = doc.evidence(excerpt, "Thinking Mode / Toggle and Effort Control")
    value = {
        "supported": True,
        "control": "effort",
        "levels": levels,
        "default": default if default in levels else None,
        "toggle_supported": toggle_supported,
        "aliases": effort_aliases,
        "raw": excerpt,
    }

    named_models = list(
        dict.fromkeys(
            re.findall(
                r"(?m)^-\s*`(deepseek-[A-Za-z0-9._-]+)`:", doc.text
            )
        )
    )
    for mid in named_models:
        row = fragment(mid, rank=2)
        put(row, "reasoning", value, proof)
        yield row
    yield {"model_id": "", "_thinking_guide": (value, proof)}


def chat_completion(doc):
    """Parse max_output_tokens defaults by mode from Chat Completions API schema."""
    model_section = re.search(
        r"\*\*`model`\*\*.*?(?=\n\s*-\s*\*\*`|\Z)", doc.text, re.DOTALL
    )
    model_ids = []
    if model_section:
        enum_match = re.search(r"`enum`:\s*`\[([^\]]+)\]`", model_section[0])
        if enum_match:
            model_ids = [
                mid
                for mid in re.findall(r'"([A-Za-z0-9][A-Za-z0-9._:/-]*)"', enum_match[1])
                if MODEL_ID_RE.fullmatch(mid)
            ]

    max_section = re.search(
        r"\*\*`max_tokens`\*\*.*?(?=\n\s*-\s*\*\*`|\Z)", doc.text, re.DOTALL
    )
    if not max_section:
        return

    sentence_match = re.search(
        r"The value must be between 1 and [^\r\n]*?When not set,\s*the default is [^\r\n]*?\)\.",
        max_section[0],
    )
    if not sentence_match:
        sentence_match = re.search(
            r"When not set,\s*the default is [^\r\n.]+(?:\([^\r\n)]+\))?\.",
            max_section[0],
        )
    if not sentence_match:
        return

    sentence = sentence_match[0].strip()
    if len(sentence) > 300:
        sentence = sentence[:300].strip()

    non_think = re.search(
        r"default is\s+(\d[\d,]*[kKmM]?)\s+in non-thinking mode",
        sentence,
        re.IGNORECASE,
    )
    think = re.search(
        r"(\d[\d,]*[kKmM]?)\s+in thinking mode", sentence, re.IGNORECASE
    )
    think_max = re.search(
        r"\((\d[\d,]*[kKmM]?)\s+with\s+`?reasoning_effort`?\s+set to\s+`?max`?\)",
        sentence,
        re.IGNORECASE,
    )
    if not think:
        return

    thinking_default = tokens(think[1], TOKEN_BASE)["value"]
    proof = doc.evidence(sentence, "CreateChatCompletionRequest / max_tokens")
    modes = {}
    if non_think:
        modes["non_thinking_default"] = {
            "value": tokens(non_think[1], TOKEN_BASE)["value"],
            "evidence": proof,
        }
    modes["thinking_default"] = {"value": thinking_default, "evidence": proof}
    if think_max:
        modes["thinking_max_effort_default"] = {
            "value": tokens(think_max[1], TOKEN_BASE)["value"],
            "evidence": proof,
        }

    for mid in model_ids:
        row = fragment(mid, rank=2)
        row["max_output_default"] = (thinking_default, proof)
        row["modes"] = modes
        yield row
    yield {"model_id": "", "_chat_max_output": (thinking_default, modes, proof)}


def updates(doc):
    """Parse changelog for checkpoint routing aliases and GA confirmations."""
    # Routing announcement for deepseek-flash legacy names (SRS §3.7: routing != shutdown)
    for line in doc.text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        route_match = re.search(
            r"Change the model name to `([A-Za-z0-9._-]+)`[^\r\n]*?"
            r"model names? (`[A-Za-z0-9._-]+`(?:(?:,\s*|\s+and\s+)`[A-Za-z0-9._-]+`)*)"
            r"\s+are temporarily routed[^.\r\n]*\.?",
            stripped,
        )
        if route_match:
            target = route_match[1]
            excerpt = route_match[0].strip()[:300]
            aliases = [
                alias
                for alias in re.findall(r"`([A-Za-z0-9._-]+)`", route_match[2])
                if alias != target and MODEL_ID_RE.fullmatch(alias)
            ]
            if aliases and all(a in excerpt for a in aliases):
                row = fragment(target, rank=0)
                put(
                    row,
                    "aliases",
                    list(dict.fromkeys(aliases)),
                    doc.evidence(excerpt, f"Change Log / {target} legacy routing"),
                )
                yield row

        ga_match = re.search(
            r"The GA release of [^\r\n]*?set the model name to `([A-Za-z0-9._-]+)`",
            stripped,
        )
        if ga_match:
            mid = ga_match[1]
            excerpt = stripped[:300]
            if mid in excerpt:
                row = fragment(mid, rank=0)
                put(
                    row,
                    "lifecycle",
                    "ga",
                    doc.evidence(excerpt, f"Change Log / {mid} GA release"),
                )
                yield row


def combine(fragments):
    """Attach guide-level thinking and max_tokens defaults to catalog models."""
    thinking_guide = next(
        (r["_thinking_guide"] for r in fragments if "_thinking_guide" in r), None
    )
    chat_max = next(
        (r["_chat_max_output"] for r in fragments if "_chat_max_output" in r), None
    )
    has_reasoning = {
        r["model_id"]
        for r in fragments
        if r.get("model_id") and "reasoning" in r.get("values", {})
    }
    has_output_default = {
        r["model_id"]
        for r in fragments
        if r.get("model_id") and "max_output_default" in r
    }

    for row in fragments:
        mid = row.get("model_id")
        uses_thinking = row.pop("_uses_thinking_guide", False)
        row.pop("_thinking_guide", None)
        row.pop("_chat_max_output", None)
        if not row.get("catalog") or not mid:
            continue
        if uses_thinking and thinking_guide and mid not in has_reasoning:
            value, proof = thinking_guide
            put(row, "reasoning", value, proof)
            has_reasoning.add(mid)
        if chat_max and mid not in has_output_default:
            default_val, modes, proof = chat_max
            row["max_output_default"] = (default_val, proof)
            row["modes"] = modes
            has_output_default.add(mid)


_OWN_MODEL_LINK = re.compile(
    r"\[[^\]]+\]\(((?:https://api-docs\.deepseek\.com)?/models/([a-zA-Z0-9][a-zA-Z0-9._-]*)(?:#([a-zA-Z0-9][a-zA-Z0-9._-]*))?)\)"
)


def needed_raw_shas(models, sources):
    return set()


def resolve_model_pages(models, sources, raw_docs):
    result = {}
    for mid, model in models.items():
        candidates = []
        for field in ("model_id", "display_name"):
            ev = (model.get("provenance") or {}).get(field) or {}
            src_url = ev.get("source_url") or ""
            if not src_url.startswith("https://api-docs.deepseek.com/"):
                continue
            match = _OWN_MODEL_LINK.search(ev.get("excerpt") or "")
            if match:
                slug, frag = match[2], match[3]
                url = f"https://api-docs.deepseek.com/models/{slug}"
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
        result[mid] = {
            "candidates": candidates,
            "reason": "" if candidates else "shared_pricing_table",
        }
    return result


def parse(source_id, raw_document):
    parsers = {
        "pricing": pricing,
        "thinking": thinking,
        "chat_completion": chat_completion,
        "updates": updates,
    }
    return list(parsers[source_id](raw_document))
