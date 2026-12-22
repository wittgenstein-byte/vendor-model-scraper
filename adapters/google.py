"""Google AI Studio public documentation. No network or database access."""

import re
from datetime import datetime
from decimal import Decimal
from html import escape, unescape

from bs4 import BeautifulSoup

from core.models import SHUTDOWN_FIELDS, normalize_amount, tokens, valid_cutoff_date

CUSTOMTOOLS = "gemini-3.1-pro-preview-customtools"
CUSTOMTOOLS_PARENT = "gemini-3.1-pro-preview"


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
    for table in re.findall(r"<table\b.*?</table>", text, re.DOTALL | re.IGNORECASE):
        rows = list(table_rows(table))
        if not rows:
            continue
        headers = [announcement_text(c).lower() for c in rows[0]]
        model_col = next(
            (i for i, name in enumerate(headers) if name in {"model", "model name"}), 0
        )
        endpoint_col = next(
            (
                i
                for i, name in enumerate(headers)
                if name in {"endpoint", "endpoints", "model id", "model ids"}
            ),
            len(headers) - 1,
        )
        for cells in rows[1:]:
            if len(cells) != len(headers) or model_col == endpoint_col:
                continue
            label = cells[model_col]
            link = re.search(
                r"\[([^\]]+)\]\((?:https://aistudio.google.com)?/docs/models/([\w.-]+)",
                label,
            )
            if not link or "shut down" in label.lower():
                continue
            for mid in re.findall(MODEL_CODE, cells[endpoint_col]):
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
                evidence = doc.evidence(label, "Model")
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
    name = re.sub(r"[- ]preview$", "", name.strip().lower())
    return model_label(name)


def model_label(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def cutoff_review(row, doc, status, reason, excerpt, locator, **metadata):
    row.setdefault("reviews", {})["knowledge_cutoff"] = {
        "status": status,
        "reason": reason,
        "evidence": doc.evidence(excerpt, locator),
        **metadata,
    }


def cutoff(doc, row, raw, table=False):
    mid = row["model_id"]
    locator = "Knowledge cutoff / " + mid
    title = None
    if not table:
        title = re.search(r"<title[^>]*>([^<]+)", raw, re.IGNORECASE)
        name = re.split(r"\s+[-–—]\s+", title[1])[0] if title else ""
        linked_variant = mid == CUSTOMTOOLS and model_key(name) == model_key(
            CUSTOMTOOLS_PARENT
        )
        if not linked_variant and model_key(name) != model_key(mid):
            if title:
                cutoff_review(
                    row,
                    doc,
                    "unconfirmed",
                    "ชื่อบน model card ไม่ตรงกับรุ่น",
                    title[0],
                    "Model card title / " + mid,
                )
            return
        ambiguous = sum(model_key(i) == model_key(mid) for i in doc.model_ids) > 1
        raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    prefix = r"(?i)(?:knowledge cut[- ]?off|training data cutoff)(?: date)?(?: for (?P<model>[\w .-]+?))?\s*(?:is|was|:)\s*"
    pattern = (
        r"(?P<date>[A-Za-z]+\s+(?:\d{1,2},\s*)?\d{4}|\d{4}(?:-\d\d){0,2})(?![\w-])"
    )
    matches = list(re.finditer((r"^\s*" if table else prefix) + pattern, raw))
    invalid = None
    for match in matches:
        if not table:
            name = match["model"]
            if name:
                if (
                    name.lower().startswith("gemini-")
                    and name != mid
                    or ambiguous
                    and model_label(name) != model_label(mid)
                    or model_key(name) != model_key(mid)
                ):
                    continue
            elif linked_variant or ambiguous:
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
            value = {
                "value": iso,
                "precision": precision,
                "kind": "training",
                "raw": original,
            }
            if valid_cutoff_date(value, doc.at[:10]):
                evidence = doc.evidence(match[0], locator)
                row.setdefault("cutoff_candidates", []).append((value, evidence))
                put(row, "knowledge_cutoff", {"values": [value]}, evidence)
                break
            invalid = match[0]
            break
        else:
            invalid = match[0]
    if invalid:
        cutoff_review(
            row,
            doc,
            "invalid",
            "วันที่ไม่ผ่าน V-08",
            invalid,
            locator,
            issue="V-08 วันที่ cutoff ไม่ถูกต้อง",
        )
        return
    if row.get("cutoff_candidates"):
        last = row["proof"]["knowledge_cutoff"]
        cutoff_review(
            row, doc, "checked", "พบวันที่ที่ประกาศสำหรับรุ่นนี้", last["excerpt"], locator
        )
        return
    reviewed = {
        "gemini-3.1-flash-lite": "Gemini 3.1 Flash-Lite",
        "gemini-3.1-pro-preview": "Gemini 3.1 Pro",
    }
    reviewed_name = reviewed.get(CUSTOMTOOLS_PARENT if mid == CUSTOMTOOLS else mid)
    if (
        reviewed_name
        and not table
        and "Training Dataset" in raw
        and (
            claim := re.search(
                re.escape(reviewed_name) + r" is based on Gemini 3 Pro", raw
            )
        )
        and "Training Data Processing" in raw
        and not re.search(r"cut[- ]?off", raw, re.IGNORECASE)
    ):
        cutoff_review(
            row,
            doc,
            "not_published",
            "ตรวจหน้าโมเดลและ Training Dataset แล้ว พบการอ้างถึง Gemini 3 Pro โดยไม่มีวันที่สำหรับ ID นี้",
            claim[0],
            "Training Dataset / " + mid,
            requires=["detail"],
        )
    else:
        excerpt = raw.strip() if table else title[0]
        if excerpt:
            cutoff_review(
                row, doc, "unconfirmed", "ไม่พบวันที่ที่ยืนยันได้สำหรับรุ่นนี้", excerpt, locator
            )


def detail(doc, model_ids=None, discover_versions=True):
    ids = doc.model_ids if model_ids is None else model_ids
    tables = re.findall(r"<table\b.*?</table>", doc.text, re.DOTALL | re.IGNORECASE)
    discovered = set(doc.model_ids)
    for mid in ids:
        row = fragment(mid, 2)
        matched = False
        for table in tables:
            fields = {
                re.sub(
                    r"\s+", " ", announcement_text(cells[0]).strip("*")
                ).lower(): cells[1]
                for cells in table_rows(table)
                if len(cells) == 2
            }
            code = next(
                (
                    v
                    for k, v in fields.items()
                    if k in ("model code", "model id", "model ids")
                ),
                "",
            )
            scoped_ids = re.findall(MODEL_CODE, code)
            if mid not in scoped_ids:
                continue
            matched = True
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
                evidence = doc.evidence(match[0], f"Token limits / {mid} / {key}")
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
            if (
                limits
                and "versions" in fields
                and not re.search(r"cut[- ]?off", table, re.IGNORECASE)
                and "knowledge_cutoff" not in row.get("reviews", {})
            ):
                cutoff_review(
                    row,
                    doc,
                    "checked",
                    "ตารางของ ID นี้ไม่มีแถว Knowledge cutoff",
                    code,
                    "Model code / " + mid,
                )
            if (
                "max_input_tokens" in row["values"]
                and "max_output_tokens" in row["values"]
                and "context_window" not in row["values"]
                and "context" not in limits.lower()
            ):
                row.setdefault("unpublished", []).append("context_window")
            for key, val in fields.items():
                if re.search(r"cut[- ]?off", key):
                    cutoff(doc, row, val, table=True)
                if "model card" in key and not re.search(
                    r"image|banana|genie|omni|veo", mid
                ):
                    card = re.search(
                        r"https://deepmind\.google/models/model-cards/([\w.-]+)/", val
                    )
                    if card and ("card", card[1]) not in row["links"]:
                        row["links"].append(("card", card[1]))
                if "versions" in key:
                    for version in (
                        re.finditer(r"Preview:\s*\[`([\w.-]+)`\]", val)
                        if discover_versions
                        else ()
                    ):
                        code = version[1]
                        heading = re.search(
                            r"(?m)^### " + re.escape(code) + r"(?=[ \t\r\n]|$)[^\r\n]*",
                            doc.text,
                        )
                        if code in discovered or not heading:
                            continue
                        discovered.add(code)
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
                        specific = next(detail(doc, (code,), discover_versions=False))
                        specific.pop("problem", None)
                        if code == CUSTOMTOOLS and mid == CUSTOMTOOLS_PARENT:
                            if "knowledge_cutoff" not in specific.get("reviews", {}):
                                section = re.split(
                                    r"(?m)^#{2,3} ", doc.text[heading.end() :], 1
                                )[0]
                                if not re.search(
                                    r"cut[- ]?off", section, re.IGNORECASE
                                ):
                                    cutoff_review(
                                        specific,
                                        doc,
                                        "checked",
                                        "หัวข้อของ customtools ไม่ระบุ Knowledge cutoff",
                                        heading[0],
                                        "Versions / " + code,
                                    )
                            if not specific["links"]:
                                card_value = fields.get("model card", "")
                                card_link = re.search(
                                    r"https://deepmind\.google/models/model-cards/([\w.-]+)/",
                                    card_value,
                                )
                                if card_link:
                                    specific["links"].append(("card", card_link[1]))
                        yield extra
                        yield specific
                    aliases = [
                        alias
                        for alias in re.findall(r"`([\w.-]+-latest)`", val)
                        if alias != mid
                        and (len(scoped_ids) == 1 or alias == mid + "-latest")
                    ]
                    if aliases:
                        put(row, "aliases", aliases, doc.evidence(val, "Versions"))
                    if re.search(r"(?i)Stable:\s*`" + re.escape(mid) + r"`", val):
                        put(row, "lifecycle", "ga", doc.evidence(val, "Versions"))
        if not matched:
            row["problem"] = "ไม่พบตาราง Model code ตรงกับ ID"
        if (
            matched
            and mid in doc.model_ids
            and len(doc.model_ids) == 1
            and "## Pricing" in doc.text
        ):
            row["prices"] = list(
                prices(doc, doc.text.split("## Pricing", 1)[1], "pricing", 1)
            )
        yield row


EARLIEST, CONFIRMED = SHUTDOWN_FIELDS
MODEL_CODE = r"(?:\x60|<code\b[^>]*>)([A-Za-z0-9][\w./:-]*)(?:\x60|</code>)"
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
SHUTDOWN_DATE = re.compile(
    rf"(?<![\w-])(?:{MONTHS})\s+(?:\d{{1,2}},\s+)?\d{{4}}\b"
    r"|(?<![\w-])\d{4}(?:-\d{2}(?:-\d{2})?)?(?![\w-])",
    re.IGNORECASE,
)
NO_SHUTDOWN_DATE = re.compile(
    r"\b(?:no (?:shutdown )?date (?:has been )?announced|not (?:yet )?announced|tbd)\b",
    re.IGNORECASE,
)
RELEASE_SHUTDOWN = re.compile(
    r"\b(?:(?:will (?:be )?|(?:was|were|has been) )"
    r"(?:\[shut\s+down\]\([^)\r\n]+\)|shut\s+down|retired)"
    r"|(?:shutdown|retirement)(?:\s+date)?\s+(?:was|is)\s+(?:confirmed|rescheduled))"
    r"\s+(?:(?:on|in|for|to)\s+)?(?:\*\*)?",
    re.IGNORECASE,
)
LINKED_MODEL = rf"(?:\[{MODEL_CODE}\]\([^)\r\n]*\)|{MODEL_CODE})"
RECOMMENDATIONS = re.compile(
    rf"(?:^\s*|\b(?:use|switch to|migrate to|update your model string to)\s+)"
    rf"{LINKED_MODEL}(?:(?:\s*(?:,|<br\s*/?>)\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+){LINKED_MODEL})*",
    re.IGNORECASE,
)


def announcement_text(raw):
    return unescape(re.sub(r"<[^>]+>", "", raw)).strip()


def add_deprecation(row, key, status, value, evidence):
    row.setdefault("deprecation", {}).setdefault(key, []).append(
        (status, value, evidence)
    )


def shutdown_value(raw):
    match = SHUTDOWN_DATE.search(announcement_text(raw))
    if not match:
        return None
    value = " ".join(match[0].split())
    for formats, output, precision in (
        (("%B %d, %Y", "%Y-%m-%d"), "%Y-%m-%d", "day"),
        (("%B %Y", "%Y-%m"), "%Y-%m", "month"),
        (("%Y",), "%Y", "year"),
    ):
        for fmt in formats:
            try:
                parsed = datetime.strptime(value, fmt)
            except ValueError:
                continue
            return {
                "value": parsed.strftime(output),
                "precision": precision,
                "raw": match[0],
            }
    return None


def release_shutdowns(doc):
    """Read explicit dates in a single Release notes bullet, scoped to its model IDs."""
    sections = re.split(r"(?m)^## (.+)\r?\n", doc.text)
    for title, body in zip(sections[1::2], sections[2::2], strict=True):
        anchor = re.search(r"{#([\w.-]+)}", title)
        for block in re.split(r"(?m)^[*-][ \t]+", body)[1:]:
            claims = list(RELEASE_SHUTDOWN.finditer(block))
            if len(claims) != 1:
                continue
            claim = claims[0]
            date = SHUTDOWN_DATE.match(block, claim.end())
            if not date:
                continue
            subject = block[: claim.start()].rsplit(". ", 1)[-1]
            models = list(re.finditer(MODEL_CODE, subject, re.IGNORECASE))
            if not models and re.match(r"(?:\*\*)?\s*:", block[date.end() :]):
                # A date followed by a nested list can apply to each listed ID.
                tail = block[date.end() :]
                listing = re.match(
                    r"(?:\*{2})?\s*:\r?\n(?:[ \t]*\r?\n|[ \t]+[-*][ \t]+[^\n]*(?:\n|$))*",
                    tail,
                )
                if listing:
                    for item in re.finditer(
                        rf"(?m)^[ \t]+[-*][ \t]+{MODEL_CODE}", listing[0], re.IGNORECASE
                    ):
                        yield release_date_row(
                            doc,
                            item[1],
                            date[0],
                            block[: date.end() + item.end()],
                            title,
                            anchor,
                            claim[0],
                        )
                continue
            for item in models:
                start = claim.start() - len(subject) + item.start()
                yield release_date_row(
                    doc,
                    item[1],
                    date[0],
                    block[start : date.end()],
                    title,
                    anchor,
                    claim[0],
                )


def release_date_row(doc, mid, date, excerpt, title, anchor, claim):
    row = fragment(mid)
    value = shutdown_value(date)
    verified_excerpt = excerpt if len(excerpt.strip()) <= 300 else ""
    evidence = doc.evidence(
        verified_excerpt,
        f"Release notes / {title} / {mid}",
        anchor[1] if anchor else None,
    )
    add_deprecation(row, CONFIRMED, "ok" if value else "parse_failed", value, evidence)
    if "rescheduled" in claim.lower():
        row["supersedes_deprecation"] = CONFIRMED
    return row


def deprecations(doc):
    pre = BeautifulSoup(doc.text, "html.parser").select_one("noscript pre")
    source = pre.get_text() if pre else doc.text
    earliest_note = re.search(
        r"[^.\r\n]{0,100}earliest\s+possible(?:[^.]{0,100}\.)?", source, re.IGNORECASE
    )
    default_key = EARLIEST if earliest_note else None
    section = "Deprecations"
    anchor = None
    retired = False

    def proof(raw, title, mid):
        # The SPA embeds the Markdown in an HTML-escaped noscript element.
        variants = (raw, escape(raw, quote=False), escape(raw))
        exact = next((s for s in variants if s and s in doc.text), "")
        return doc.evidence(exact, f"{section} / {mid} / {title}", anchor)

    def add_date(row, key, raw, evidence):
        value = shutdown_value(raw)
        add_deprecation(row, key, "ok" if value else "parse_failed", value, evidence)

    blocks = re.finditer(
        r"(?m)^#{2,6}\s+([^\n]+)|<h[2-6]\b([^>]*)>(.*?)</h[2-6]>"
        r"|<table\b[^>]*>[\s\S]*?</table>",
        source,
        re.IGNORECASE,
    )
    for block in blocks:
        if block[1] or block[3]:
            title = announcement_text(block[1] or block[3])
            anchor_match = re.search(
                r'{#([\w.-]+)}|\bid="([\w.-]+)"', title + (block[2] or "")
            )
            anchor = (anchor_match[1] or anchor_match[2]) if anchor_match else None
            section = title.split(" {#")[0]
            retired = section.lower() in {
                "deprecated models",
                "deprecated agents",
                "shut-down models",
            }
            continue
        rows = table_rows(block[0])
        headers = [announcement_text(cell).lower() for cell in next(rows, [])]
        columns = {
            name: i
            for i, name in enumerate(headers)
            if "shutdown" in name or "replacement" in name
        }
        if (
            not headers
            or headers[0] not in {"model", "agent", "model id"}
            or not columns
        ):
            continue
        for cells in rows:
            if not cells:
                continue
            replacement_text = " ".join(
                announcement_text(cells[i])
                for name, i in columns.items()
                if "replacement" in name and i < len(cells)
            )
            routing = re.search(
                r"\bautomatically\s+(?:rout|rerout)\w*\b",
                replacement_text,
                re.IGNORECASE,
            )
            for mid in re.findall(MODEL_CODE, cells[0], re.IGNORECASE):
                row = fragment(mid, 5)
                for header, index in columns.items():
                    if index >= len(cells):
                        continue
                    raw = cells[index]
                    evidence = proof(raw, header, mid)
                    plain = announcement_text(raw)
                    if "replacement" in header:
                        if not plain:
                            add_deprecation(
                                row,
                                "replacement_models",
                                "not_published",
                                None,
                                proof(cells[0], header + " (empty cell)", mid),
                            )
                            continue
                        if re.match(
                            r"(?:none|n/a|not announced)(?:\s*\(|$)",
                            plain,
                            re.IGNORECASE,
                        ):
                            add_deprecation(
                                row,
                                "replacement_models",
                                "not_published",
                                None,
                                evidence,
                            )
                            continue
                        # A recommendation starts the cell or uses explicit migration language.
                        recommended = {}
                        for suggestion in RECOMMENDATIONS.finditer(raw):
                            for model in re.findall(
                                MODEL_CODE, suggestion[0], re.IGNORECASE
                            ):
                                recommended.setdefault(model, suggestion[0])
                        recommended.pop(mid, None)
                        if recommended:
                            values = sorted(recommended)
                            add_deprecation(
                                row,
                                "replacement_models",
                                "ok",
                                {"values": values},
                                [
                                    {
                                        "model_id": model,
                                        "evidence": proof(
                                            recommended[model].strip(), header, mid
                                        ),
                                    }
                                    for model in values
                                ],
                            )
                        elif plain and not re.search(
                            r"\b(?:route[sd]?|rerout\w*)\b", plain, re.IGNORECASE
                        ):
                            add_deprecation(
                                row, "replacement_models", "parse_failed", None, None
                            )
                        continue
                    if NO_SHUTDOWN_DATE.search(plain):
                        keys = (
                            (EARLIEST,)
                            if "earliest" in header
                            else (CONFIRMED,)
                            if "confirmed" in header
                            else SHUTDOWN_FIELDS
                        )
                        for key in keys:
                            add_deprecation(row, key, "not_published", None, evidence)
                        continue
                    if not plain or plain.lower() in {"n/a", "—", "-"}:
                        continue
                    key = default_key
                    if "earliest" in header or re.search(
                        r"earliest|no earlier than", plain, re.IGNORECASE
                    ):
                        key = EARLIEST
                    elif not re.search(
                        r"\b(?:tentative|unconfirmed|not (?:yet )?confirmed)\b",
                        f"{header} {plain}",
                        re.IGNORECASE,
                    ) and (
                        "confirmed" in header
                        or (retired and not routing)
                        or re.search(
                            r"\bconfirmed\b|(?:^|(?:will be|was|were|has been)\s+)shut down\b",
                            plain,
                            re.IGNORECASE,
                        )
                    ):
                        key = CONFIRMED
                    if key and not (routing and retired and key == EARLIEST):
                        add_date(row, key, raw, evidence)
                        if key == EARLIEST and earliest_note and shutdown_value(raw):
                            add_deprecation(
                                row,
                                CONFIRMED,
                                "not_published",
                                None,
                                proof(
                                    earliest_note[0],
                                    "Table gives earliest possible dates",
                                    mid,
                                ),
                            )
                    if shutdown_value(raw) or re.search(
                        r"shut down|retired|deprecated", plain, re.IGNORECASE
                    ):
                        put(
                            row,
                            "lifecycle",
                            "retired" if retired and not routing else "deprecated",
                            evidence,
                        )
                yield row

    section, anchor = "Deprecation notices", None
    statement = re.compile(
        rf"{MODEL_CODE}\s+(?:(?:endpoint|model)\s+)?"
        r"(?:(?:will be|was|were|has been)\s+(?:shut down|retired)\s+on"
        r"|(?:shutdown|retirement)(?:\s+date)?\s+(?:was|is)\s+(?:confirmed|rescheduled)\s+(?:for|to))"
        r"\s+([^\r\n<]+)",
        re.IGNORECASE,
    )
    for match in statement.finditer(source):
        date = SHUTDOWN_DATE.match(match[2])
        row = fragment(match[1], 6)
        if not date:
            add_deprecation(row, CONFIRMED, "parse_failed", None, None)
            yield row
            continue
        excerpt = source[match.start() : match.start(2) + date.end()]
        add_date(
            row, CONFIRMED, date[0], proof(excerpt, "Confirmed shutdown date", match[1])
        )
        if "rescheduled" in excerpt.lower():
            row["supersedes_deprecation"] = CONFIRMED
        yield row
    for match in re.finditer(r"\x60([\w.-]+)\x60 is \[deprecated\]", source):
        row = fragment(match[1], 6)
        put(row, "lifecycle", "deprecated", proof(match[0], "Deprecated", match[1]))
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
        if not rows:
            continue
        headers = [announcement_text(value).lower() for value in rows[0]]
        paid = next(
            (
                i
                for i, header in enumerate(headers)
                if "usd" in header and "free" not in header
            ),
            None,
        )
        free = next((i for i, header in enumerate(headers) if "free" in header), None)
        label_col = next(
            (
                i
                for i, header in enumerate(headers)
                if header in {"feature", "item", "price component"}
            ),
            0,
        )
        if paid is None or paid == label_col:
            continue
        for cells in rows[1:]:
            if len(cells) != len(headers):
                continue
            label = cells[label_col]
            low = label.lower()
            raw = cells[paid]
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
                    "free_tier": cells[free] if free is not None else None,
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


_MODEL_PAGE_LINK = re.compile(
    r"\[[^\]]+\]\(((?:https://aistudio\.google\.com)?/docs/models/([\w.-]+))(?:\.md)?\)"
)
_DETAIL_SOURCE_URL = re.compile(
    r"^https://aistudio\.google\.com/docs/models/([\w.-]+)\.md$"
)


def _google_catalog_link(model):
    for field in ("display_name", "model_id"):
        ev = (model.get("provenance") or {}).get(field) or {}
        url = ev.get("source_url") or ""
        if url != "https://aistudio.google.com/docs/models.md":
            continue
        match = _MODEL_PAGE_LINK.search(ev.get("excerpt") or "")
        if match:
            return {
                "url": f"https://aistudio.google.com/docs/models/{match[2]}",
                "kind": "page",
                "basis": "catalog_link",
                "base_url": url,
            }
    return None


def _google_detail_source(mid, model, sources):
    for field in ("display_name", "model_id"):
        ev = (model.get("provenance") or {}).get(field) or {}
        url = ev.get("source_url") or ""
        if _DETAIL_SOURCE_URL.fullmatch(url) and ev.get("raw_sha256"):
            return url, ev["raw_sha256"]
    for src in sources:
        if (
            src.get("source") == "detail"
            and src.get("status") in (200, "200")
            and src.get("sha")
            and mid in (src.get("model_ids") or ())
            and _DETAIL_SOURCE_URL.fullmatch(src.get("url") or "")
        ):
            return src["url"], src["sha"]
    return None, None


def needed_raw_shas(models, sources):
    shas = set()
    for mid, model in models.items():
        if _google_catalog_link(model):
            continue
        _, sha = _google_detail_source(mid, model, sources)
        if sha:
            shas.add(sha)
    return shas


def resolve_model_pages(models, sources, raw_docs):
    result = {}
    for mid, model in models.items():
        cat = _google_catalog_link(model)
        if cat:
            result[mid] = {"candidates": [cat], "reason": ""}
            continue
        detail_url, sha = _google_detail_source(mid, model, sources)
        if not detail_url:
            result[mid] = {"candidates": [], "reason": "no_model_page"}
            continue
        slug = _DETAIL_SOURCE_URL.fullmatch(detail_url)[1]
        text = raw_docs.get(sha) or ""
        heading = re.search(
            r"(?m)^#{2,3}\s+"
            + re.escape(mid)
            + r"\s+\{#([A-Za-z0-9][A-Za-z0-9._-]*)\}\s*$",
            text,
        )
        if heading:
            anchor = heading[1]
            result[mid] = {
                "candidates": [
                    {
                        "url": f"https://aistudio.google.com/docs/models/{slug}#{anchor}",
                        "kind": "section",
                        "basis": "detail_section",
                        "base_url": detail_url,
                    }
                ],
                "reason": "",
            }
            continue
        # Only a standalone detail page explicitly declaring this exact model ID qualifies without anchor.
        if slug == mid:
            result[mid] = {
                "candidates": [
                    {
                        "url": f"https://aistudio.google.com/docs/models/{slug}",
                        "kind": "page",
                        "basis": "detail_doc",
                        "base_url": detail_url,
                    }
                ],
                "reason": "",
            }
            continue
        result[mid] = {"candidates": [], "reason": "missing_anchor"}
    return result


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
            "release_notes": release_shutdowns,
        }[source_id](raw_document)
    )
