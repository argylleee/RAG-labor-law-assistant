import html
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from laborlaw import settings, web
from laborlaw.answer import Claim, Draft
from laborlaw.corpus import load_corpus
from laborlaw.law import key
from laborlaw.pipeline import Kind, Outcome
from laborlaw.search import Hit, build_index
from laborlaw.texts import Text

CORPUS = load_corpus(Path("data/provisions.json"))


@pytest.fixture(scope="module")
def index_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("index") / "index"
    build_index(CORPUS, None, out)
    return out


@pytest.fixture
def tagalog(index_dir, monkeypatch):
    """The app as a first-time visitor sees it, with keyword search and no AI key."""
    monkeypatch.setattr(web.settings, "USE_VECTORS", False)
    monkeypatch.setattr(web.settings, "INDEX_DIR", index_dir)
    monkeypatch.setattr(web.settings, "gemini_api_key", lambda: None)
    with TestClient(web.app) as client:
        yield client


@pytest.fixture
def client(tagalog):
    """The same visitor after choosing English."""
    tagalog.cookies.set("lang", "en")
    return tagalog


def test_pages_are_in_tagalog_until_english_is_chosen(tagalog):
    page = tagalog.get("/").text
    assert '<html lang="fil">' in page and "Laws last checked" not in main_and_footer(page)
    tagalog.cookies.set("lang", "en")
    page = tagalog.get("/").text
    assert '<html lang="en">' in page and "Laws last checked" in main_and_footer(page)


@pytest.mark.parametrize("value", ["xx", "", "EN"])
def test_unknown_language_means_tagalog(tagalog, value):
    page = tagalog.get("/", headers={"cookie": f"lang={value}"}).text
    assert '<html lang="fil">' in page


def test_each_text_carries_the_other_language(tagalog):
    page = html.unescape(tagalog.get("/").text)
    assert 'data-other="Get help">Tulong</a>' in page
    assert 'data-other="Laws last checked September 4, 2026."' in page


def test_text_is_escaped_in_both_places():
    context = {"language": "en"}
    markup = str(web.t(context, Text('<i>"', '<b>"'), tag="p", id="x"))
    assert markup == '<p id="x" data-other="&lt;i&gt;&#34;">&lt;b&gt;&#34;</p>'


def test_text_in_one_language_only_is_not_swapped():
    assert "data-other" not in web.t({"language": "en"}, same("Kailan?"))


@pytest.mark.parametrize(
    ("next_page", "target"),
    [
        ("/", "/"),
        ("/law", "/law"),
        ("/law/297", "/law/297"),
        ("/law/old-130", "/law/old-130"),
        ("/help", "/help"),
        ("//evil.example", "/"),
        ("https://evil.example", "/"),
        ("/\\evil.example", "/"),
        ("/law/297\n", "/"),
        ("/healthz", "/"),
        ("", "/"),
    ],
)
def test_language_form_returns_only_to_our_pages(tagalog, next_page, target):
    form = {"lang": "en", "next": next_page}
    answer = tagalog.post("/language", data=form, follow_redirects=False)
    assert (answer.status_code, answer.headers["location"]) == (303, target)
    assert answer.headers["set-cookie"].startswith("lang=en;")


def test_language_form_ignores_other_languages(tagalog):
    answer = tagalog.post("/language", data={"lang": "x\r\ny"}, follow_redirects=False)
    assert answer.headers["set-cookie"].startswith("lang=fil;")


def test_language_form_on_a_result_goes_back_to_ask(client, fake_ask):
    assert 'name="next" value="/"' in post(client, question=QUESTION)


def test_unknown_page_uses_the_site_layout(client):
    page = client.get("/nothing")
    assert page.status_code == 404
    assert "Artikulo" in page.text and "This page does not exist." in page.text


def test_head_request_to_the_home_page_works(client):  # uptime checkers send these
    assert client.head("/").status_code == 200


def test_file_sent_as_a_question_gets_a_page(client, fake_ask):
    page = client.post("/", files={"question": b"SECRET"})
    assert page.status_code == 400 and "Please write what happened first." in page.text
    assert "SECRET" not in page.text and fake_ask.calls == []


def test_icon_is_served_and_allowed(client):
    page = client.get("/")
    assert '<link rel="icon" href="/static/icon.svg"' in page.text
    assert "img-src 'self'" in page.headers["content-security-policy"]
    assert client.get("/static/icon.svg").headers["content-type"].startswith("image/svg+xml")


def test_healthz_returns_the_startup_timing_without_embedding_again(monkeypatch):
    calls = []

    class FakeEmbedder:
        def __init__(self, model_dir):
            pass

        def embed_queries(self, texts):
            calls.append(texts)

    monkeypatch.setattr(web, "Embedder", FakeEmbedder)
    searcher = SimpleNamespace(corpus=())
    monkeypatch.setattr(web, "Searcher", lambda index_dir, embedder: searcher)
    monkeypatch.setattr(web.settings, "USE_VECTORS", True)
    with TestClient(web.app) as client:
        first = client.get("/healthz").json()
        second = client.get("/healthz").json()
    assert first == second and first["ok"] is True and isinstance(first["embed_ms"], int)
    assert len(calls) == 1


def test_healthz_without_vectors_does_not_load_the_model(client, monkeypatch):
    monkeypatch.setattr(web, "Embedder", None)  # calling it would raise
    with TestClient(web.app) as restarted:
        assert restarted.get("/healthz").json() == {"ok": True, "embed_ms": None}


def test_home_page_asks_the_question(client):
    page = client.get("/")
    text = html.unescape(page.text)
    assert page.status_code == 200
    assert "Did you lose your job?" in main_text(page.text)
    assert 'maxlength="1000"' in text and 'spellcheck="false"' in text
    assert "Another company's AI writes the answer" in main_text(page.text)
    assert not re.search("Groq|Gemini|Google", text)


def test_home_lists_the_nine_dismissal_articles_with_both_numbers(client):
    page = client.get("/").text
    numbers = ["292", "294", "295", "296", "297", "298", "299", "300", "301"]
    assert re.findall(r'<li><a href="/law/([^"]+)"', page) == numbers
    text = main_text(page)
    assert "Article 297, formerly 282" in text and "The reasons you can be fired for" in text


def test_home_has_a_box_for_an_article_number(client):
    assert re.search(r'<form[^>]* action="/law">.*?name="number"', client.get("/").text, re.DOTALL)


def test_every_article_page_opens(client):
    assert {client.get(f"/law/{key(p)}").status_code for p in CORPUS} == {200}


def test_article_page_shows_the_whole_law_and_its_dates(client):
    text = main_text(client.get("/law/297").text)
    assert "Article 297, formerly 282" in text and "Termination by Employer" in text
    assert " ".join(real("lc-297").text.split()) in text
    assert "In force since November 1, 1974" in text and "DOLE Labor Code, 2022 edition" in text
    assert "Article 282 is a different article now" in text


@pytest.mark.parametrize("name", ["297abc", "9999", "lc-297", "%00", "9" * 5000, "old-297"])
def test_unknown_article_is_not_found(client, name):
    page = client.get(f"/law/{name}")
    assert page.status_code == 404 and "This page does not exist." in page.text


def test_list_of_the_law_links_every_article(client):
    page = client.get("/law").text
    assert {key(p) for p in CORPUS} == set(re.findall(r'href="/law/([^"]+)"', page))


def test_number_with_two_meanings_shows_both(client):
    page = client.get("/law", params={"number": "282"}).text
    assert 'href="/law/282"' in page and 'href="/law/297"' in page
    text = main_text(page)
    assert "Two articles have the number 282. Which one do you need?" in text
    assert "282 today" in text and "282 before 2015" in text


@pytest.mark.parametrize(
    ("typed", "name"), [("1", "1"), (" 262-a ", "276"), ("Article 1", "1"), ("Art. 262-A", "276")]
)
def test_number_with_one_meaning_opens_the_article(client, typed, name):
    page = client.get("/law", params={"number": typed}, follow_redirects=False)
    assert (page.status_code, page.headers["location"]) == (303, f"/law/{name}")


@pytest.mark.parametrize("typed", ["999", "1,000", "Article 1.000", '"><script>x', "9" * 5000])
def test_unknown_number_says_so_and_keeps_the_box(client, typed):
    page = client.get("/law", params={"number": typed})
    assert page.status_code == 404 and "Artikulo has no Labor Code article numbered" in page.text
    assert "<script>x" not in page.text and 'name="number"' in page.text


def test_empty_number_shows_the_list(client):
    assert client.get("/law?number=").status_code == 200


def test_ended_article_says_so_before_its_text(client):
    text = main_text(client.get("/law/old-130").text)
    ended = text.index("Repealed. This is no longer the law since June 21, 2011.")
    assert ended < text.index(" ".join(real("lc-old-130").text.split())[:60])


def test_article_pages_never_call_the_ai(client):
    client.app.state.llm = None  # any use would raise
    for address in ("/law", "/law/297", "/law?number=282"):
        assert client.get(address).status_code == 200


def test_help_gives_the_official_hotline_and_filing_page(client):
    page = client.get("/help").text
    assert 'href="tel:1530"' in page and 'href="https://arms.dole.gov.ph/"' in page
    assert "1349" not in page and "December 27, 2026" in page


def test_help_does_not_state_unconfirmed_facts(client):
    text = main_text(client.get("/help").text)
    assert "Ask DOLE about any fees and how long you have to file." in text


def test_about_explains_ai_and_cookies_without_provider_names(client):
    page = client.get("/about").text
    text = main_text(page)
    assert "another company's AI" in text and "two cookies" in text
    assert f"for dates from {web.long_date(settings.COVERAGE_START)}" in text
    assert not re.search(r"gemini|google|groq", page, re.IGNORECASE)


@pytest.mark.parametrize("address", ["/", "/law", "/help", "/about"])
def test_header_marks_the_current_page(client, address):
    header = client.get(address).text.split("<main", 1)[0]
    assert header.count('aria-current="page"') == 1
    assert re.search(rf'<a[^>]*href="{address}"[^>]*aria-current="page"', header)


def test_footer_says_when_the_law_was_checked(client):
    assert "Laws last checked September 4, 2026." in main_and_footer(client.get("/").text)


def test_pages_only_load_our_own_files(client):
    page = client.get("/")
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert not re.search(r'(src|href)="https?://(?!dole\.gov\.ph)', page.text)
    assert "style=" not in page.text  # the policy would block it


def test_style_and_fonts_are_served(client):
    assert client.get("/static/page.css").status_code == 200
    for name in ("besley.woff2", "libre-franklin.woff2"):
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


def same(text):
    return Text(text, text)


REGULAR = (
    "An employee who is allowed to work after a probationary period shall be considered a "
    "regular employee."
)


def marks(page):
    found = re.findall(r"<mark[^>]*>(.*?)</mark>", page, re.DOTALL)
    return [" ".join(html.unescape(re.sub(r"<[^>]*>", " ", words)).split()) for words in found]


def answered(quote="an employee who is allowed to work after a probationary period", **changes):
    draft = Draft(
        can_answer=True,
        answer="Regular ka na.",
        assumptions=changes.pop("assumptions", []),
        claims=[Claim(text="Lampas na sa probation.", provision_id="lc-296", quote=quote)],
    )
    fields = {"draft": draft, "hits": hits("lc-294", "lc-296"), "event_date": DAY}
    return Outcome(Kind.ANSWER, same(""), **fields | {"language": "taglish"} | changes)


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


def main_and_footer(page):
    """The text as shown, without the other language in the attributes."""
    return html.unescape(re.sub(r"<[^>]*>", "", page.split("<main", 1)[1]))


def main_text(page):
    """What a reader sees in the main part before opening anything."""
    main = page.split("<main", 1)[1].split("</main>", 1)[0].split(">", 1)[1]
    main = re.sub(r"(<summary[^>]*>.*?</summary>).*?</details>", r"\1", main, flags=re.DOTALL)
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", main)).split())


def test_answer_shows_the_article_with_its_exact_words_marked(client, fake_ask):
    page = post(client, question=QUESTION)
    text = main_text(page)
    assert QUESTION in text and "Regular ka na." in text
    assert "Lampas na sa probation. Article 296, formerly 281" in text
    assert "Based on the law on December 1, 2026." in text
    assert " ".join(real("lc-296").text.split()) in text  # short enough to show whole
    assert "Read the whole article" not in text
    assert marks(page) == [REGULAR]
    assert "Article 294" not in text  # found, but not used by the answer


def claims(*pairs):
    return [Claim(text=text, provision_id=name, quote=quote) for text, name, quote in pairs]


def drafted(claims, answer="x"):
    return Draft(can_answer=True, answer=answer, assumptions=[], claims=claims)


def test_article_cited_twice_is_shown_once_with_both_notes(client, fake_ask):
    draft = drafted(
        claims(
            ("Una.", "lc-296", "Probationary employment shall not exceed six (6) months"),
            ("Iba.", "lc-294", "An employee who is unjustly dismissed from work"),
            ("Pangalawa.", "lc-296", "shall be considered a regular employee"),
        )
    )
    fake_ask.result = answered(draft=draft)
    page = post(client, question=QUESTION)
    text = main_text(page)
    assert text.count("Article 296, formerly 281") == 1 and len(marks(page)) == 3
    assert "Una. Pangalawa. Article 296" in text and text.index("Una.") < text.index("Iba.")


def test_long_article_shows_only_the_marked_paragraphs(client, fake_ask):
    quote = "the employer shall furnish the worker whose employment is sought to be terminated"
    draft = drafted(claims(("Notice.", "lc-292", quote)))
    fake_ask.result = answered(draft=draft, hits=hits("lc-292"))
    page = post(client, question=QUESTION)
    text = main_text(page)
    assert "(b) Subject to the constitutional right" in text
    assert "(a) " not in text and "… (b)" in text and "Read the whole article" in text
    whole = html.unescape(re.sub(r"<[^>]*>", " ", page.split("<details", 1)[1]))
    assert " ".join(real("lc-292").text.split()) in " ".join(whole.split())


def test_answer_translates_an_old_number_inside_the_law(client, fake_ask):
    quote = "the employer shall furnish the worker whose employment is sought to be terminated"
    draft = drafted(claims(("Notice.", "lc-292", quote)))
    fake_ask.result = answered(draft=draft, hits=hits("lc-292"))
    page = post(client, question=QUESTION)
    assert "The Article 283 mentioned here is now Article 298." in main_text(page)
    assert re.search(r'<a [^>]*href="/law/298"[^>]*target="_blank"', page)


def test_retirement_pay_is_shown_with_its_exemption(client, fake_ask):
    quote = "shall be entitled to retirement pay equivalent to at least one-half (1/2) month salary"
    draft = drafted(claims(("Retired.", "lc-302", quote)))
    fake_ask.result = answered(draft=draft, hits=hits("lc-302"))
    assert "not more than ten (10) employees" in main_text(post(client, question=QUESTION))


def test_long_answer_uses_the_smaller_size(client, fake_ask):
    for length, name in ((160, "short"), (161, "short long")):
        fake_ask.result = answered(
            draft=drafted(answered().draft.claims, answer="x" * length), language="english"
        )
        assert f'<p class="{name}" lang="en">x' in post(client, question=QUESTION)


def test_links_beside_an_answer_open_in_a_new_tab(client, fake_ask):
    main = post(client, question=QUESTION).split("<main", 1)[1].split("</main>")[0]
    for link in re.findall(r"<a [^>]*>", main):
        assert 'target="_blank" rel="noopener"' in link or 'href="/"' in link


def test_quote_that_is_not_in_the_law_is_never_shown(client, fake_ask):
    fake_ask.result = answered(quote="an employee is always regular from the first day")
    text = main_text(post(client, question=QUESTION))
    assert "could not match it to the exact words of the law" in text
    assert "Regular ka na." not in text and "always regular" not in text
    assert "Article 294" in text and "Article 296" in text


def test_answer_text_is_marked_with_its_language(client, fake_ask):
    assert '<p class="short" lang="fil">Regular ka na.</p>' in post(client, question=QUESTION)
    fake_ask.result = answered(language="english")
    assert '<p class="short" lang="en">Regular ka na.</p>' in post(client, question=QUESTION)


def test_assumptions_are_shown_only_when_there_are_some(client, fake_ask):
    assert "This answer assumes" not in post(client, question=QUESTION)
    fake_ask.result = answered(assumptions=["Hindi ka apprentice."])
    text = main_text(post(client, question=QUESTION))
    assert "This answer assumes Hindi ka apprentice." in text


def test_follow_up_carries_the_question_and_only_the_typed_date(client, fake_ask):
    fake_ask.result = Outcome(Kind.FOLLOW_UP, same("Kailan ka natanggal?"), event_date=DAY)
    page = html.unescape(post(client, question=QUESTION))
    assert re.search(r"<h1[^>]*>Kailan ka natanggal\?</h1>", page)
    assert QUESTION in main_text(page) and 'id="reply" name="reply"' in page
    assert f'<input type="hidden" name="original" value="{QUESTION}">' in page
    assert '<input type="hidden" name="event_date" value="">' in page
    page = post(client, question=QUESTION, event_date="2026-12-01")
    assert '<input type="hidden" name="event_date" value="2026-12-01">' in page


def test_reply_is_sent_with_the_original_question(client, fake_ask):
    text = main_text(
        post(client, original=QUESTION, event_date="2026-12-01", reply="Walang dahilan")
    )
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
    assert "Article 296, formerly 281" in text


def test_refusal_shows_the_reason_and_no_articles(client, fake_ask):
    fake_ask.result = Outcome(
        Kind.DECLINED, same("Not covered."), hits=hits("lc-296"), event_date=DAY
    )
    page = post(client, question=QUESTION)
    text = main_text(page)
    assert "Not covered." in text and "Article" not in text
    main = page.split("<main", 1)[1]
    assert 'href="/help"' in main and 'href="/law"' in main


def test_article_lookup_explains_the_renumbering(client, fake_ask):
    found = (real("lc-282"), real("lc-297"))
    fake_ask.result = Outcome(Kind.ARTICLE, same(""), articles=found)
    text = main_text(post(client, question="What does Article 282 say?"))
    assert "renumbered in 2015, so one number can mean two articles" in text
    assert "Article 282, formerly 267" in text and "Article 297, formerly 282" in text


def test_named_article_comes_before_the_reason_there_is_no_answer(client):
    text = main_text(post(client, question="What does Article 282 say?"))
    reason = text.index("We cannot write an answer right now.")
    assert text.index("Article 297, formerly 282") < reason < text.index("Try again")


def test_article_lookup_labels_law_that_has_ended(client, fake_ask):
    ended = (real("lc-old-130"), next(p for p in CORPUS if p.status == "superseded"))
    fake_ask.result = Outcome(Kind.ARTICLE, same("No article 999."), articles=ended)
    text = main_text(post(client, question="Article 130"))
    assert "Former Article 130" in text and "No article 999." in text
    assert "Repealed. This is no longer the law since June 21, 2011." in text
    assert f"Replaced by a newer version on {web.long_date(ended[1].effective_to)}." in text


def test_named_article_is_always_shown_whole(client, fake_ask):
    fake_ask.result = Outcome(Kind.ARTICLE, same(""), articles=(real("lc-292"),))
    page = post(client, question="Article 292")
    assert "Read the whole article" not in page
    assert " ".join(real("lc-292").text.split()) in main_text(page)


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


@pytest.mark.parametrize(
    "fields", [{}, {"question": " \r\n "}, {"original": QUESTION, "reply": " "}]
)
def test_blank_question_or_reply_is_refused(client, fake_ask, fields):
    page = post(client, status=400, **fields)
    assert "Please write" in page and fake_ask.calls == []
    assert ("original" in fields) == (QUESTION in page)


@pytest.mark.parametrize("value", ["2026-13-40", "yesterday", "20261201T00"])
def test_bad_date_is_refused(client, fake_ask, value):
    page = post(client, status=400, question=QUESTION, event_date=value)
    assert "That date does not look right" in page and QUESTION in page
    assert re.search(r'<p class="error" id="error" role="alert"[^>]*>That date', page)
    assert fake_ask.calls == []


def test_todays_date_in_manila_is_accepted(client, monkeypatch):
    monkeypatch.setattr(web, "today", lambda: date(2026, 12, 27))  # still the 26th in UTC
    text = main_text(post(client, question="dismissed on probation", event_date="2026-12-27"))
    assert "Artikulo covers dates" not in text and "Article" in text


def test_markup_in_a_question_is_shown_as_text(client, fake_ask):
    bad = '</textarea><script>x</script>" autofocus'
    follow_up = Outcome(Kind.FOLLOW_UP, same(bad))
    declined = Outcome(Kind.DECLINED, same(bad))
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


LIMIT = "You have asked 5 questions today. Please come back tomorrow."
WAIT = "Someone else's question is being checked. Please try again in a minute."


def test_sixth_question_of_the_day_is_refused(client, fake_ask):
    for _ in range(4):
        post(client, question=QUESTION)
    post(client, original=QUESTION, reply="Walang dahilan")  # a reply counts too
    page = html.unescape(post(client, status=429, question=QUESTION))
    assert LIMIT in page and f"{QUESTION}</textarea>" in page
    assert len(fake_ask.calls) == 5


def test_count_restarts_on_the_next_day(client, fake_ask, monkeypatch):
    monkeypatch.setattr(web, "today", lambda: date(2026, 12, 26))
    for _ in range(5):
        post(client, question=QUESTION)
    post(client, status=429, question=QUESTION)
    monkeypatch.setattr(web, "today", lambda: date(2026, 12, 27))
    post(client, question=QUESTION)


def test_refused_input_does_not_count(client, fake_ask):
    for _ in range(5):
        post(client, status=400)
    for _ in range(5):
        post(client, question=QUESTION)


def test_cookie_holds_only_the_date_and_the_count(client, fake_ask, monkeypatch):
    monkeypatch.setattr(web, "today", lambda: date(2026, 12, 26))
    cookie = client.post("/", data={"question": QUESTION}).headers["set-cookie"]
    assert re.match(r'asked="?2026-12-26:1"?;', cookie)
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower()


@pytest.mark.parametrize(
    "value", ["", "x", "{day}:x", "{day}:-5", "{day}:\u00b2", "{day}:" + "9" * 5000]
)
def test_damaged_cookie_is_ignored(client, fake_ask, value):
    cookie = f"asked={value.replace('{day}', web.today().isoformat())}".encode()
    page = client.post("/", data={"question": QUESTION}, headers={"cookie": cookie})
    assert page.status_code == 200 and len(fake_ask.calls) == 1


def test_second_visitor_is_asked_to_wait(client, fake_ask, monkeypatch):
    started, finish = threading.Event(), threading.Event()

    def slow_ask(*args, **kwargs):
        started.set()
        assert finish.wait(10)
        return answered()

    monkeypatch.setattr(web, "ask", slow_ask)
    with ThreadPoolExecutor() as pool:
        first = pool.submit(client.post, "/", data={"question": QUESTION})
        try:
            assert started.wait(10)
            second = client.post("/", data={"question": "Ako rin"})
        finally:
            finish.set()
        assert first.result().status_code == 200
    page = html.unescape(second.text)
    assert second.status_code == 503 and "set-cookie" not in second.headers
    assert WAIT in page and "Ako rin</textarea>" in page


def test_a_crash_does_not_block_the_next_visitor(client, fake_ask):
    fake_ask.result = RuntimeError()
    post(client, status=500, question=QUESTION)
    fake_ask.result = answered()
    post(client, question=QUESTION)


def test_oversized_request_is_refused(client, fake_ask):
    body = b"question=" + b"x" * 19_992
    headers = {"content-type": "application/x-www-form-urlencoded"}
    assert len(body) == 20_001
    page = client.post("/", content=body, headers=headers)
    assert page.status_code == 413 and "1,000 characters" in page.text and "Artikulo" in page.text
    assert client.post("/", content=body[:-1], headers=headers).status_code == 400  # read, too long
    assert fake_ask.calls == []


def test_request_without_a_length_is_refused(client, fake_ask):
    headers = {"content-type": "application/x-www-form-urlencoded"}
    page = client.post("/", content=iter([b"question=x"]), headers=headers)
    assert page.status_code == 411 and fake_ask.calls == []


def test_longest_reply_fits_the_size_limit(client, fake_ask):
    post(client, original="₱" * 1000, reply="₱" * 1000, event_date="2026-12-01")
    assert len(fake_ask.calls) == 1


def test_quoted_law_that_has_ended_says_so_before_the_quote(client, fake_ask):
    claim = Claim(text="x", provision_id="lc-61", quote="including wage rates of apprentices")
    draft = Draft(can_answer=True, answer="x", assumptions=[], claims=[claim])
    fake_ask.result = answered(draft=draft, hits=hits("lc-61"), event_date=date(2023, 6, 1))
    text = main_text(post(client, question=QUESTION))
    assert "Based on the law on June 1, 2023." in text
    ended = text.index("Repealed. This is no longer the law since")
    assert ended < text.index("including wage rates of apprentices")


def test_source_opens_beside_the_answer(client, fake_ask):
    page = post(client, question=QUESTION)
    assert re.search(r'<a href="https://[^"]+" target="_blank" rel="noopener">', page)
    assert "(opens in a new tab)" in main_text(page)


def test_only_the_five_best_matches_are_shown(client, fake_ask):
    found = hits("lc-292", "lc-294", "lc-296", "lc-297", "lc-298", "lc-299")
    fake_ask.result = Outcome(Kind.PROVISIONS, same("x"), hits=found)
    text = main_text(post(client, question=QUESTION))
    assert "Article 298" in text and "Article 299" not in text


def test_reply_to_the_fifth_question_is_accepted(client, fake_ask):
    for _ in range(4):
        post(client, question=QUESTION)
    fake_ask.result = Outcome(Kind.FOLLOW_UP, same("Kailan?"))
    post(client, question=QUESTION)
    post(client, status=429, question=QUESTION)
    fake_ask.result = answered()
    post(client, original=QUESTION, reply="Kahapon")
    post(client, status=429, original=QUESTION, reply="Kahapon")


@pytest.mark.parametrize(
    "fields",
    [
        {"question": QUESTION, "event_date": "2026-12-01"},
        {"original": QUESTION, "reply": "Kahapon", "event_date": ""},
    ],
)
def test_question_without_an_answer_can_be_sent_again_and_is_not_counted(client, fake_ask, fields):
    fake_ask.result = Outcome(Kind.PROVISIONS, same("x"), hits=hits("lc-296"), retry=True)
    for _ in range(6):
        page = html.unescape(post(client, **fields))
    sent = dict(
        re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', page.split("<main")[1])
    )
    assert sent == fields and ">Try again</button>" in page
    fake_ask.result = answered()
    assert "Try again" not in post(client, **sent)
