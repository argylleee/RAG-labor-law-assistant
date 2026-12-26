import html
import re
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from laborlaw import web
from laborlaw.corpus import load_corpus
from laborlaw.search import build_index

CORPUS = load_corpus(Path("data/provisions.json"))


@pytest.fixture(scope="module")
def index_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("index") / "index"
    build_index(CORPUS, None, out)
    return out


@pytest.fixture
def client(index_dir, monkeypatch):
    """The app with keyword search and no AI key."""
    monkeypatch.setattr(web.settings, "USE_VECTORS", False)
    monkeypatch.setattr(web.settings, "INDEX_DIR", index_dir)
    monkeypatch.setattr(web.settings, "groq_api_key", lambda: None)
    with TestClient(web.app) as client:
        yield client


def test_healthz_returns_the_startup_timing_without_embedding_again(monkeypatch):
    calls = []

    class FakeEmbedder:
        def __init__(self, model_dir):
            pass

        def embed_queries(self, texts):
            calls.append(texts)

    monkeypatch.setattr(web, "Embedder", FakeEmbedder)
    monkeypatch.setattr(web, "Searcher", lambda index_dir, embedder: None)
    monkeypatch.setattr(web.settings, "USE_VECTORS", True)
    with TestClient(web.app) as client:
        first = client.get("/healthz").json()
        second = client.get("/healthz").json()
    assert first == second and first["ok"] is True and isinstance(first["embed_ms"], int)
    assert len(calls) == 1


def test_healthz_without_vectors_does_not_load_the_model(client, monkeypatch):
    monkeypatch.setattr(web, "Embedder", None)  # calling it would raise
    with TestClient(web.app) as client:
        assert client.get("/healthz").json() == {"ok": True, "embed_ms": None}


def test_home_page_asks_the_question(client):
    page = client.get("/")
    text = html.unescape(page.text)
    assert page.status_code == 200
    assert "Tinanggal ka ba sa trabaho?" in text
    assert 'maxlength="1000"' in text and 'spellcheck="false"' in text
    assert "your question is sent to another company's AI" in " ".join(text.split())
    assert "Groq" not in text


def test_example_link_fills_in_the_question(client):
    page = html.unescape(client.get("/?example=2").text)
    assert f">{web.EXAMPLES[1]}</textarea>" in page


@pytest.mark.parametrize("value", ["0", "4", "x", "-1", ""])
def test_unknown_example_shows_an_empty_form(client, value):
    page = client.get("/", params={"example": value})
    assert page.status_code == 200 and "></textarea>" in page.text


def test_footer_says_when_the_law_was_checked(client):
    assert "Laws last checked September 4, 2026" in client.get("/").text


def test_pages_only_load_our_own_files(client):
    page = client.get("/")
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert not re.search(r'(src|href)="https?://(?!dole\.gov\.ph)', page.text)
    assert "style=" not in page.text  # the policy would block it


def test_style_and_fonts_are_served(client):
    assert client.get("/static/page.css").status_code == 200
    for name in ("besley-800.woff2", "libre-franklin.woff2"):
        assert client.get(f"/static/fonts/{name}").content[:4] == b"wOF2"


def test_today_is_the_date_in_the_philippines():
    assert web.today(datetime(2026, 12, 26, 15, 59, tzinfo=UTC)) == date(2026, 12, 26)
    assert web.today(datetime(2026, 12, 26, 16, 0, tzinfo=UTC)) == date(2026, 12, 27)
