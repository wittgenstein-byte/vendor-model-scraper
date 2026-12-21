"""Shared validation of a claim against its archived source."""

from .sources import read_raw, trusted

PROOF_FIELDS = (
    "source_url",
    "fetched_at",
    "locator",
    "raw_sha256",
    "excerpt",
    "method",
)


def requires_price_basis(price):
    return "basis_evidence" in price or price.get("raw_unit") in {
        "multiple_of_input",
        "multiple_of_standard",
        "discount_from_standard",
        "premium_over_standard",
    }


def evidence_error(proof, config, root, documents, cache):
    if not isinstance(proof, dict) or not all(
        isinstance(proof.get(key), str) and proof[key].strip() for key in PROOF_FIELDS
    ):
        return "missing_evidence"
    if not trusted(proof["source_url"], config):
        return "invalid_url"
    sha = proof["raw_sha256"]
    if sha not in cache:
        try:
            cache[sha] = (read_raw(root, sha), None)
        except FileNotFoundError:
            cache[sha] = ("", "raw_missing")
        except (OSError, ValueError, EOFError):
            cache[sha] = ("", "raw_invalid")
    raw, error = cache[sha]
    if error:
        return error
    signature = (sha, proof["source_url"], proof["fetched_at"], proof["method"])
    if signature not in documents:
        return "source_mismatch"
    if len(proof["excerpt"]) > 300 or proof["excerpt"] not in raw:
        return "excerpt_mismatch"
    return None
