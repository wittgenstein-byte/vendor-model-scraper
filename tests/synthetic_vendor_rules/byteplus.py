"""BytePlus rules explored against invented tables under *.invalid only."""

import re

from . import price, prompt_range, put, table_rows, text, token_limit

SNAPSHOT = re.compile(r"test[a-z0-9]*(?:-[a-z0-9]+)+-\d{6}")
TIERS = {"standard", "fast", "batch", "flex"}
LIMITS = {
    "context": "context_window",
    "maximum input": "max_input_tokens",
    "maximum output": "max_output_tokens",
}
UNITS = {
    "input": "per_1m_tokens",
    "output": "per_1m_tokens",
    "cache read": "per_1m_tokens",
    "cache storage": "per_1m_tokens_per_hour",
    "image": "per_image",
    "video": "per_1m_tokens",
}


def catalog(doc):
    known = set()
    for cells, line in table_rows(doc.text, carry=("model id",)):
        mid = text(cells.get("model id", ""))
        category = text(cells.get("category", "")).lower()
        if not SNAPSHOT.fullmatch(mid):
            continue
        row = {"model_id": mid}
        if category in {"text", "image", "video"} and cells["model id"] in line:
            known.add(mid)
            row.update(
                catalog=True,
                proof={
                    "model_id": doc.evidence(cells["model id"], "Synthetic Model ID")
                },
            )
            put(
                row,
                "display_name",
                text(cells.get("display name") or mid),
                doc.evidence(line, "Synthetic name"),
            )
            put(row, "category", category, doc.evidence(line, "Synthetic category"))
        elif mid not in known:
            continue
        for column, field in LIMITS.items():
            raw = cells.get(column, "")
            value = token_limit(raw)
            if value:
                if "chain-of-thought" in raw.lower() and field == "max_output_tokens":
                    value["raw"] = raw
                put(row, field, value, doc.evidence(raw, f"{mid} / {column}"))
        yield row


def reasoning(doc, *, support_only):
    for cells, line in table_rows(doc.text):
        mid = text(cells.get("model id", ""))
        if (
            not SNAPSHOT.fullmatch(mid)
            or text(cells.get("scope", "")).lower() != "modelark api"
        ):
            continue
        if support_only:
            support = text(cells.get("thinking", "")).lower()
            if support in {"yes", "no"}:
                yield {
                    "model_id": mid,
                    "thinking": (
                        support == "yes",
                        doc.evidence(line, "Synthetic thinking"),
                    ),
                }
            continue
        levels = [
            part.strip()
            for part in text(cells.get("levels", "")).lower().split(",")
            if part.strip()
        ]
        if not levels:
            continue
        row = {"model_id": mid}
        default = text(cells.get("default", "")) or None
        put(
            row,
            "reasoning",
            {
                "control": "effort",
                "supported": True,
                "levels": levels,
                "default": default,
            },
            doc.evidence(line, "Synthetic ModelArk API parameters"),
        )
        yield row


def pricing(doc):
    for cells, line in table_rows(doc.text, carry=("model id",)):
        mid = text(cells.get("model id", ""))
        tier = text(cells.get("tier", "")).lower()
        region = text(cells.get("region", "")).lower()
        component = text(cells.get("component", "")).lower()
        amount = re.fullmatch(r"USD\s+(\d+(?:\.\d+)?)", text(cells.get("price", "")))
        if not (
            SNAPSHOT.fullmatch(mid)
            and region
            and tier in TIERS
            and component in UNITS
            and amount
        ):
            continue
        modality = text(cells.get("modality", "")).lower()
        resolution = text(cells.get("resolution", ""))
        pixels = text(cells.get("pixels", ""))
        video = text(cells.get("video in input", "")).lower()
        if modality not in {"", "audio", "non-audio"}:
            continue
        if component == "image" and not pixels.isdigit():
            continue
        if component == "video" and (not resolution or video not in {"yes", "no"}):
            continue
        try:
            span = prompt_range(cells.get("prompt tokens", ""))
        except ValueError:
            continue
        condition = {}
        if modality:
            condition["modality"] = modality
        if span:
            condition["prompt_tokens"] = span
        if component == "image":
            condition["pixels"] = int(pixels)
        if component == "video":
            condition.update(resolution=resolution, input_has_video=video == "yes")
        entry = price(
            doc,
            raw=line,
            locator=f"{mid} / {component}",
            amount=amount[1],
            component=component.replace(" ", "_"),
            unit=UNITS[component],
            region=region,
            tier=tier,
            condition=condition,
        )
        yield {"model_id": mid, "prices": [entry]}


def parse(source, doc):
    if source == "models":
        return list(catalog(doc))
    if source == "pricing":
        return list(pricing(doc))
    if source in {"thinking", "effort"}:
        return list(reasoning(doc, support_only=source == "thinking"))
    if source == "index":
        return []  # The index cannot create or fetch additional sources.
    raise ValueError(source)
