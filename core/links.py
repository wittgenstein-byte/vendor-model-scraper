"""Display-only official model page validation and resolution.

This module never fetches from the network, never mutates snapshots or
provenance, and never widens Fetcher allowlists.
"""

import importlib
import re
from urllib.parse import urlsplit

from .sources import read_raw, trusted

_BAD_CHARS = re.compile(r"[\s\\\x00-\x1f\x7f]")
_BAD_ENCODED = re.compile(r"(?i)%2e|%2f|%5c|%00")
_BAD_EXTENSIONS = (".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".xml")
_BAD_SEGMENTS = frozenset(
    {
        "pricing",
        "deprecations",
        "changelog",
        "updates",
        "llms.txt",
        "chat",
        "playground",
        "login",
        "signin",
        "auth",
    }
)
_SLUG_RE = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_FRAGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _clean_path_ok(path):
    if not path or not path.startswith("/") or "//" in path:
        return False
    low = path.lower()
    if _BAD_ENCODED.search(low):
        return False
    segments = [seg for seg in path.split("/") if seg]
    if not segments:
        return False
    if any(seg in (".", "..") for seg in segments):
        return False
    if any(seg.lower() in _BAD_SEGMENTS for seg in segments):
        return False
    if low.startswith(("/v1/", "/api/v1/")) or low in ("/v1", "/api/v1"):
        return False
    return not any(low.endswith(ext) for ext in _BAD_EXTENSIONS)


def _match_template(base_url, entry):
    template = entry.get("url")
    if not isinstance(template, str) or "{slug}" not in template:
        return None
    pattern = re.escape(template).replace(re.escape("{slug}"), f"({_SLUG_RE})")
    match = re.fullmatch(pattern, base_url)
    if not match:
        return None
    slug = match[1]
    excluded = set(entry.get("exclude_slugs") or ())
    if slug in excluded:
        return None
    return slug


def _parse_and_check_https(raw_url, config, *, base_url=None):
    if not isinstance(raw_url, str) or not raw_url:
        return None
    if _BAD_CHARS.search(raw_url):
        return None
    if raw_url.startswith("//"):
        return None

    candidate = raw_url
    if candidate.startswith("/"):
        if not base_url or not trusted(base_url, config):
            return None
        origin = urlsplit(base_url)
        if not origin.hostname:
            return None
        candidate = f"https://{origin.hostname}{candidate}"
    elif not candidate.startswith("https://"):
        return None

    before_hash = candidate.split("#", 1)[0]
    if "?" in before_hash:
        return None

    try:
        parts = urlsplit(candidate)
        port = parts.port
    except ValueError:
        return None

    if parts.scheme != "https":
        return None
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return None
    if port is not None or ":" in parts.netloc:
        return None
    if parts.hostname not in (config.get("official_domains") or ()):
        return None
    if parts.query:
        return None
    if not _clean_path_ok(parts.path):
        return None

    return parts


def validate_page_url(
    raw_url,
    config,
    *,
    base_url=None,
    templates=None,
    allow_fragment=False,
):
    """Validate an official HTML model page or section URL.

    Returns ``(canonical_url, kind)`` where ``kind`` is ``"page"`` or
    ``"section"``, or ``None`` if rejected.
    """
    parts = _parse_and_check_https(raw_url, config, base_url=base_url)
    if parts is None:
        return None

    canonical_base = f"https://{parts.hostname}{parts.path}"
    fragment = parts.fragment
    if fragment:
        if ":~:" in fragment:
            return None
        if not allow_fragment or not _FRAGMENT_RE.fullmatch(fragment):
            return None

    matched_entry = None
    active_templates = config.get("model_pages") if templates is None else templates
    if active_templates is not None:
        for entry in active_templates:
            if _match_template(canonical_base, entry) is not None:
                matched_entry = entry
                break
        if matched_entry is None:
            return None
        if fragment and not matched_entry.get("fragment"):
            return None

    kind = "section" if fragment else "page"
    full_url = f"{canonical_base}#{fragment}" if fragment else canonical_base

    suppressed = set(config.get("suppressed_model_pages") or ())
    if full_url in suppressed or canonical_base in suppressed:
        return None

    return full_url, kind


def validate_catalog_page(config):
    """Validate optional vendor-level readable HTML catalog page URL."""
    raw = config.get("catalog_page")
    if not raw:
        return None
    parts = _parse_and_check_https(raw, config)
    if parts is None or parts.fragment:
        return None
    canonical_url = f"https://{parts.hostname}{parts.path}"
    suppressed = set(config.get("suppressed_model_pages") or ())
    if canonical_url in suppressed:
        return None
    return canonical_url


def model_index(config, model):
    """Offer a search in a known shared HTML document, never a model page."""
    rule = config.get("model_index")
    mid = model.get("model_id")
    if not rule or not mid or mid in (config.get("suppressed_model_pages") or ()):
        return None
    source = next(
        (s for s in config["sources"] if s["id"] == rule["source"]), None
    )
    proof = (model.get("provenance") or {}).get("model_id") or {}
    if not source or proof.get("source_url") != source["url"]:
        return None
    # Only the fixed, explicitly configured Markdown source can supply the
    # HTML counterpart. Never follow a link embedded in the excerpt.
    url = source["url"]
    if not re.fullmatch(r"https://[a-z0-9.-]+/(?:[\w-]+/)*[\w-]+\.md", url):
        return None
    base = url.removesuffix(".md")
    if not trusted(base, config) or base in (config.get("suppressed_model_pages") or ()):
        return None
    field = rule.get("field", "model_id")
    term = model.get(field)
    excerpt = proof.get("excerpt") or ""
    if not term or term not in excerpt or not re.search(
        rf"(?<![\w./-]){re.escape(mid)}(?![\w./-])", excerpt
    ):
        return None
    return {"url": base, "field": field}


def resolve_vendor_links(root, config, models, run_sources, *, diagnostics=None):
    """Resolve display-only ``model_page`` objects for one vendor snapshot.

    Reads each required raw document at most once and verifies SHA-256 via
    ``read_raw``. Missing or expired raw documents never raise.
    """
    resolved = {mid: None for mid in models}
    if not models:
        return resolved

    try:
        adapter = importlib.import_module("adapters." + config["vendor"])
    except ImportError:
        return resolved

    resolver = getattr(adapter, "resolve_model_pages", None)
    if resolver is None:
        return resolved

    suppressed = set(config.get("suppressed_model_pages") or ())
    raw_docs = {}
    needed_fn = getattr(adapter, "needed_raw_shas", None)
    if needed_fn is not None:
        shas = needed_fn(models, run_sources) or ()
        for sha in dict.fromkeys(shas):
            if not isinstance(sha, str) or not _SHA256_RE.fullmatch(sha):
                continue
            try:
                raw_docs[sha] = read_raw(root, sha)
            except (OSError, ValueError, EOFError):
                continue

    raw_results = resolver(models, run_sources, raw_docs) or {}
    for mid in models:
        if mid in suppressed:
            if diagnostics is not None:
                diagnostics[mid] = {"reason": "suppressed"}
            continue
        entry = raw_results.get(mid) or {}
        raw_candidates = entry.get("candidates") or ()
        reason = entry.get("reason") or "no_model_page"

        valid_pages = {}
        valid_sections = {}
        rejected = 0
        for item in raw_candidates:
            if not isinstance(item, dict):
                rejected += 1
                continue
            raw_url = item.get("url")
            item_kind = item.get("kind") or "page"
            basis = item.get("basis") if isinstance(item.get("basis"), str) else ""
            base_url = item.get("base_url")
            checked = validate_page_url(
                raw_url,
                config,
                base_url=base_url,
                allow_fragment=(item_kind == "section"),
            )
            if checked is None:
                rejected += 1
                continue
            url, kind = checked
            target = valid_pages if kind == "page" else valid_sections
            target.setdefault(url, {"url": url, "kind": kind, "basis": basis})

        pool = valid_pages if valid_pages else valid_sections
        if len(pool) == 1:
            resolved[mid] = next(iter(pool.values()))
            if diagnostics is not None:
                diagnostics[mid] = {"reason": "", **resolved[mid]}
        elif len(pool) > 1:
            resolved[mid] = None
            if diagnostics is not None:
                diagnostics[mid] = {
                    "reason": "conflicting_links",
                    "candidates": sorted(pool),
                }
        else:
            resolved[mid] = None
            if diagnostics is not None:
                diagnostics[mid] = {
                    "reason": "rejected_url" if rejected and reason == "no_model_page" else reason
                }

    return resolved
