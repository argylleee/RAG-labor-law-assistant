import html
import logging
import re
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from laborlaw import web
from laborlaw.answer import Claim, Draft
from laborlaw.corpus import load_corpus
from laborlaw.pipeline import Kind, Outcome
from laborlaw.search import Hit, build_index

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


DAY = date(2026, 12, 1)
QUESTION = "Tinanggal ako after 8 months, walang notice."


def real(provision_id):
    return next(p for p in CORPUS if p.provision_id == provision_id)


def hits(*provision_ids):
    return tuple(Hit(real(i), real(i).text, "search") for i in provision_ids)


def answered(quote="an employee who is allowed to work after a probationary period", **changes):
    draft = Draft(
        can_answer=True,
        answer="Regular ka na.",
        assumptions=changes.pop("assumptions", []),
        claims=[Claim(text="Lampas na sa probation.", provision_id="lc-296", quote=quote)],
    )
    fields = {"draft": draft, "hits": hits("lc-294", "lc-296"), "event_date": DAY}
    return Outcome(Kind.ANSWER, "", **fields | {"language": "taglish"} | changes)


@pytest.fixture
def fake_ask(monkeypatch):
    """Replaces the pipeline. Set `result` to an Outcome or an exception, then read `calls`."""

    class FakeAsk:
        result = answered()

        def __init__(self):
            self.calls = []

        def __call__(self, searcher, llm, question, **kwargs):
            self.calls.append({"question": question, **kwargs})
            if isinstance(self.result, Exception):
                raise self.result
            return self.result

    fake = FakeAsk()
    monkeypatch.setattr(web, "ask", fake)
    return fake


def post(client, status=200, **fields):
    page = client.post("/", data=fields)
    assert page.status_code == status, page.text
    return page.text


def main_text(page):
    """What a reader sees in the main part: no tags, one space between words."""
    main = page.split("<main", 1)[1].split("</main>", 1)[0].split(">", 1)[1]
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", main)).split())


def test_answer_shows_each_point_with_its_article_and_exact_quote(client, fake_ask):
    text = main_text(post(client, question=QUESTION))
    assert QUESTION in text and "Regular ka na." in text
    assert "Lampas na sa probation. Article 296 formerly 281 Probationary Employment" in text
    assert "“An employee who is allowed to work after a probationary period”" in text
    assert "In force since November 1, 1974." in text
    assert "Article 294" not in text  # found, but not used by the answer


def test_quote_that_is_not_in_the_law_is_never_shown(client, fake_ask):
    fake_ask.result = answered(quote="an employee is always regular from the first day")
    text = main_text(post(client, question=QUESTION))
    assert "could not match it to the exact words of the law" in text
    assert "Regular ka na." not in text and "always regular" not in text
    assert "Article 294" in text and "Article 296" in text


def test_answer_text_is_marked_with_its_language(client, fake_ask):
    assert '<p lang="fil">Regular ka na.</p>' in post(client, question=QUESTION)
    fake_ask.result = answered(language="english")
    assert "<p>Regular ka na.</p>" in post(client, question=QUESTION)


def test_assumptions_are_shown_only_when_there_are_some(client, fake_ask):
    assert "What this answer assumes" not in post(client, question=QUESTION)
    fake_ask.result = answered(assumptions=["Hindi ka apprentice."])
    text = main_text(post(client, question=QUESTION))
    assert "What this answer assumes Hindi ka apprentice." in text


def test_follow_up_carries_the_question_and_only_the_typed_date(client, fake_ask):
    fake_ask.result = Outcome(Kind.FOLLOW_UP, "Kailan ka natanggal?", event_date=DAY)
    page = html.unescape(post(client, question=QUESTION))
    assert "Kailan ka natanggal?" in main_text(page)
    assert f'<input type="hidden" name="original" value="{QUESTION}">' in page
    assert '<input type="hidden" name="event_date" value="">' in page
    page = post(client, question=QUESTION, event_date="2026-12-01")
    assert '<input type="hidden" name="event_date" value="2026-12-01">' in page


def test_reply_is_sent_with_the_original_question(client, fake_ask):
    text = main_text(post(client, original=QUESTION, event_date="2026-12-01", reply="Walang dahilan"))
    call = fake_ask.calls[0]
    assert (call["question"], call["reply"]) == (QUESTION, "Walang dahilan")
    assert call["event_date"] == DAY and call["today"] == web.today()
    assert QUESTION in text and "Walang dahilan" in text


def test_first_question_has_no_reply_and_no_date(client, fake_ask):
    post(client, question=QUESTION, event_date="")
    assert fake_ask.calls[0]["reply"] is None and fake_ask.calls[0]["event_date"] is None


def test_matching_articles_are_shown_when_there_is_no_answer(client):
    text = main_text(post(client, question="dismissed during probationary employment"))
    assert "We cannot write an answer right now. Please try again later." in text
    assert "Article 296 formerly 281 Probationary Employment" in text


def test_refusal_shows_the_reason_and_no_articles(client, fake_ask):
    fake_ask.result = Outcome(Kind.DECLINED, "Not covered.", hits=hits("lc-296"), event_date=DAY)
    text = main_text(post(client, question=QUESTION))
    assert "Not covered." in text and "Article" not in text


def test_article_lookup_explains_the_renumbering(client, fake_ask):
    fake_ask.result = Outcome(Kind.ARTICLE, "", articles=(real("lc-282"), real("lc-297")))
    text = main_text(post(client, question="What does Article 282 say?"))
    assert "renumbered in 2015, so one number can mean two articles" in text
    assert "Article 282" in text and "Article 297 formerly 282 Termination by Employer" in text


def test_article_lookup_labels_law_that_has_ended(client, fake_ask):
    ended = (real("lc-old-130"), next(p for p in CORPUS if p.status == "superseded"))
    fake_ask.result = Outcome(Kind.ARTICLE, "No article 999.", articles=ended)
    text = main_text(post(client, question="Article 130"))
    assert "Former Article 130" in text and "No article 999." in text
    assert "Repealed. This is no longer the law since June 21, 2011." in text
    assert f"Replaced by a newer version on {web.long_date(ended[1].effective_to)}." in text


def test_long_article_text_can_be_opened_in_full(client, fake_ask):
    page = post(client, question=QUESTION)
    assert page.count("Read the whole article") == 1
    assert "covered by an apprenticeship agreement" in main_text(page)
    fake_ask.result = Outcome(Kind.ARTICLE, "", articles=(real("lc-296"),))
    assert "Read the whole article" not in post(client, question="Article 296")


def test_question_of_1000_characters_with_line_breaks_is_accepted(client, fake_ask):
    question = "a\r\n" * 499 + "bc"
    post(client, question=question)
    assert fake_ask.calls[0]["question"] == "a\n" * 499 + "bc"
    assert len(fake_ask.calls[0]["question"]) == 1000


@pytest.mark.parametrize("extra", [{}, {"original": QUESTION}])
def test_longer_text_is_refused_and_kept_in_the_box(client, fake_ask, extra):
    field = "reply" if extra else "question"
    page = post(client, status=400, **{field: "x" * 1001}, **extra)
    assert "1,000 characters" in page and "x" * 1001 + "</textarea>" in page
    assert fake_ask.calls == []


def test_overlong_original_question_is_refused(client, fake_ask):
    post(client, status=400, original="x" * 1001, reply="ok")
    assert fake_ask.calls == []


@pytest.mark.parametrize("fields", [{}, {"question": " \r\n "}, {"original": QUESTION, "reply": " "}])
def test_blank_question_or_reply_is_refused(client, fake_ask, fields):
    page = post(client, status=400, **fields)
    assert "Please write" in page and fake_ask.calls == []
    assert ("original" in fields) == (QUESTION in page)


@pytest.mark.parametrize("value", ["2026-13-40", "yesterday", "20261201T00"])
def test_bad_date_is_refused(client, fake_ask, value):
    page = post(client, status=400, question=QUESTION, event_date=value)
    assert "That date does not look right" in page and QUESTION in page
    assert fake_ask.calls == []


def test_todays_date_in_manila_is_accepted(client, monkeypatch):
    monkeypatch.setattr(web, "today", lambda: date(2026, 12, 27))  # still the 26th in UTC
    text = main_text(post(client, question="dismissed on probation", event_date="2026-12-27"))
    assert "This service covers dates" not in text and "Article" in text


def test_markup_in_a_question_is_shown_as_text(client, fake_ask):
    bad = '</textarea><script>x</script>" autofocus'
    follow_up = Outcome(Kind.FOLLOW_UP, bad)
    declined = Outcome(Kind.DECLINED, bad)
    for fake_ask.result in (answered(), follow_up, declined, RuntimeError()):
        status = 500 if isinstance(fake_ask.result, Exception) else 200
        page = post(client, status=status, question=bad)
        assert "<script>x" not in page and '" autofocus' not in page


def test_result_is_not_stored_by_the_browser(client, fake_ask):
    assert client.post("/", data={"question": QUESTION}).headers["cache-control"] == "no-store"
    assert client.post("/", data={}).headers["cache-control"] == "no-store"


def test_question_is_not_logged(client, fake_ask, caplog):
    fake_ask.result = RuntimeError("SECRET-CAUSE")
    with caplog.at_level(logging.DEBUG):
        page = post(client, status=500, question="SECRET-QUESTION")
    assert "Something went wrong on our side. Please try again." in page
    assert "SECRET-QUESTION</textarea>" in page and "SECRET-CAUSE" not in page
    assert "RuntimeError" in caplog.text and "SECRET" not in caplog.text
