"""Validate source metadata and, during collection, the in-memory excerpt."""

import re

from .sources import trusted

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


def evidence_metadata_error(proof, config, signatures):
    if not isinstance(proof, dict) or not all(
        isinstance(proof.get(key), str) and proof[key].strip() for key in PROOF_FIELDS
    ):
        return "missing_evidence"
    if not trusted(proof["source_url"], config):
        return "invalid_url"
    sha = proof["raw_sha256"]
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        return "invalid_digest"
    if signature(proof) not in signatures:
        return "source_mismatch"
    if len(proof["excerpt"]) > 300:
        return "excerpt_mismatch"
    return None


def signature(proof):
    return tuple(
        proof[key] for key in ("raw_sha256", "source_url", "fetched_at", "method")
    )


def evidence_error(proof, config, documents):
    error = evidence_metadata_error(proof, config, documents)
    if error:
        return error
    if proof["excerpt"] not in documents[signature(proof)]:
        return "excerpt_mismatch"
    return None
