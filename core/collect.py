import importlib
from collections import defaultdict

from .links import resolve_vendor_links
from .models import merge
from .sources import Unavailable, allowed


def collect(config, fetcher, day, report):
    adapter = importlib.import_module("adapters." + config["vendor"])
    sources = {s["id"]: s for s in config["sources"]}
    queue = {(s["id"], s["url"]): [] for s in sources.values() if "{" not in s["url"]}
    fragments = []
    documents = {}
    sources_seen = []
    failed = defaultdict(set)
    failures = defaultdict(list)
    required_failure = False
    seen = set()
    catalog_ids = set()
    linked_ids = set()
    while queue:
        (sid, url), ids = next(iter(queue.items()))
        ids = list(dict.fromkeys(ids))
        del queue[(sid, url)]
        seen.add((sid, url))
        source = sources[sid]
        try:
            if not allowed(url, config):
                raise Unavailable("URL outside source list")
            doc = fetcher.get(source, url, tuple(ids))
        except Unavailable as exc:
            report(
                {
                    "source": sid,
                    "url": url if allowed(url, config) else "",
                    "error": str(exc),
                    "model_ids": ids,
                }
            )
            for mid in ids or ["*"]:
                failed[mid].update(source["provides"])
                failures[mid].append(
                    {"source": sid, "fields": source["provides"], "reason": str(exc)}
                )
            if source.get("required"):
                required_failure = True
                break
            continue
        documents[(doc.sha, doc.url, doc.at, doc.method)] = doc.text
        sources_seen.append(
            {
                "source": sid,
                "sha": doc.sha,
                "url": doc.url,
                "status": 200,
                "fetched_at": doc.at,
                "model_ids": list(ids),
            }
        )
        rows = adapter.parse(sid, doc)
        for row in rows:
            row["source"] = sid
        if source.get("required") and not rows:
            return "adapter_broken", []
        if (
            source.get("required")
            and "prices" in source["provides"]
            and not any(r.get("prices") for r in rows)
        ):
            return "adapter_broken", []
        fragments.extend(rows)
        for row in rows:
            mid = row["model_id"]
            if row.get("catalog"):
                catalog_ids.add(mid)
            if row.get("problem"):
                report({"source": sid, "url": url, "error": row["problem"]})
            links = row.get("links", [])
            if mid in catalog_ids and mid not in linked_ids and not links:
                links = row.get("catalog_links", [])
            if links:
                linked_ids.add(mid)
            for target, slug in links:
                link = sources[target]["url"].replace("{slug}", slug)
                if (target, link) not in seen:
                    queue.setdefault((target, link), []).append(mid)
    if required_failure:
        return "source_unavailable", []
    if hasattr(adapter, "combine"):
        adapter.combine(fragments)
    models = merge(config, fragments, failed, documents, day, failures)
    pages = resolve_vendor_links(
        config,
        {m["model_id"]: m for m in models},
        sources_seen,
        {key[0]: body for key, body in documents.items()},
    )
    for model in models:
        model["model_page"] = pages[model["model_id"]]
    return "success", models
