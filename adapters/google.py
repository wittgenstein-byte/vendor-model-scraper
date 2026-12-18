"""Google AI Studio public documentation. No network or database access."""

import re
from datetime import datetime
from decimal import Decimal
from html import unescape

from bs4 import BeautifulSoup

from core.models import normalize_amount, tokens


def fragment(mid, rank=0):
    return {"model_id": mid, "values": {}, "proof": {}, "links": [], "rank": rank}


def put(row, field, value, proof):
    row["values"][field] = value
    row["proof"][field] = proof


def table_rows(table):
    for match in re.finditer(
        r"<tr\b[^>]*>(.*?)</tr>", table, re.IGNORECASE | re.DOTALL
    ):
        cells = re.findall(
            r"<t[hd]\b[^>]*>(.*?)</t[hd]>", match[1], re.IGNORECASE | re.DOTALL
        )
        yield [c.strip() for c in cells]


def catalog(doc):
    seen = set()
    text = doc.text.split("## Previous models")[0]
    for cells in table_rows(text):
        if len(cells) < 2:
            continue
        link = re.search(
            r"\[([^\]]+)\]\((?:https://aistudio.google.com)?/docs/models/([\w.-]+)",
            cells[0],
        )
        if not link or "shut down" in cells[0].lower():
            continue
        for mid in re.findall(r"`([a-zA-Z0-9_./-]+)`", cells[-1]):
            if mid in seen or re.search(
                r"(?:live|tts|transcribe|audio|embedding|decision|lyria|robotics|research|antigravity)",
                mid,
            ):
                continue
            seen.add(mid)
            kind = (
                "image"
                if re.search("image|banana|imagen", mid)
                else "video"
                if re.search("genie|omni|veo", mid)
                else "text"
            )
            row = fragment(mid)
            row["catalog"] = True
            row["proof"]["model_id"] = doc.evidence(mid, "Endpoint")
            evidence = doc.evidence(cells[0], "Model")
            put(row, "display_name", link[1], evidence)
            put(row, "category", kind, evidence)
            if "preview" in mid:
                put(row, "lifecycle", "preview", row["proof"]["model_id"])
            row["links"].append(("detail", link[2]))
            yield row
    # Retain legacy IDs which the official catalog explicitly routes to a replacement.
    for match in re.finditer(
        r"`(gemini-[\w.-]+)`[^.]{0,40}is[\s>]+\[deprecated\][\s\S]{0,200}?automatically[\s>]+route to[\s\S]{0,40}?\[`(gemini-[\w.-]+)`\]",
        text,
    ):
        if match[1] not in seen and match[2] in seen:
            row = fragment(match[2])
            put(
                row,
                "aliases",
                [match[1]],
                doc.evidence(match[0], "Deprecated endpoint routing"),
            )
            yield row


def thinking(doc):
    for line in doc.text.splitlines():
        if not line.startswith("|"):
            continue
        cols = [s.strip().strip("`") for s in line.strip("|").split("|")]
        if len(cols) != 3 or not re.fullmatch(r"gemini-[\w.-]+", cols[0]):
            continue
        levels = [s.strip().lower() for s in cols[2].split(",")]
        default = re.search(r"\((\w+)\)", cols[1])
        row = fragment(cols[0], 2)
        put(
            row,
            "reasoning",
            {
                "supported": True,
                "control": "level",
                "levels": levels,
                "default": default[1].lower() if default else None,
                "raw": line,
            },
            doc.evidence(
                line, "Default Thinking / Levels Supported", "thinking-levels"
            ),
        )
        for mode in re.finditer(
            r"up to ([\d,]+) tokens for non-streaming calls on `([\w.-]+)`", doc.text
        ):
            if mode[2] == cols[0]:
                row["modes"] = {
                    "foreground_non_streaming_per_hop": {
                        "value": tokens(mode[1])["value"],
                        "evidence": doc.evidence(mode[0], "Foreground hop"),
                    }
                }
        yield row


def model_key(name):
    return re.sub(r"[^a-z0-9]", "", name.lower().removesuffix("-preview"))


def cutoff(doc, row, raw, table=False):
    mid = row["model_id"]
    if not table:
        title = re.search(r"<title[^>]*>([^<]+)", raw, re.IGNORECASE)
        if not title or model_key(re.split(r"\s+[-–—]\s+", title[1])[0]) != model_key(
            mid
        ):
            row["cutoff_reason"] = "ชื่อบน model card ไม่ตรงกับรุ่น"
            return
        raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    prefix = r"(?i)(?:knowledge cut[- ]?off|training data cutoff)(?: date)?(?: for (?P<model>[\w .-]+?))?\s*(?:is|was|:)\s*"
    pattern = (
        r"(?P<date>[A-Za-z]+\s+(?:\d{1,2},\s*)?\d{4}|\d{4}(?:-\d\d){0,2})(?![\w-])"
    )
    for match in re.finditer((r"^\s*" if table else prefix) + pattern, raw):
        if not table and match["model"] and model_key(match["model"]) != model_key(mid):
            continue
        original = match["date"]
        for fmt, output, precision in (
            ("%B %d, %Y", "%Y-%m-%d", "day"),
            ("%B %Y", "%Y-%m", "month"),
            ("%Y-%m-%d", "%Y-%m-%d", "day"),
            ("%Y-%m", "%Y-%m", "month"),
            ("%Y", "%Y", "year"),
        ):
            try:
                parsed = datetime.strptime(" ".join(original.split()), fmt)
            except ValueError:
                continue
            iso = parsed.strftime(output)
            if "2020" <= iso <= doc.at[:10]:
                value = {
                    "value": iso,
                    "precision": precision,
                    "kind": "training",
                    "raw": original,
                }
                evidence = doc.evidence(match[0], "Knowledge cutoff / " + mid)
                row.setdefault("cutoff_candidates", []).append((value, evidence))
                put(row, "knowledge_cutoff", {"values": [value]}, evidence)
                break
            row["cutoff_error"] = "V-08 วันที่ cutoff ไม่ถูกต้อง"
            break
        else:
            row["cutoff_error"] = "V-08 วันที่ cutoff ไม่ถูกต้อง"
    if row.get("cutoff_candidates"):
        return
    reviewed = {
        "gemini-3.1-flash-lite": "Gemini 3.1 Flash-Lite",
        "gemini-3.1-pro-preview": "Gemini 3.1 Pro",
    }
    if (
        not table
        and mid in reviewed
        and "Training Dataset" in raw
        and reviewed[mid] + " is based on Gemini 3 Pro" in raw
        and "Training Data Processing" in raw
        and not re.search(r"cut[- ]?off", raw, re.IGNORECASE)
    ):
        row["reviewed_card"] = True
    else:
        row["cutoff_reason"] = "ไม่พบวันที่ที่ยืนยันได้สำหรับรุ่นนี้"


def detail(doc):
    for mid in doc.model_ids:
        row = fragment(mid, 2)
        tables = re.findall(r"<table\b.*?</table>", doc.text, re.DOTALL)
        for table in tables:
            fields = {
                re.sub(r"\s+", " ", cells[0]).lower(): cells[1]
                for cells in table_rows(table)
                if len(cells) == 2
            }
            code = fields.get("model code", "")
            if not code or mid not in re.findall(r"`([\w.-]+)`", code):
                continue
            limits = next((v for k, v in fields.items() if "token limits" in k), "")
            for key, pattern in (
                ("context_window", r"Context window"),
                ("max_input_tokens", r"(?:Max(?:imum)? input|Input token limit)"),
                ("max_output_tokens", r"(?:Max(?:imum)? output|Output token limit)"),
            ):
                match = re.search(
                    r"(?:^|\n)\s*\*\*" + pattern + r"[^\n]*?\*\*\s*([\d,]+[kKmM]?)",
                    limits,
                    re.IGNORECASE,
                )
                if not match:
                    continue
                value = tokens(match[1])
                evidence = doc.evidence(match[0], "Token limits / " + key)
                if key == "max_output_tokens":
                    long = re.search(
                        r"up to ([\d,]+).*?long decode", limits, re.IGNORECASE
                    )
                    if long:
                        cap = value["value"]
                        total = tokens(long[1])["value"]
                        value = {
                            "value": total,
                            "default": cap,
                            "by_mode": {
                                "synchronous_default": cap,
                                "long_decode": total,
                            },
                        }
                        evidence = doc.evidence(
                            limits[match.start() :], "Token limits / Max output"
                        )
                put(row, key, value, evidence)
            if (
                "unified input and output" in limits.lower()
                and "max_input_tokens" not in row["values"]
            ):
                row["unpublished"] = ["max_input_tokens"]
            row["reviewed_detail"] = bool(
                limits
                and "versions" in fields
                and not re.search(r"cut[- ]?off", table, re.IGNORECASE)
            )
            if (
                "max_input_tokens" in row["values"]
                and "max_output_tokens" in row["values"]
                and "context_window" not in row["values"]
                and "context" not in limits.lower()
            ):
                row.setdefault("unpublished", []).append("context_window")
            for key, val in fields.items():
                if "cutoff" in key or "cut-off" in key:
                    cutoff(doc, row, val, table=True)
                if "model card" in key and not re.search(
                    r"image|banana|genie|omni|veo", mid
                ):
                    card = re.search(
                        r"https://deepmind\.google/models/model-cards/([\w.-]+)/", val
                    )
                    if card:
                        row["links"].append(("card", card[1]))
                if "versions" in key:
                    for version in re.finditer(r"Preview:\s*\[`([\w.-]+)`\]", val):
                        code = version[1]
                        heading = re.search(
                            r"(?m)^### " + re.escape(code) + r"\s", doc.text
                        )
                        if code in doc.model_ids or not heading:
                            continue
                        extra = fragment(code)
                        extra["catalog"] = True
                        proof = doc.evidence(version[0], "Versions / Preview")
                        extra["proof"]["model_id"] = proof
                        put(
                            extra,
                            "display_name",
                            code,
                            doc.evidence(heading[0], "Endpoint"),
                        )
                        put(extra, "lifecycle", "preview", proof)
                        put(extra, "category", "text", proof)
                        if code.endswith("-customtools"):
                            extra["scope_parent"] = mid
                            extra["reviewed_detail"] = row[
                                "reviewed_detail"
                            ] and not re.search(r"cut[- ]?off", doc.text, re.IGNORECASE)
                        yield extra
                    aliases = [
                        a for a in re.findall(r"`([\w.-]+-latest)`", val) if a != mid
                    ]
                    if aliases:
                        put(row, "aliases", aliases, doc.evidence(val, "Versions"))
                    if re.search(r"(?i)Stable:\s*`" + re.escape(mid) + r"`", val):
                        put(row, "lifecycle", "ga", doc.evidence(val, "Versions"))
        if not row["values"] and not row["links"]:
            row["problem"] = "ไม่พบตาราง Model code ตรงกับ ID"
        if len(doc.model_ids) == 1 and "## Pricing" in doc.text:
            row["prices"] = list(
                prices(doc, doc.text.split("## Pricing", 1)[1], "pricing", 1)
            )
        yield row


def deprecations(doc):
    pre = BeautifulSoup(doc.text, "html.parser").select_one("noscript pre")
    for cells in table_rows(pre.get_text() if pre else doc.text):
        if len(cells) < 3 or "no shutdown" in cells[2].lower():
            continue
        for mid in re.findall(r"`([\w.-]+)`", cells[0]):
            if not re.search(
                r"20\d\d|shut down|retired|deprecated", cells[2], re.IGNORECASE
            ):
                continue
            row = fragment(mid, 5)
            status = (
                "retired"
                if re.search("shut down|retired", cells[2], re.IGNORECASE)
                else "deprecated"
            )
            text = cells[2] if cells[2] in doc.text else mid
            put(row, "lifecycle", status, doc.evidence(text, "Shutdown date / " + mid))
            yield row
    for match in re.finditer(r"`([\w.-]+)` is \[deprecated\]", doc.text):
        row = fragment(match[1], 6)
        put(row, "lifecycle", "deprecated", doc.evidence(match[0], "Deprecations"))
        yield row


def prices(doc, block, anchor, rank):
    tier = "standard"
    for chunk in re.finditer(
        r"(?m)^(Standard|Batch|Flex|Priority|Contributor)\s*$|(?s:<table\b.*?</table>)",
        block,
    ):
        if chunk[1]:
            tier = chunk[1].lower()
            continue
        rows = list(table_rows(chunk[0]))
        if not rows or not any("USD" in c for c in rows[0]):
            continue
        for cells in rows[1:]:
            if len(cells) < 2:
                continue
            label = cells[0]
            low = label.lower()
            raw = cells[-1]
            for money in re.finditer(r"\$([\d,]+(?:\.\d+)?)", raw):
                part = raw[money.end() :].split("$", 1)[0]
                line = part.splitlines()[0] if part else ""
                unit = "per_1m_tokens"
                cond = {"billing_tier": "paid"}
                component = "output" if "output" in low else "input"
                if "caching" in low:
                    component = "cache_read"
                    if "hour" in line:
                        component, unit = "cache_storage", "per_1m_tokens_per_hour"
                elif "grounding" in low:
                    if not re.search(r"(?:per|/)\s*1,000", part):
                        continue
                    component, unit = "tool_call", "per_1k_calls"
                    cond["tool"] = (
                        "google_maps_grounding"
                        if "maps" in low
                        else "google_search_grounding"
                    )
                    quota = re.search(
                        r"[\d,]+ (?:free search requests per month|requests per month|RPD)",
                        raw,
                    )
                    if quota:
                        cond["free_quota"] = quota[0]
                elif "input" not in low and "output" not in low:
                    continue
                elif resolution := re.search(
                    r"per (?:an? )?([\d./Kk]+)?(?: resolution)? ?image\b", line
                ):
                    component, unit = "image", "per_image"
                    if "input" in low:
                        cond["direction"] = "input"
                    if resolution[1]:
                        cond["resolution"] = resolution[1]
                elif "output" in low and re.search(r"\(images?\b", line):
                    component = "image_output"
                elif "output" in low and re.search(r"\(video|per second", line):
                    component = "video"
                    if "per second" in line:
                        unit = "per_second"
                if re.search(r"\(audio\)", line) or low.startswith("audio"):
                    cond["modality"] = "audio"
                step = re.search(r"(<=|>|≤)\s*(\d+)[kK]", unescape(part))
                if step:
                    cond["prompt_tokens"] = step[1].replace("≤", "<=") + str(
                        int(step[2]) * 1000
                    )
                start = end = None
                date = re.search(
                    r"(through|starting)\s+(\w+ \d{1,2}, 20\d\d)", part, re.IGNORECASE
                )
                if date:
                    day = datetime.strptime(date[2], "%B %d, %Y").date().isoformat()
                    if date[1].lower() == "through":
                        end = day
                    else:
                        start = day
                amount, target = normalize_amount(money[1].replace(",", ""), unit)
                excerpt = (
                    raw
                    if len(raw) <= 300
                    else raw[max(0, money.start() - 70) : money.end() + 160]
                )
                yield {
                    "status": "ok",
                    "component": component,
                    "amount_usd": amount,
                    "currency": "USD",
                    "unit": target,
                    "raw_label": label,
                    "raw_value": raw,
                    "raw_unit": unit,
                    "free_tier": cells[1] if len(cells) > 2 else None,
                    "service_tier": tier,
                    "region": None,
                    "condition": cond,
                    "effective_from": start,
                    "effective_to": end,
                    "rank": rank,
                    "evidence": doc.evidence(
                        excerpt, f"{anchor} / {tier} / {label}", anchor
                    ),
                }


def pricing(doc):
    announced = re.search(
        r"Starting (\w+ \d{1,2}, 20\d\d), cache writes on all Gemini (\d+) models cost ([\d.]+)x your service tier's base input rate\.",
        doc.text,
    )
    for block in re.split(r"(?m)^## ", doc.text)[1:]:
        header = block.split("<table", 1)[0]
        anchor = re.search(r"\{#([\w.-]+)\}", header)
        if not anchor:
            continue
        for mid in dict.fromkeys(re.findall(r"\[`([\w.-]+)`\]\(/docs/models/", header)):
            row = fragment(mid)
            row["prices"] = list(prices(doc, block, anchor[1], 2))
            if announced and mid.startswith(f"gemini-{announced[2]}-"):
                effective = (
                    datetime.strptime(announced[1], "%B %d, %Y").date().isoformat()
                )
                for base in list(row["prices"]):
                    if (
                        base["component"] != "input"
                        or base.get("effective_to")
                        and base["effective_to"] < effective
                    ):
                        continue
                    amount = Decimal(base["amount_usd"]) * Decimal(announced[3])
                    row["prices"].append(
                        {
                            **base,
                            "component": "cache_write",
                            "amount_usd": format(amount, "f"),
                            "raw_label": "Cache writes",
                            "raw_value": announced[0],
                            "raw_unit": "multiple_of_input",
                            "free_tier": None,
                            "effective_from": max(
                                effective, base["effective_from"] or ""
                            ),
                            "basis_evidence": base["evidence"],
                            "evidence": doc.evidence(
                                announced[0], "Pricing / Cache writes"
                            ),
                        }
                    )
            yield row


def parse(source_id, raw_document):
    if source_id == "card":
        result = []
        for mid in raw_document.model_ids:
            row = fragment(mid)
            cutoff(raw_document, row, raw_document.text)
            result.append(row)
        return result
    return list(
        {
            "models": catalog,
            "detail": detail,
            "pricing": pricing,
            "thinking": thinking,
            "deprecations": deprecations,
        }[source_id](raw_document)
    )
