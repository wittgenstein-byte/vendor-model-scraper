"""Exercise the six synthetic Alibaba sources through the regular run lifecycle."""

import json
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
from source_bodies import source_text
from synthetic_vendor_rules import table_rows, text
from synthetic_vendor_rules.alibaba import (
    REGION,
    catalog_links,
    detail,
    pricing,
    reasoning,
)
from test_alibaba_synthetic import (
    CONFIG,
    CONTROL,
    DETAIL,
    EFFORT,
    HOST,
    HTML,
    INDEX,
    MID,
)

import core.collect
from core.app import database, run
from core.history import latest
from core.sources import Fetcher, vendors

capture_documents = True

VENDOR = CONFIG["vendor"]
PAGES = {
    "/models.md": f"| Model ID | Category |\n| --- | --- |\n| {MID} | text |",
    "/pricing.md": HTML,
    "/thinking.md": CONTROL,
    "/effort.md": EFFORT,
    "/llms.txt": INDEX,
    "/models/test3-8-flash.md": DETAIL,
}
SOURCES = [
    ("models", "/models.md", ["model_id"]),
    ("pricing", "/pricing.md", ["prices"]),
    ("thinking", "/thinking.md", ["thinking"]),
    ("effort", "/effort.md", ["reasoning"]),
    ("index", "/llms.txt", []),
    (
        "detail",
        "/models/{slug}.md",
        ["context_window", "max_input_tokens", "max_output_tokens"],
    ),
]


class SyntheticAdapter:
    """Keep cross-document context local to one mock run."""

    def __init__(self):
        self.docs = {}
        self.ids = []
        self.targets = {}

    def parse(self, source, doc):
        self.docs[source] = doc
        if source == "models":
            rows = []
            for cells, line in table_rows(doc.text):
                mid = text(cells["model id"])
                proof = doc.evidence(line, "Synthetic catalog")
                rows.append(
                    {
                        "model_id": mid,
                        "catalog": True,
                        "values": {"category": cells["category"], "display_name": mid},
                        "proof": dict.fromkeys(
                            ("model_id", "category", "display_name"), proof
                        ),
                    }
                )
            self.ids = [row["model_id"] for row in rows]
            return rows
        if source == "pricing":
            return [{"model_id": mid, "prices": [p]} for mid, p in pricing(doc)]
        if source == "index":
            links = catalog_links(self.docs["models"], doc, HOST)
            self.targets = {url: mid for mid, url in links.items()}
            return [
                {"model_id": mid, "links": [("detail", mid.replace(".", "-"))]}
                for mid in links
            ]
        if source == "detail":
            row = detail(doc, self.targets[doc.url])
            return [row] if row else []
        return []

    def combine(self, fragments):
        if "thinking" in self.docs and "effort" in self.docs:
            for mid in self.ids:
                row = reasoning(self.docs["thinking"], self.docs["effort"], mid)
                if row:
                    fragments.append(row)


def test_alibaba_six_sources_and_recovery(tmp_path, monkeypatch):
    config = {
        **CONFIG,
        "enabled": False,
        "display_name": "Synthetic Alibaba",
        "pricing_scope": {"region": REGION, "tier": "standard"},
        "sources": [
            {
                "id": name,
                "url": f"https://{HOST}{path}",
                "method": "http_markdown",
                "provides": fields,
                "required": name in {"models", "pricing"},
            }
            for name, path, fields in SOURCES
        ],
    }

    def load_adapter(name):
        assert name == f"adapters.{VENDOR}"
        return SyntheticAdapter()

    monkeypatch.setattr(
        core.collect, "importlib", SimpleNamespace(import_module=load_adapter)
    )

    def invoke(prices, expected="success"):
        paths = []

        def respond(request):
            assert request.url.host == HOST and request.method == "GET"
            path = request.url.path
            paths.append(path)
            if path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nAllow: /")
            if path == "/pricing.md" and prices is None:
                return httpx.Response(403, text="Access denied")
            body = prices if path == "/pricing.md" else PAGES[path]
            mime = "text/plain" if path.endswith(".txt") else "text/markdown"
            return httpx.Response(200, text=body, headers={"Content-Type": mime})

        def factory(cfg, root, record):
            client = httpx.Client(transport=httpx.MockTransport(respond))
            return Fetcher(cfg, root, record, client=client, sleep=lambda _: None)

        result = run(tmp_path, configs={VENDOR: config}, factory=factory)[VENDOR]
        assert result["status"] == expected, result
        if expected == "success":
            assert sorted(paths) == sorted(["/robots.txt", *PAGES])
        return result["run_id"]

    first = invoke(HTML)
    invoke(None, "source_unavailable")
    invoke("# Missing table", "adapter_broken")
    with database(tmp_path) as db:
        last, models = latest(db, VENDOR)
        assert last["run_id"] == first
        assert set(models) == {MID}
        model = models[MID]
        assert model["knowledge_cutoff"]["status"] == "not_published"
        assert model["max_input_tokens_by_mode"]["thinking"] == 730000
        assert model["reasoning"]["default"] == "medium"
        proof = model["provenance"]["context_window"]
        assert urlsplit(proof["source_url"]).path == "/models/test3-8-flash.md"
        assert proof["excerpt"] in source_text(proof["raw_sha256"])
        assert not (tmp_path / "raw").exists()
        assert len(model["prices"]) == 9
        assert all(p["region"] == REGION for p in model["prices"])

    changed = HTML.replace("USD 2</td>", "USD 5</td>")
    recovered = invoke(changed)
    invoke(changed)
    with database(tmp_path) as db:
        events = [
            json.loads(row[0]) for row in db.execute("SELECT info FROM price_events")
        ]
        (increase,) = [event for event in events if event["event"] != "added"]
        assert increase["event"] == "increase"
        assert increase["run_id"] == recovered
        assert (increase["old_amount_usd"], increase["new_amount_usd"]) == ("2", "5")
    assert VENDOR not in vendors(include_disabled=True)
