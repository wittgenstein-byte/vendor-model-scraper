"""Test-side capture of documents for independent excerpt assertions."""

from core.sources import prepare_body

bodies = {}


def capture_body(body):
    sha, text, redacted = prepare_body(body)
    bodies[sha] = text
    return sha, text, redacted


def source_text(sha):
    return bodies[sha]
