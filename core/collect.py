import importlib
from collections import defaultdict

from .models import merge
from .sources import Unavailable, allowed


def collect(config, fetcher, root, day, report):
    adapter = importlib.import_module("adapters." + config["vendor"])
    sources = {s["id"]: s for s in config["sources"]}
    queue = {(s["id"], s["url"]): [] for s in sources.values() if "{" not in s["url"]}
    fragments = []
    documents = set()
    failed = defaultdict(set)
    required_failure = False
    seen = set()
    while queue:
        (sid, url), ids = next(iter(queue.items()))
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
            if source.get("required"):
                required_failure = True
                break
            continue
        documents.add((doc.sha, doc.url, doc.at, doc.method))
        rows = adapter.parse(sid, doc)
        if "knowledge_cutoff" in source["provides"]:
            for row in rows:
                row["checked_source"] = {
                    "source": sid,
                    "url": doc.url,
                    "fetched_at": doc.at,
                    "sha": doc.sha,
                    "locator": " / ".join(source["provides"]),
                }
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
            if row.get("problem"):
                report({"source": sid, "url": url, "error": row["problem"]})
            for target, slug in row.get("links", []):
                link = sources[target]["url"].replace("{slug}", slug)
                if (target, link) not in seen:
                    queue.setdefault((target, link), []).append(row["model_id"])
    if required_failure:
        return "source_unavailable", []
    return "success", merge(config, fragments, failed, root, documents, day)
