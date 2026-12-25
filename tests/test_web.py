from fastapi.testclient import TestClient

from laborlaw import web


def test_healthz_returns_the_startup_timing_without_embedding_again(monkeypatch):
    calls = []

    class FakeEmbedder:
        def __init__(self, model_dir):
            pass

        def embed_queries(self, texts):
            calls.append(texts)

    monkeypatch.setattr(web, "Embedder", FakeEmbedder)
    monkeypatch.setattr(web.settings, "USE_VECTORS", True)
    with TestClient(web.app) as client:
        first = client.get("/healthz").json()
        second = client.get("/healthz").json()
    assert first == second and first["ok"] is True and isinstance(first["embed_ms"], int)
    assert len(calls) == 1


def test_healthz_without_vectors_does_not_load_the_model(monkeypatch):
    monkeypatch.setattr(web, "Embedder", None)  # calling it would raise
    monkeypatch.setattr(web.settings, "USE_VECTORS", False)
    with TestClient(web.app) as client:
        assert client.get("/healthz").json() == {"ok": True, "embed_ms": None}
