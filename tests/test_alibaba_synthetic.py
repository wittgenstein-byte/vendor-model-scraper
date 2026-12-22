"""Round 08 A-01–A-06 using invented documents on an isolated .invalid host."""

import json
from copy import deepcopy
from decimal import Decimal

from source_bodies import capture_body, source_text
from synthetic_vendor_rules import TIME
from synthetic_vendor_rules.alibaba import (
    REGION,
    cached_rate,
    catalog_links,
    detail,
    pricing,
    reasoning,
)

from core.app import database
from core.history import cleanup, save
from core.models import merge, prompt_token_bounds
from core.sources import Document
from scripts.acceptance import claims

capture_documents = True

HOST = "alibaba-round08.invalid"
MID = "test3.8-flash"
CONFIG = {
    "vendor": "synthetic_alibaba",
    "official_domains": [HOST],
    "not_published": ["knowledge_cutoff"],
}
CATALOG = """| Model ID |
| --- |
| `test3.8-flash` |
| `test2.0-duo` |
| `test2-0-duo` |
| `test-one-unlinked` |
"""
INDEX = f"""- [Exact](https://{HOST}/models/test3-8-flash.md)
- [Slug clash](https://{HOST}/models/test2-0-duo.md)
- [Wrong host](https://other.invalid/models/test-one-unlinked.md)
- [Query](https://{HOST}/models/test-one-unlinked.md?from=other)
- [Unlisted](https://{HOST}/models/test-unlisted.md)
"""
DETAIL = f"""Model ID: `{MID}`

| Limit | Mode | Value |
| --- | --- | --- |
| Context | default | 1,000,000 |
| Maximum Input | default | 810,000 |
| Max Input Length | non_thinking | 810000 |
| Maximum Input | thinking | 730,000 |
| Max Output Length | default | 65,000 |
| Max Output Length | non_thinking | 65000 |
| Maximum Output | thinking | 150,000 |
"""
CONTROL = f"""| Model ID | Thinking |
| --- | --- |
| {MID} | toggle |
| test-other-family | toggle |
"""
EFFORT = f"""| Model ID | Levels | Default |
| --- | --- | --- |
| {MID} | low, medium, high | medium |
| test-other-family | high, xhigh | xhigh |
"""
HTML = f"""<section data-region="Singapore" data-scope="International"><table>
<tr><th>Model ID</th><th>Component</th><th>Tier</th><th>Prompt tokens</th><th>Mode</th><th>Price</th></tr>
<tr><td rowspan="8">{MID}</td><td>input</td><td>Standard</td><td>[0,32]K</td><td></td><td>USD 1</td></tr>
<tr><td>input</td><td>Standard</td><td>(32,256]K</td><td></td><td>USD 3</td></tr>
<tr><td>input</td><td>Standard</td><td>(256K,1M]</td><td></td><td>USD 2</td></tr>
<tr><td>output</td><td>Standard</td><td>[0,256]K</td><td>thinking</td><td>USD 4</td></tr>
<tr><td>output</td><td>Standard</td><td>(256K,1M]</td><td>thinking</td><td>USD 6</td></tr>
<tr><td>output</td><td>Standard</td><td>[0,256]K</td><td>non_thinking</td><td>USD 3</td></tr>
<tr><td>output</td><td>Standard</td><td>(256K,1M]</td><td>non_thinking</td><td>USD 4</td></tr>
<tr><td>input</td><td>Flex</td><td></td><td></td><td>Original USD 0.40 (limited-time 20% discount)</td></tr>
</table><table>
<tr><th>Model ID</th><th>Component</th><th>Tier</th><th>Price</th></tr>
<tr><td></td><td>input</td><td>Standard</td><td>USD 39</td></tr>
<tr><td>{MID}</td><td>input</td><td>Batch</td><td>Discounted USD 0.20</td></tr>
</table></section>
<section data-region="Singapore" data-scope="Mainland China"><table>
<tr><th>Model ID</th><th>Component</th><th>Tier</th><th>Price</th></tr>
<tr><td>{MID}</td><td>input</td><td>Standard</td><td>USD 40</td></tr>
</table></section>
<section data-region="Singapore"><table>
<tr><th>Model ID</th><th>Component</th><th>Tier</th><th>Price</th></tr>
<tr><td>{MID}</td><td>input</td><td>Standard</td><td>USD 41</td></tr>
</table></section>
<section data-region="Other" data-scope="International"><table>
<tr><th>Model ID</th><th>Component</th><th>Tier</th><th>Price</th></tr>
<tr><td>{MID}</td><td>input</td><td>Standard</td><td>USD 42</td></tr>
</table></section>
"""


def doc(name, body, root=None):
    sha, clean, _ = (
        capture_body(body.encode()) if root is not None else ("synthetic", body, False)
    )
    return Document(f"https://{HOST}/{name}.md", "http_markdown", clean, TIME, sha)


def test_alibaba_slug_collision_and_exact_detail_identity():
    links = catalog_links(doc("catalog", CATALOG), doc("index", INDEX), HOST)
    assert links == {MID: f"https://{HOST}/models/test3-8-flash.md"}
    assert detail(doc("model", DETAIL), "test3-8-flash") is None
    assert detail(doc("model", DETAIL), MID) is not None


def assemble(
    root,
    *,
    body=DETAIL,
    effort=EFFORT,
    price_rows=None,
    mutate=None,
    extra_documents=(),
    extra_rows=(),
):
    catalog = doc("catalog", CATALOG, root)
    source = doc("detail", body, root)
    control = doc("thinking", CONTROL, root)
    params = doc("params", effort, root)
    price_doc = doc("pricing", HTML, root)
    proof = catalog.evidence(MID, "Synthetic model ID")
    row = {
        "model_id": MID,
        "catalog": True,
        "values": {"category": "text", "display_name": MID},
        "proof": dict.fromkeys(("model_id", "category", "display_name"), proof),
    }
    specs = detail(source, MID)
    if mutate:
        mutate(specs)
    prices = (
        [p for mid, p in pricing(price_doc) if mid == MID]
        if price_rows is None
        else price_rows
    )
    return merge(
        CONFIG,
        [
            row,
            specs,
            reasoning(control, params, MID),
            {"model_id": MID, "prices": prices},
            *extra_rows,
        ],
        {},
        {
            (d.sha, d.url, d.at, d.method): d.text
            for d in (catalog, source, control, params, price_doc, *extra_documents)
        },
        TIME[:10],
    )[0]


def test_alibaba_mode_proofs_default_and_v09(tmp_path):
    model = assemble(
        tmp_path, effort=EFFORT.replace("high | medium |", "high | outside |")
    )
    assert model["max_input_tokens"]["value"] == 810000
    assert model["max_input_tokens_by_mode"] == {
        "thinking": 730000,
        "non_thinking": 810000,
    }
    assert model["max_output_tokens"]["value"] == 65000
    assert model["max_output_tokens_by_mode"]["thinking"] == 150000
    assert model["reasoning"]["levels"] == ["low", "medium", "high"]
    assert any(m.startswith("V-09") for m in model["validation"]["messages"])
    toggle = reasoning(doc("thinking", CONTROL), doc("effort", EFFORT), MID)
    assert toggle["values"]["thinking"]["control"] == "toggle"
    labels = {
        field: (value, proof)
        for field, _, value, proof, expected in claims(model)
        if proof and expected
    }
    amount, proof = labels["max_input_tokens_by_mode.thinking"]
    assert amount == 730000 and "730,000" in proof["excerpt"]
    assert proof["excerpt"] in source_text(proof["raw_sha256"])
    no_default = "\n".join(
        line
        for line in DETAIL.splitlines()
        if not ("Input" in line and "default" in line)
    )
    assert "value" not in assemble(tmp_path, body=no_default)["max_input_tokens"]


def test_alibaba_rejects_bad_mode_proof_and_validates_input_context(tmp_path):
    body = DETAIL.replace("730,000", "1,200,000")
    assert any(
        m.startswith("V-06")
        for m in assemble(tmp_path, body=body)["validation"]["messages"]
    )
    bad_output = DETAIL.replace("150,000", "1,500,000")
    assert any(
        m.startswith("V-06")
        for m in assemble(tmp_path, body=bad_output)["validation"]["messages"]
    )

    def damage(row):
        row["limit_modes"]["max_input_tokens"]["thinking"]["evidence"]["excerpt"] = (
            "not on the page"
        )

    damaged = assemble(tmp_path, mutate=damage)
    assert damaged["max_input_tokens_by_mode"] == {"non_thinking": 810000}
    assert any(
        "max_input_tokens.thinking" in m for m in damaged["validation"]["messages"]
    )


def test_alibaba_conflicting_mode_limits_keep_both_proofs_without_false_changes(
    tmp_path,
):
    second_source = doc("other-detail", DETAIL.replace("730,000", "720,000"), tmp_path)
    second = detail(second_source, MID)
    model = assemble(tmp_path, extra_documents=(second_source,), extra_rows=(second,))
    mode = model["max_input_tokens"]["mode_conflicts"]["thinking"]
    assert {item["value"] for item in mode} == {720000, 730000}
    assert len({item["evidence"]["raw_sha256"] for item in mode}) == 2
    assert "thinking" not in model["max_input_tokens_by_mode"]
    assert {
        item[2]
        for item in claims(model)
        if item[:2] == ("max_input_tokens_by_mode.thinking", "conflict")
    } == {720000, 730000}
    updated = deepcopy(model)
    updated["max_input_tokens"]["mode_conflicts"]["thinking"][0]["evidence"][
        "fetched_at"
    ] = "2026-12-22T03:00:00+00:00"
    with database(tmp_path) as db:
        save(db, "repeat", CONFIG["vendor"], [updated], {MID: model}, TIME)
        assert not db.execute(
            "SELECT 1 FROM model_changes WHERE json_extract(info, '$.field')='max_input_tokens'"
        ).fetchone()


def test_alibaba_scoped_price_bands_validate_adjacent_steps(tmp_path):
    rates = [p for _, p in pricing(doc("price", HTML))]
    assert len(rates) == 9
    assert {p["region"] for p in rates} == {REGION}
    assert not {"39", "40", "41", "42", "0.20"} & {p["amount_usd"] for p in rates}
    input_steps = [
        p
        for p in rates
        if p["service_tier"] == "standard" and p["component"] == "input"
    ]
    ends = [prompt_token_bounds(p["condition"]["prompt_tokens"]) for p in input_steps]
    assert ends == [(0, 32000), (32001, 256000), (256001, 1000000)]
    output_steps = [p for p in rates if p["component"] == "output"]
    assert {
        (p["condition"]["mode"], prompt_token_bounds(p["condition"]["prompt_tokens"]))
        for p in output_steps
    } == {
        (mode, bounds)
        for mode in ("thinking", "non_thinking")
        for bounds in ((0, 256000), (256001, 1000000))
    }
    messages = assemble(tmp_path)["validation"]["messages"]
    bands = [m for m in messages if m.startswith("V-05")]
    assert len(bands) == 1 and "256000 → 256001" in bands[0]


def test_alibaba_promotion_requires_explicit_base_and_preserves_dates():
    rates = [p for _, p in pricing(doc("price", HTML)) if p["service_tier"] == "flex"]
    regular, promo = rates
    assert (Decimal(regular["amount_usd"]), Decimal(promo["amount_usd"])) == (
        Decimal("0.40"),
        Decimal("0.32"),
    )
    assert not regular["condition"] and promo["condition"] == {
        "promotion": "limited_time"
    }
    assert promo["effective_from"] is None and promo["effective_to"] is None
    dated = """<section data-region="Singapore" data-scope="International"><table>
<tr><th>Model ID</th><th>Component</th><th>Tier</th><th>Price</th><th>Starts</th><th>Ends</th></tr>
<tr><td>test-model</td><td>input</td><td>Flex</td><td>Original USD 0.40 (limited-time 20% discount)</td><td>2026-12-22</td><td>2026-12-25</td></tr>
</table></section>"""
    (_, base), (_, cap) = list(pricing(doc("dates", dated)))
    assert "effective_to" not in base
    assert (cap["effective_from"], cap["effective_to"]) == ("2026-12-22", "2026-12-25")


def test_alibaba_cache_rejects_wrong_ttl_partial_match_and_conflicting_rates():
    candidates = list(pricing(doc("pricing", HTML)))
    for declaration in (
        "Write 1h 125%; Write 5m 200%",
        "Write 5m 1125%",
        "Write 5m 125%; Write 5m 150%",
        "Hit 125%",
    ):
        result = cached_rate(
            doc("cache", declaration),
            mid=MID,
            raw="125%",
            component="cache_write",
            ttl="5m",
            region=REGION,
            tier="standard",
            condition={"prompt_tokens": "(256000,1000000]"},
            candidates=candidates,
        )
        assert result["status"] == "parse_failed"
        assert "amount_usd" not in result


def test_alibaba_cache_exact_basis_and_evidence_retention(tmp_path):
    base_doc = doc("pricing-old", HTML, tmp_path)
    new_doc = doc("pricing-new", HTML.replace("USD 2</td>", "USD 3.00</td>"), tmp_path)
    percent = doc("cache", "Write 5m 125%; Write 1h 200%; Hit 10%", tmp_path)
    old_prices = list(pricing(base_doc))
    new_prices = list(pricing(new_doc))
    conditions = {"prompt_tokens": "(256000,1000000]"}

    def compute(raw, component, ttl, candidates, **edits):
        args = {
            "mid": MID,
            "raw": raw,
            "component": component,
            "ttl": ttl,
            "region": REGION,
            "tier": "standard",
            "condition": conditions,
            "candidates": candidates,
        }
        return cached_rate(percent, **(args | edits))

    derived = [
        compute("125%", "cache_write", "5m", old_prices),
        compute("200%", "cache_write", "1h", old_prices),
        compute("10%", "cache_read", None, old_prices),
    ]
    assert [Decimal(p["amount_usd"]) for p in derived] == [
        Decimal("2.50"),
        Decimal("4.00"),
        Decimal("0.20"),
    ]
    assert [p["raw_value"] for p in derived] == ["125%", "200%", "10%"]
    assert [p["evidence"]["excerpt"] for p in derived] == [
        "Write 5m 125%",
        "Write 1h 200%",
        "Hit 10%",
    ]
    assert {p["basis_evidence"]["raw_sha256"] for p in derived} == {base_doc.sha}
    assert [p["condition"].get("cache_ttl") for p in derived] == ["5m", "1h", None]
    bad = [
        compute("125%", "cache_write", "5m", old_prices, tier="other"),
        compute("125%", "cache_write", "5m", old_prices, region="other"),
        compute("125%", "cache_write", "5m", old_prices, mid="test-other"),
        compute(
            "125%",
            "cache_write",
            "5m",
            old_prices,
            condition={"prompt_tokens": "[0,10]"},
        ),
        compute("125%", "cache_write", "5m", old_prices + new_prices),
    ]
    assert all(p["status"] == "parse_failed" and "amount_usd" not in p for p in bad)
    replacement = compute("125%", "cache_write", "5m", new_prices)

    model = assemble(tmp_path)
    model["prices"] = [derived[0]]
    changed = deepcopy(model)
    changed["prices"] = [replacement]
    unrelated = doc("unrelated", "discard", tmp_path)
    with database(tmp_path) as db:
        for raw_doc in (base_doc, new_doc, percent, unrelated):
            db.execute(
                "INSERT INTO source_fetches VALUES (?,?,?,?,?)",
                ("first", CONFIG["vendor"], raw_doc.sha, TIME, "{}"),
            )
        save(db, "first", CONFIG["vendor"], [model], {}, TIME)
        save(db, "second", CONFIG["vendor"], [changed], {MID: model}, TIME)
        save(db, "third", CONFIG["vendor"], [changed], {MID: changed}, TIME)
        events = [
            json.loads(row[0])
            for row in db.execute("SELECT info FROM price_events ORDER BY rowid")
        ]
        assert [event["event"] for event in events] == ["added", "increase"]
        assert (
            events[-1]["old_basis_evidence"]["raw_sha256"],
            events[-1]["new_basis_evidence"]["raw_sha256"],
        ) == (base_doc.sha, new_doc.sha)
        cleanup(db, "2027-12-21T03:00:00+00:00", snapshot_days=0)
    assert source_text(base_doc.sha) and source_text(new_doc.sha)
    assert source_text(percent.sha)
    assert not (tmp_path / "raw" / (unrelated.sha + ".gz")).exists()

    for patch in (
        {"excerpt": "invented"},
        {"source_url": "https://outside.invalid/base.md"},
        {"raw_sha256": "a" * 64},
    ):
        invalid = deepcopy(derived[0])
        invalid["basis_evidence"].update(patch)
        rejected = assemble(
            tmp_path, price_rows=[invalid], extra_documents=(percent, base_doc)
        )
        assert rejected["prices"][0]["status"] == "parse_failed"
        assert "amount_usd" not in rejected["prices"][0]
        with database(tmp_path) as db:
            save(
                db,
                f"invalid-{next(iter(patch))}",
                CONFIG["vendor"],
                [rejected],
                {MID: changed},
                TIME,
            )
            assert not db.execute(
                "SELECT 1 FROM price_events WHERE event='removed'"
            ).fetchone()
