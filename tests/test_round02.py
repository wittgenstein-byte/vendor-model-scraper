import httpx
import pytest

from core.app import database, run
from core.history import latest
from core.sources import ROOT, Fetcher, Replay, Unavailable, vendors


def test_snapshot_repeat(tmp_path):
    def factory(config, root, record):
        return Replay(ROOT / "tests/fixtures/google/round02", root, record)

    first = run(tmp_path, fixture=True, factory=factory)
    assert first["google"]["status"] == "success"
    with database(tmp_path) as db:
        before = latest(db, "google")[1]
        assert len(before) == 19
        assert db.execute("SELECT COUNT(*) FROM price_events").fetchone()[0] == 399
    second = run(tmp_path, fixture=True, factory=factory)
    assert second["google"]["status"] == "success"
    with database(tmp_path) as db:
        assert db.execute("SELECT COUNT(*) FROM price_events").fetchone()[0] == 399
        assert not db.execute(
            "SELECT 1 FROM model_changes WHERE run_id=?", (second["google"]["run_id"],)
        ).fetchone()


@pytest.mark.parametrize("case", ["relative", "loop", "wrong", "forbidden"])
def test_redirects(tmp_path, case):
    cfg = vendors()["google"]
    src = next(s for s in cfg["sources"] if s["id"] == "card")
    url = src["url"].format(slug="gemini-4-carbon")
    seen = []

    def handler(req):
        seen.append(req.url.path)
        if req.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\\nDisallow: /models/model-cards/private/".replace(
                    "\\n", "\n"
                ),
            )
        if req.url.path.endswith("carbon/"):
            target = {
                "loop": url,
                "relative": "../carbon-new/",
                "forbidden": "../private/",
                "wrong": "../another/",
            }[case]
            return httpx.Response(301, headers={"Location": target})
        model = "Gemini 4 Neon" if case == "wrong" else "Gemini 4 Carbon"
        return httpx.Response(
            200,
            text=f"<title>{model} - Model Card</title><p>Knowledge cutoff: 2026</p>",
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        fetcher = Fetcher(cfg, tmp_path, lambda _: None, client, lambda _: None)
        if case in ("loop", "forbidden"):
            with pytest.raises(Unavailable):
                fetcher.get(src, url)
            assert len(seen) == 2
        else:
            from adapters.google import parse

            doc = fetcher.get(src, url, ("gemini-4-carbon",))
            row = parse("card", doc)[0]
            assert ("knowledge_cutoff" in row["values"]) == (case == "relative")
