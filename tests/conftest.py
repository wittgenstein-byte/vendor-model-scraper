import pytest
from source_bodies import bodies, capture_body

from core import sources


@pytest.fixture(autouse=True)
def capture_source_bodies(request, monkeypatch):
    if not getattr(request.module, "capture_documents", False):
        yield
        return
    bodies.clear()
    monkeypatch.setattr(sources, "prepare_body", capture_body)
    yield
    bodies.clear()
