"""Claude Platform Markdown parser. No network or persistence."""

import re
from datetime import datetime

from core.models import normalize_amount, tokens

MODEL = r"claude-[a-z\d]+(?:-[a-z\d]+)+"
DETAIL_LINK = (
    r"(?:https://platform\.claude\.com)?/docs/en/models/([\w.-]+)/overview(?:\.md)?"
)
DATE_FORMATS = (
    ("%B %d, %Y", "%Y-%m-%d", "day"),
    ("%Y-%m-%d", "%Y-%m-%d", "day"),
    ("%B %Y", "%Y-%m", "month"),
    ("%b %Y", "%Y-%m", "month"),
    ("%Y-%m", "%Y-%m", "month"),
    ("%Y", "%Y", "year"),
)


def fragment(mid, rank=0):
    return {"model_id": mid, "values": {}, "proof": {}, "rank": rank}


def put(row, key, value, proof):
    row["values"][key] = value
    row["proof"][key] = proof


def label(raw):
    return re.sub(r"[\s-]+", " ", raw.strip().strip("*").strip()).lower()


def markdown_tables(text):
    for table in re.finditer(r"(?m)(?:^[ \t]*\|[^\r\n]*\|[ \t]*\r?\n?){3,}", text):
        header, separator, *body = table[0].splitlines()
        fields = [label(part) for part in header.strip().strip("|").split("|")]
        if not re.fullmatch(r"[\s|:-]+", separator):
            continue
        for line in body:
            cells = [part.strip() for part in line.strip().strip("|").split("|")]
            if len(cells) == len(fields):
                yield dict(zip(fields, cells, strict=True)), line


def model_id(cells):
    for key in ("api model id", "claude api id", "model id", "snapshot id", "model"):
        if match := re.search(MODEL, cells.get(key, "")):
            return match[0]
    return None


def readable_name(raw):
    if link := re.search(r"\[([^\]]+)\]", raw):
        return link[1]
    return raw.strip("*` ")


def date(raw):
    for fmt, output, precision in DATE_FORMATS:
        try:
            parsed = datetime.strptime(raw.strip("*` "), fmt)
        except ValueError:
            continue
        return {"value": parsed.strftime(output), "precision": precision, "raw": raw}
    return None


def catalog_name(raw):
    match = re.match(r"^\[?(Claude [A-Za-z]+ \d+(?:\.\d+)?)(?=\]| \(|$)", raw)
    return match[1] if match else None


def join_key(name):
    return name.lower().replace(" ", "-").replace(".", "-")


def combine(fragments):
    """Resolve display names only against documented Claude API IDs."""
    ids = {}
    catalog = {r["model_id"] for r in fragments if r.get("catalog")}
    effort = next((r for r in fragments if "effort_levels" in r), None)
    for row in fragments:
        if "api_id" in row:
            mid, proof = row["api_id"]
            key = re.sub(r"-\d{8}$", "", mid)
            ids.setdefault(key, {})[mid] = proof
    for row in fragments:
        key = row["model_id"]
        if row.get("by_name") and key in catalog:
            if len(ids.get(key, {})) != 1:
                raise ValueError(f"Missing or ambiguous Claude API ID for {key}")
            mid, proof = next(iter(ids[key].items()))
            row["model_id"] = mid
            row["proof"]["model_id"] = proof
            if effort and "effort_default" in row:
                default, proof = row["effort_default"]
                version = tuple(map(int, key.split("-")[2:]))
                levels = list(effort["effort_levels"])
                if version < (4, 7):
                    levels.remove("xhigh")
                if version < (4, 6):
                    levels.remove("max")
                if default in levels:
                    put(
                        row,
                        "reasoning",
                        {
                            "supported": True,
                            "control": "effort",
                            "levels": levels,
                            "default": default,
                            "raw": effort["rule"]["excerpt"],
                        },
                        effort["rule"],
                    )
                    row["reasoning_default"] = default, proof


def models(doc):
    for cells, line in markdown_tables(doc.text):
        if "capabilities: context window" in cells:
            name = catalog_name(cells.get("model", ""))
            if not name:
                continue
            mid = join_key(name)
            row = fragment(mid)
            row.update(catalog=True, by_name=True)
            proof = doc.evidence(line, f"All models / {name}")
            put(row, "display_name", name, proof)
            put(row, "category", "text", proof)
            state = next(
                (s for s in ("retired", "deprecated") if s in line.lower()), "ga"
            )
            put(row, "lifecycle", state, proof)
            for field, key in (
                ("context window", "context_window"),
                ("max output", "max_output_tokens"),
            ):
                raw = cells.get("capabilities: " + field, "")
                if number := re.match(r"([\d,]+[KM]?) tokens\b", raw):
                    put(row, key, tokens(number[1]), proof)
            link = re.search(DETAIL_LINK, cells["model"])
            if link and "claude-" + link[1] == mid:
                row["links"] = [("detail", link[1])]
            yield row
            continue
        mid = model_id(cells)
        name = cells.get("model") or cells.get("model name")
        if not mid or not name:
            continue
        row = fragment(mid)
        row["catalog"] = True
        proof = doc.evidence(line, f"Model catalog / {mid}")
        row["proof"]["model_id"] = proof
        put(row, "display_name", readable_name(name), proof)
        put(row, "category", "text", proof)
        if "retired" in line.lower():
            put(row, "lifecycle", "retired", proof)
        elif "deprecated" in line.lower():
            put(row, "lifecycle", "deprecated", proof)
        else:
            put(row, "lifecycle", "ga", proof)
        if link := re.search(DETAIL_LINK, line):
            row["links"] = [("detail", link[1])]
        yield row


def index(doc):
    for match in re.finditer(DETAIL_LINK, doc.text):
        slug = match[1]
        if re.fullmatch(r"(?:opus|sonnet|haiku)-\d+(?:-\d+)?", slug):
            row = fragment("claude-" + slug)
            row["catalog_links"] = [("detail", slug)]
            yield row


def detail(doc):
    lines = list(markdown_tables(doc.text))
    fields = {
        label(
            readable_name(
                cells.get("specification")
                or cells.get("feature")
                or cells.get("field")
                or cells.get("property")
                or ""
            )
        ): (cells.get("value") or cells.get("limit") or "", line)
        for cells, line in lines
    }
    declared = re.findall(
        MODEL,
        " ".join(
            value
            for key, (value, _) in fields.items()
            if key in {"model id", "api model id"}
        ),
    )
    platform = {
        cells["platform"]: (cells["model id"].strip("`"), line)
        for cells, line in lines
        if "platform" in cells and "model id" in cells
    }
    for mid in doc.model_ids:
        row = fragment(mid, 2)
        if "Claude API" in platform:
            api, line = platform["Claude API"]
            if not re.fullmatch(re.escape(mid) + r"(?:-\d{8})?", api):
                row["problem"] = "Detail does not declare the requested API model ID"
                yield row
                continue
            row["by_name"] = True
            row["api_id"] = api, doc.evidence(line, f"{api} / Claude API")
            if (
                "context window" in fields
                and "max output" in fields
                and "max input" not in fields
            ):
                row["unpublished"] = ["max_input_tokens"]
            if "default effort" in fields:
                default, line = fields["default effort"]
                row["effort_default"] = (
                    default.strip("`"),
                    doc.evidence(line, f"{api} / default effort"),
                )
            if "thinking" in fields:
                mode, line = fields["thinking"]
                proof = doc.evidence(line, f"{api} / thinking")
                row["reasoning_always_on"] = "always on" in label(mode), proof
                if (
                    fields.get("default effort", ("",))[0] == "Not supported"
                    and mode == "Extended"
                ):
                    put(
                        row,
                        "reasoning",
                        {"supported": True, "control": "budget_tokens", "raw": mode},
                        proof,
                    )
            if "Claude API alias" in platform:
                alias, line = platform["Claude API alias"]
                if alias != api and re.fullmatch(MODEL, alias):
                    put(row, "aliases", [alias], doc.evidence(line, f"{api} / alias"))
        elif declared != [mid]:
            row["problem"] = "Detail does not declare the requested API model ID"
            yield row
            continue
        for key, (raw, line) in fields.items():
            proof = doc.evidence(line, f"{mid} / {key}")
            if "cutoff" in key:
                kind = next(
                    (kind for kind in ("training", "reliable") if kind in key), None
                )
                parsed = date(raw)
                if parsed and kind:
                    row.setdefault("cutoff_candidates", []).append(
                        ({**parsed, "kind": kind}, proof)
                    )
                elif kind:
                    row.setdefault("reviews", {})["knowledge_cutoff"] = {
                        "status": "invalid",
                        "reason": "Invalid Claude cutoff date",
                        "evidence": proof,
                        "issue": "V-08 วันที่ cutoff ไม่ถูกต้อง",
                    }
            elif "context window" in key or "max input" in key or "max output" in key:
                numbers = re.findall(r"\b[\d,]+[kKmM]?\b", raw)
                if not numbers or "not published" in raw.lower():
                    if "max input" in key:
                        row.setdefault("unpublished", []).append("max_input_tokens")
                    continue
                name = (
                    "context_window"
                    if "context" in key
                    else "max_input_tokens"
                    if "input" in key
                    else "max_output_tokens"
                )
                value = tokens(numbers[0])
                if key == "max output (batch api, beta)":
                    row.setdefault("limit_modes", {}).setdefault(name, {})[
                        "batch_beta"
                    ] = {
                        "value": value["value"],
                        "evidence": proof,
                    }
                    continue
                if key == "max output" and "max output (batch api, beta)" in fields:
                    row["max_output_default"] = value["value"], proof
                    row.setdefault("limit_modes", {}).setdefault(name, {})[
                        "synchronous"
                    ] = {
                        "value": value["value"],
                        "evidence": proof,
                    }
                if (
                    name == "max_output_tokens"
                    and len(numbers) == 2
                    and re.search("batch", raw, re.IGNORECASE)
                ):
                    sync, batch = (tokens(item)["value"] for item in numbers)
                    value.update(
                        default=sync,
                        by_mode={"synchronous": sync, "batch_beta": batch},
                        value=max(sync, batch),
                    )
                put(row, name, value, proof)
        yield row


def rate(doc, mid, line, key, amount, component, condition, unit):
    amount, normalized = normalize_amount(amount, unit)
    return {
        "status": "ok",
        "component": component,
        "amount_usd": amount,
        "currency": "USD",
        "unit": normalized,
        "raw_unit": unit,
        "raw_label": key,
        "raw_value": line,
        "service_tier": "standard",
        "region": None,
        "condition": condition,
        "evidence": doc.evidence(line, f"Pricing / {mid} / {key}"),
    }


def pricing(doc):
    components = {
        "base input tokens": ("input", {}),
        "output tokens": ("output", {}),
        "cache hits and refreshes": ("cache_read", {}),
        "5m cache writes": ("cache_write", {"cache_ttl": "5m"}),
        "1h cache writes": ("cache_write", {"cache_ttl": "1h"}),
        "base input": ("input", {}),
        "input": ("input", {}),
        "output": ("output", {}),
        "cache hits": ("cache_read", {}),
        "cache read": ("cache_read", {}),
        "5m cache write": ("cache_write", {"cache_ttl": "5m"}),
        "1h cache write": ("cache_write", {"cache_ttl": "1h"}),
    }
    for cells, line in markdown_tables(doc.text):
        name = catalog_name(cells.get("model", ""))
        if name and "base input tokens" not in cells:
            continue
        mid = join_key(name) if name else model_id(cells)
        if not mid:
            continue
        row = fragment(mid)
        if name:
            row["by_name"] = True
            tier = re.search(
                r"for prompts (up to|over) ([\d,]+) tokens", cells["model"]
            )
            if "for prompts" in cells["model"] and not tier:
                continue
            if tier:
                cells["prompt tokens"] = ("<=" if tier[1] == "up to" else ">") + tier[2]
        row["prices"] = []
        limits = r"(<=|≤|>)\s*([\d,]+)\s*(k)?"
        for key, (component, extra) in components.items():
            raw = cells.get(key, "")
            if name and not re.fullmatch(
                r"\$\d+(?:\.\d+)? / MTok(?:<sup>\d+</sup>)?", raw
            ):
                continue
            amounts = list(re.finditer(r"\$([\d.]+)", raw))
            steps = list(re.finditer(limits, raw, re.IGNORECASE))
            if not steps and len(amounts) == 1:
                steps = list(
                    re.finditer(limits, cells.get("prompt tokens", ""), re.IGNORECASE)
                )
            if len(amounts) > 1 and len(steps) != len(amounts):
                continue
            for number, match in enumerate(amounts):
                condition = {"billing_tier": "paid", **extra}
                if steps:
                    op, ceiling, scale = steps[number].groups()
                    n = int(ceiling.replace(",", "")) * (1000 if scale else 1)
                    condition["prompt_tokens"] = f"{op.replace('≤', '<=')}{n}"
                row["prices"].append(
                    rate(
                        doc,
                        mid,
                        line,
                        key,
                        match[1],
                        component,
                        condition,
                        "per_1m_tokens",
                    )
                )
        tool = label(cells.get("tool", ""))
        raw = cells.get("price", "")
        if tool and (amount := re.search(r"\$([\d.]+)", raw)):
            condition = {"billing_tier": "paid", "tool": tool.replace(" ", "_")}
            if free := cells.get("free allowance"):
                condition["free_quota"] = free
            if tool == "web search" and re.search(r"1,?000", raw):
                row["prices"].append(
                    rate(
                        doc,
                        mid,
                        line,
                        tool,
                        amount[1],
                        "tool_call",
                        condition,
                        "per_1k_calls",
                    )
                )
            if (
                tool == "code execution"
                and "hour" in raw.lower()
                and "container" in raw.lower()
            ):
                row["prices"].append(
                    rate(
                        doc,
                        mid,
                        line,
                        tool,
                        amount[1],
                        "other",
                        condition,
                        "per_container_hour",
                    )
                )
        if row["prices"]:
            yield row


def versions(doc):
    for cells, line in markdown_tables(doc.text):
        mid = model_id(cells)
        aliases = [
            alias
            for alias in re.findall(
                MODEL, cells.get("alias", "") or cells.get("aliases", "")
            )
            if alias != mid
        ]
        if mid and aliases:
            row = fragment(mid, 2)
            put(row, "aliases", aliases, doc.evidence(line, "Model IDs and versions"))
            yield row


def deprecations(doc):
    for cells, line in markdown_tables(doc.text):
        api = cells.get("api model name") or cells.get("deprecated model")
        mid = api.strip("`") if api else model_id(cells)
        if not mid or not re.fullmatch(MODEL, mid):
            continue
        row = fragment(mid, 5)
        proof = doc.evidence(line, f"Deprecations / {mid}")
        if "api model name" in cells:
            row["api_id"] = mid, proof
        status = label(cells.get("status") or cells.get("current state", ""))
        if status in {"retired", "deprecated"}:
            put(row, "lifecycle", status, proof)
        data = {}
        if shutdown := date(
            cells.get("retirement date", "") or cells.get("shutdown date", "")
        ):
            data["confirmed_shutdown_date"] = [("ok", shutdown, proof)]
        ids = re.findall(
            MODEL,
            cells.get("replacement", "") or cells.get("recommended replacement", ""),
        )
        if ids:
            data["replacement_models"] = [
                (
                    "ok",
                    {"values": ids},
                    [{"model_id": code, "evidence": proof} for code in ids],
                )
            ]
        if data:
            row["deprecation"] = data
        yield row


def reasoning(doc):
    tables = list(markdown_tables(doc.text))
    available = {cells.get("level", "").strip("`") for cells, _ in tables}
    levels = ["low", "medium", "high", "xhigh", "max"]
    for line in doc.text.splitlines():
        if (
            line.startswith("Claude 4.7 and later models support both levels.")
            and "Claude Opus 4.6" in line
            and "Claude Sonnet 4.6" in line
            and set(levels) <= available
        ):
            row = fragment("effort")
            row["effort_levels"] = levels
            row["rule"] = doc.evidence(line, "Models that support max and xhigh")
            yield row
            break
    for cells, line in tables:
        mid = model_id(cells)
        if not mid:
            continue
        levels = re.findall(
            r"\b(?:low|medium|high|xhigh|max)\b",
            (cells.get("effort levels") or cells.get("levels") or "").lower(),
        )
        if not levels:
            continue
        default = label(cells.get("default", ""))
        row = fragment(mid, 2)
        put(
            row,
            "reasoning",
            {
                "supported": True,
                "control": "effort",
                "levels": levels,
                "default": default if default in levels else None,
                "always_on": "always on" in label(cells.get("thinking", "")),
                "raw": line,
            },
            doc.evidence(line, f"Reasoning / {mid}"),
        )
        yield row


def thinking(doc):
    for cells, line in markdown_tables(doc.text):
        mid = model_id(cells)
        mode = label(cells.get("thinking", ""))
        if mid and mode in {"always on", "optional", "can be disabled"}:
            row = fragment(mid)
            row["reasoning_always_on"] = (
                mode == "always on",
                doc.evidence(line, f"Thinking / {mid}"),
            )
            yield row


_MODEL_PAGE_LINK = re.compile(
    r"\[[^\]]+\]\(((?:https://platform\.claude\.com)?/docs/en/models/([\w.-]+)/overview)(?:\.md)?\)"
)
_DETAIL_SOURCE_URL = re.compile(
    r"^https://platform\.claude\.com/docs/en/models/([\w.-]+)/overview\.md$"
)
_FRONTMATTER_URL = re.compile(
    r"(?m)^url:\s*(https://platform\.claude\.com/docs/en/models/[\w.-]+/overview)\s*$"
)
_DEPRECATION_LINK = re.compile(r"about-claude/model-deprecations")


def _anthropic_known_ids(mid, model):
    ids = {mid}
    aliases = model.get("aliases")
    if isinstance(aliases, list):
        ids.update(a for a in aliases if isinstance(a, str) and a)
    return ids


def _anthropic_detail_sources(mid, model, sources):
    known = _anthropic_known_ids(mid, model)
    found = []
    seen = set()
    for field in ("model_id", "display_name"):
        ev = (model.get("provenance") or {}).get(field) or {}
        url = ev.get("source_url") or ""
        sha = ev.get("raw_sha256")
        match = _DETAIL_SOURCE_URL.fullmatch(url)
        if match and sha and (url, sha) not in seen:
            seen.add((url, sha))
            found.append((match[1], url, sha))
    for src in sources:
        url = src.get("url") or ""
        sha = src.get("sha")
        match = _DETAIL_SOURCE_URL.fullmatch(url)
        if (
            match
            and sha
            and src.get("source") == "detail"
            and src.get("status") in (200, "200")
            and known.intersection(src.get("model_ids") or ())
            and (url, sha) not in seen
        ):
            seen.add((url, sha))
            found.append((match[1], url, sha))
    return found


def _anthropic_declares_id(text, mid):
    id_re = re.compile(rf"(?<![\w-]){re.escape(mid)}(?![\w-])")
    if re.search(rf"(?m)^Model ID:\s*\x60{re.escape(mid)}\x60", text):
        return True
    for cells, _ in markdown_tables(text):
        for key in ("claude api", "api model id", "model id"):
            if id_re.search(cells.get(key, "")):
                return True
        spec = label(
            cells.get("specification")
            or cells.get("field")
            or cells.get("property")
            or cells.get("platform")
            or ""
        )
        if spec in {"claude api", "api model id", "model id"}:
            val = (
                cells.get("value")
                or cells.get("limit")
                or cells.get("model id")
                or cells.get("api model id")
                or ""
            )
            if id_re.search(val):
                return True
    return False


def resolve_model_pages(models, sources, raw_docs):
    result = {}
    for mid, model in models.items():
        candidates = []
        seen_urls = set()
        saw_deprecation = False

        for field in ("display_name", "model_id"):
            ev = (model.get("provenance") or {}).get(field) or {}
            src_url = ev.get("source_url") or ""
            excerpt = ev.get("excerpt") or ""
            if _DEPRECATION_LINK.search(src_url) or _DEPRECATION_LINK.search(excerpt):
                saw_deprecation = True
            if not src_url.endswith("/docs/en/models/overview.md"):
                continue
            if match := _MODEL_PAGE_LINK.search(excerpt):
                target = f"https://platform.claude.com/docs/en/models/{match[2]}/overview"
                if target not in seen_urls:
                    seen_urls.add(target)
                    candidates.append(
                        {
                            "url": target,
                            "kind": "page",
                            "basis": "catalog_link",
                            "base_url": src_url,
                        }
                    )

        for slug, url, sha in _anthropic_detail_sources(mid, model, sources):
            text = raw_docs.get(sha) or ""
            if not _anthropic_declares_id(text, mid):
                continue
            fm = _FRONTMATTER_URL.search(text)
            target = fm[1] if fm else f"https://platform.claude.com/docs/en/models/{slug}/overview"
            if target not in seen_urls:
                seen_urls.add(target)
                candidates.append(
                    {
                        "url": target,
                        "kind": "page",
                        "basis": "detail_doc",
                        "base_url": url,
                    }
                )

        if candidates:
            reason = ""
        elif saw_deprecation or model.get("lifecycle") == "retired":
            reason = "retired_deprecation_only"
        else:
            reason = "no_model_page"
        result[mid] = {"candidates": candidates, "reason": reason}
    return result


def parse(source_id, raw_document):
    parsers = {
        "models": models,
        "index": index,
        "detail": detail,
        "versions": versions,
        "deprecations": deprecations,
        "effort": reasoning,
        "thinking": thinking,
        "pricing": pricing,
    }
    return list(parsers[source_id](raw_document))
