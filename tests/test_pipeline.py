import logging
from datetime import date, timedelta
from pathlib import Path

import pytest

from laborlaw import settings
from laborlaw.answer import Claim, Draft
from laborlaw.corpus import load_corpus
from laborlaw.llm import LimitReached, ModelError, Reply
from laborlaw.pipeline import Kind, ask
from laborlaw.search import Searcher, build_index
from laborlaw.understand import Understanding

TODAY = date(2026, 12, 25)
QUESTION = "I was dismissed during probationary employment after eight months"
QUOTE = "shall not exceed six (6) months from the date the employee started working"
MATCHING = "These articles may be related. Not all of them apply to you."
NONE_FOUND = "We did not find a matching article. Asking in English may help."
PAUSED = "We have reached the limit for written answers for now. Please try again later."
UNAVAILABLE = "We cannot write an answer right now. Please try again later."


class SpySearcher(Searcher):
    """The real keyword search, which also records what it was asked."""

    def search(self, queries, day, options, token_budget):
        self.asked = (queries, day, options, token_budget)
        return super().search(queries, day, options, token_budget)


@pytest.fixture(scope="module")
def index_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("index") / "index"
    build_index(load_corpus(Path("data/provisions.json")), None, out)
    return out


@pytest.fixture
def searcher(index_dir):
    return SpySearcher(index_dir, None)


class FakeLLM:
    """Gives out its replies in order, and raises those that are exceptions."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = 0
        self.prompts = []

    def complete(self, *, prompt, **_):
        self.prompts.append(prompt)
        value = self.replies[self.calls]
        self.calls += 1
        if isinstance(value, Exception):
            raise value
        return Reply(value, 0, 0, cached=False)


def facts(**changes):
    fields = {
        "topic": "dismissal",
        "language": "english",
        "event_date": None,
        "months_of_service": 8,
        "english_query": "probationary employment shall not exceed six months",
        "missing_facts": [],
        "follow_up_question": None,
    }
    return Understanding(**fields | changes)


def missing(**changes):
    return facts(
        missing_facts=["reason the employer gave"],
        follow_up_question="What reason did the employer give?",
        **changes,
    )


def draft(can_answer=True, quote=QUOTE, answer="Probation has a limit.", assumptions=()):
    claim = Claim(text="Six months.", provision_id="lc-296", quote=quote)
    return Draft(
        can_answer=can_answer,
        answer=answer if can_answer else "",
        assumptions=list(assumptions),
        claims=[claim] if can_answer else [],
    )


def run(searcher, llm, question=QUESTION, **kwargs):
    return ask(searcher, llm, question, today=TODAY, **kwargs)


def ids(provisions):
    return [p.provision_id for p in provisions]


def found(outcome):
    return ids(hit.provision for hit in outcome.hits)


def test_clear_question_is_answered(searcher):
    llm = FakeLLM(facts(), draft())
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.ANSWER, 2)
    assert (outcome.message.en, outcome.event_date) == ("", TODAY)
    assert outcome.draft == draft()
    assert "lc-296" in found(outcome)


def test_missing_fact_gets_one_follow_up(searcher):
    llm = FakeLLM(missing())
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.FOLLOW_UP, 1)
    assert outcome.message.en == "What reason did the employer give?"


@pytest.mark.parametrize("reply", ["I don't know", ""])
def test_any_reply_ends_the_follow_ups(searcher, reply):
    llm = FakeLLM(missing(), draft(assumptions=["No reason was given."]))
    outcome = run(searcher, llm, reply=reply)
    assert (outcome.kind, llm.calls) == (Kind.ANSWER, 2)
    assert outcome.draft.assumptions == ["No reason was given."]
    assert all(f"<reply>\n{reply}\n</reply>" in prompt for prompt in llm.prompts)


def test_law_and_citations_are_of_the_event_date_not_of_today(searcher):
    # Article 75 ended on 2024-11-07, so this quote passes on the event date and fails today.
    quote = "The duration of the learnership period, which shall not exceed three (3) months"
    claim = Claim(text="Three months.", provision_id="lc-75", quote=quote)
    answer = Draft(can_answer=True, answer="Three months.", assumptions=[], claims=[claim])
    llm = FakeLLM(facts(english_query="learnership agreement duration"), answer)
    outcome = run(searcher, llm, "learnership agreement", event_date=date(2024, 1, 15))
    assert outcome.kind == Kind.ANSWER
    assert "The event date is 2024-01-15" in llm.prompts[1]


@pytest.mark.parametrize("question", [None, " "])
def test_missing_fact_without_a_question_is_answered(searcher, question):
    llm = FakeLLM(facts(missing_facts=["reason"], follow_up_question=question), draft())
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.ANSWER, 2)


OUTSIDE = [
    (TODAY + timedelta(days=1), "December 26, 2026"),
    (date(2021, 12, 31), "December 31, 2021"),
]


@pytest.mark.parametrize(("day", "spoken"), OUTSIDE)
def test_extracted_date_outside_the_coverage_is_declined(searcher, day, spoken):
    llm = FakeLLM(facts(event_date=day))
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.DECLINED, 1)
    assert outcome.message.en.startswith(
        f"The date in your question is {spoken}. "
        "Artikulo covers dates from January 1, 2022 to December 25, 2026."
    )
    assert outcome.message.fil.startswith(f"{spoken} ang petsa sa tanong mo.")
    assert ("today's date" in outcome.message.en) == (day > TODAY)


@pytest.mark.parametrize(("day", "spoken"), OUTSIDE)
def test_typed_date_outside_the_coverage_costs_no_call(searcher, day, spoken):
    llm = FakeLLM()
    outcome = run(searcher, llm, event_date=day)
    assert (outcome.kind, llm.calls) == (Kind.DECLINED, 0)
    assert outcome.message.en.startswith(
        f"The date in your question is {spoken}. "
        "Artikulo covers dates from January 1, 2022 to December 25, 2026."
    )
    assert outcome.message.fil.startswith(f"{spoken} ang petsa sa tanong mo.")
    assert ("today's date" in outcome.message.en) == (day > TODAY)


@pytest.mark.parametrize("day", [settings.COVERAGE_START, TODAY])
def test_both_ends_of_the_coverage_are_in_it(searcher, day):
    llm = FakeLLM(facts(), draft())
    assert run(searcher, llm, event_date=day).kind == Kind.ANSWER


@pytest.mark.parametrize("extracted", [date(2024, 5, 1), date(2019, 5, 1)])
def test_typed_date_wins_over_the_extracted_one(searcher, extracted):
    llm = FakeLLM(facts(event_date=extracted), draft())
    outcome = run(searcher, llm, event_date=date(2023, 2, 1))
    assert (outcome.kind, outcome.event_date) == (Kind.ANSWER, date(2023, 2, 1))
    assert searcher.asked[1] == date(2023, 2, 1)


def test_search_gets_both_queries_and_only_law_in_force(searcher):
    llm = FakeLLM(facts(event_date=date(2024, 5, 1)), draft())
    outcome = run(searcher, llm)
    queries, day, options, budget = searcher.asked
    assert queries == [QUESTION, "probationary employment shall not exceed six months"]
    assert day == outcome.event_date == date(2024, 5, 1)
    assert options.vectors == settings.USE_VECTORS
    assert budget == settings.MAX_LEGAL_TEXT_TOKENS
    assert all(hit.provision.in_force_on(day) for hit in outcome.hits)


@pytest.mark.parametrize("topic", ["wages", "leave"])
def test_wages_and_leave_are_declined(searcher, topic):
    llm = FakeLLM(facts(topic=topic))
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.DECLINED, 1)
    assert outcome.message.en == (
        "Artikulo only covers losing your job. It cannot answer questions about pay or leave yet."
    )
    assert outcome.message.fil.startswith("Pagkawala ng trabaho lang ang sakop ng Artikulo.")
    assert outcome.event_date is None


def test_out_of_scope_is_declined(searcher):
    llm = FakeLLM(facts(topic="out_of_scope"))
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.DECLINED, 1)
    assert "court ruling may apply" in outcome.message.en
    assert outcome.event_date is None


@pytest.mark.parametrize(
    "question",
    ["What does Article 282 say?", "art. 282", "ARTIKULO 282", "Art 282 please"],
)
def test_article_lookup(searcher, question):
    llm = FakeLLM(facts(topic="article_lookup"))
    outcome = run(searcher, llm, question)
    assert (outcome.kind, llm.calls) == (Kind.ARTICLE, 1)
    assert ids(outcome.articles) == ["lc-282", "lc-297"]
    assert (outcome.message.en, outcome.event_date) == ("", None)


BOTH = ["lc-282", "lc-297"]  # 282 now, and the article that was 282 before


@pytest.mark.parametrize(
    ("question", "numbers"),
    [
        ("article 245-a", ["245-A"]),
        ("Article No. 282", ["282"]),
        ("Article number 282", ["282"]),
        ("Artikulo bilang 282", ["282"]),
        ("Art. #282", ["282"]),
        ("Article 297 and Article 282", ["297", "282"]),
        ("Article No. 282, and no. 297", ["282", "297"]),
        ("Articles #282 to #284", ["282", "283", "284"]),
        ("Articles 282 and 245-A", ["282", "245-A"]),
        ("Article 282 and 297", ["282", "297"]),
        ("art 282, 297", ["282", "297"]),
        ("art. 282 & 297", ["282", "297"]),
        ("arts. 282 or 297", ["282", "297"]),
        ("artikulo 282 at 297", ["282", "297"]),
        ("mga artikulo 282 o 297", ["282", "297"]),
        ("Articles 282, 297, and 298", ["282", "297", "298"]),
        ("Articles 282-284", ["282", "283", "284"]),
        ("Articles 282 \u2013 284", ["282", "283", "284"]),
        ("Articles 282 to 284", ["282", "283", "284"]),
        ("Article 282 hanggang 284", ["282", "283", "284"]),
        ("Articles 282, 282 and 282", ["282"]),
        ("Articles 297 and 5 months", ["297"]),
        ("Article 297, 30 days notice", ["297"]),
        ("Article 297 and 30-day notice", ["297"]),
        ("Article 297 at 5 na buwan", ["297"]),
        ("Article 297 and 2 years", ["297"]),
        ("Article 297 o 1 taon", ["297"]),
        ("Article 297 and 30 araw", ["297"]),
        ("Article 297 and 500 pesos", ["297"]),
        ("Article 297 and 1,000 pesos", ["297"]),
        ("Article 297, 50%", ["297"]),
        ("Article 297, 50 percent", ["297"]),
        ("Article 297 and 1.5 times", ["297"]),
        ("Article 297 at 5 taong serbisyo", ["297"]),
        ("Article 297 at 3 buwang sahod", ["297"]),
        ("Article 297 at 2 linggo", ["297"]),
        ("Article 297 at 2 linggong sahod", ["297"]),
        ("Article 297 and 1 week", ["297"]),
        ("Article 297 and 2 weeks", ["297"]),
        ("Article 297 and 1 hour", ["297"]),
        ("Article 297 and 8 hours", ["297"]),
        ("Article 297 and 1 mo", ["297"]),
        ("Article 297 and 6 mos", ["297"]),
        ("Article 297 and 1 yr", ["297"]),
        ("Article 297 and 5 yrs", ["297"]),
        ("Article 297 and 500 php", ["297"]),
        ("Article 297 at 3 beses", ["297"]),
        ("Article 297 and 3 times", ["297"]),
        ("Article 297 at 8 oras", ["297"]),
        ("Article 297 and P500", ["297"]),
        ("Article 297 and PHP 500", ["297"]),
        ("Article 297 and \u20b1500", ["297"]),
        ("Article 297 PHP 500", ["297"]),
        ("Article 297 and 10,000 pesos", ["297"]),
        ("Article 297 and 12,000 pesos", ["297"]),
        ("Article 297 and 100,000 pesos", ["297"]),
        ("Article 297 and 1,250,000 pesos", ["297"]),
        ("Article 297, 10,000 pesos separation pay", ["297"]),
        ("Articles 282,297", ["282", "297"]),
    ],
)
def test_article_numbers_in_one_question(searcher, question, numbers):
    llm = FakeLLM(facts(topic="article_lookup"))
    outcome = run(searcher, llm, question)
    expected = dict.fromkeys(p for n in numbers for p in ids(searcher.lookup_article(n)))
    assert ids(outcome.articles) == list(expected)
    assert (outcome.kind, outcome.message.en) == (Kind.ARTICLE, "")


@pytest.mark.parametrize(
    "question",
    [
        "My heart 5",
        "part 282",
        "Article 30 days",
        "article 282nd",
        "Article " + "9" * 5000,
        "Which article applies after 6 months?",
    ],
)
def test_text_that_names_no_article(searcher, question):
    llm = FakeLLM(facts(topic="article_lookup"), draft())
    outcome = run(searcher, llm, f"{question} {QUESTION}")
    assert outcome.kind == Kind.ANSWER


def test_missing_articles_are_named(searcher):
    llm = FakeLLM(facts(topic="article_lookup"))
    outcome = run(searcher, llm, "Articles 282, 999 and 1,000")
    assert ids(outcome.articles) == BOTH
    assert outcome.message.en == "Artikulo has no Labor Code article numbered 999 or 1000."
    assert outcome.message.fil == "Walang Labor Code article na may numerong 999 o 1000 dito."


@pytest.mark.parametrize("question", ["Articles 1-11", "Articles 1 to 99999 and 100001-999999"])
def test_only_the_first_ten_numbers_are_shown(searcher, question):
    llm = FakeLLM(facts(topic="article_lookup"))
    outcome = run(searcher, llm, question)
    expected = dict.fromkeys(p for n in range(1, 11) for p in ids(searcher.lookup_article(str(n))))
    assert ids(outcome.articles) == list(expected)
    assert outcome.message.en == "Only the first 10 article numbers are shown."


def test_unknown_article_number_is_declined(searcher):
    llm = FakeLLM(facts(topic="article_lookup"))
    outcome = run(searcher, llm, "What does Article 999 say?")
    assert (outcome.kind, llm.calls) == (Kind.DECLINED, 1)
    assert outcome.message.en == "Artikulo has no Labor Code article numbered 999."


@pytest.mark.parametrize("amount", ["10,000", "12,000", "100,000", "1,250,000"])
def test_a_large_amount_is_one_number(searcher, amount):
    number = amount.replace(",", "")
    missing = f"Artikulo has no Labor Code article numbered {number}."
    llm = FakeLLM(facts(topic="article_lookup"))
    assert run(searcher, llm, f"Article {amount}").message.en == missing
    llm = FakeLLM(facts(topic="article_lookup"))
    outcome = run(searcher, llm, f"Article 297 and {amount} salary")
    assert ids(outcome.articles) == ids(searcher.lookup_article("297"))
    assert outcome.message.en == missing


def test_article_1000_is_not_article_1(searcher):
    llm = FakeLLM(facts(topic="article_lookup"))
    outcome = run(searcher, llm, "article 1,000")
    assert (outcome.kind, outcome.articles) == (Kind.DECLINED, ())
    assert outcome.message.en == "Artikulo has no Labor Code article numbered 1000."


def test_article_question_without_a_number_is_answered_from_search(searcher):
    llm = FakeLLM(facts(topic="article_lookup"), draft())
    outcome = run(searcher, llm, "Which article is about probation after 6 months?")
    assert (outcome.kind, llm.calls) == (Kind.ANSWER, 2)


def test_no_hits_is_declined_without_a_second_call(searcher):
    llm = FakeLLM(facts(english_query="qqqq"))
    outcome = run(searcher, llm, "zzzz")
    assert (outcome.kind, llm.calls, outcome.hits) == (Kind.DECLINED, 1, ())
    assert "court ruling may apply" in outcome.message.en
    assert outcome.event_date == TODAY


def test_question_the_law_does_not_settle_is_declined_with_the_law(searcher):
    # A declining draft has no claims, so it would fail the citation check if that came first.
    llm = FakeLLM(facts(), draft(can_answer=False))
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.DECLINED, 2)
    assert "court ruling may apply" in outcome.message.en
    assert outcome.hits and outcome.draft is None


def test_failed_citation_check_shows_the_law_and_logs_no_visitor_text(searcher, caplog):
    llm = FakeLLM(
        missing(english_query="SECRET-QUERY probationary"),
        draft(quote="SECRET-QUOTE that is not in the law", answer="SECRET-ANSWER"),
    )
    with caplog.at_level(logging.DEBUG):
        outcome = run(searcher, llm, f"{QUESTION} SECRET-QUESTION", reply="SECRET-REPLY")
    assert (outcome.kind, llm.calls) == (Kind.PROVISIONS, 2)
    assert outcome.message.en == (
        "We wrote an answer but could not match it to the exact words of the law, "
        "so we are not showing it. " + MATCHING
    )
    assert len(warnings(caplog)) == 1
    assert outcome.hits and outcome.draft is None
    assert "claim 1 (lc-296): quote is not in the provision" in caplog.text
    assert "SECRET" not in caplog.text


UNAVAILABLE_REASONS = [
    (LimitReached(0), "Too many people are asking right now. Please try again in 1 second."),
    (LimitReached(0.4), "Too many people are asking right now. Please try again in 1 second."),
    (LimitReached(12.2), "Too many people are asking right now. Please try again in 13 seconds."),
    (LimitReached(60), "Too many people are asking right now. Please try again in 60 seconds."),
    (LimitReached(3600), PAUSED),
    (ModelError("boom"), UNAVAILABLE),
]


def warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


@pytest.mark.parametrize(("error", "reason"), UNAVAILABLE_REASONS)
@pytest.mark.parametrize("first_call", [True, False])
def test_unavailable_model_still_shows_the_law(searcher, caplog, error, reason, first_call):
    llm = FakeLLM(error) if first_call else FakeLLM(facts(), error)
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.PROVISIONS, 1 if first_call else 2)
    assert outcome.message.en == f"{reason} {MATCHING}"
    assert outcome.message.fil.endswith("Hindi lahat ay para sa iyo.")
    assert "lc-296" in found(outcome)
    assert outcome.event_date == TODAY
    assert warnings(caplog) == [f"no written answer: {error}"]


@pytest.mark.parametrize(("error", "reason"), UNAVAILABLE_REASONS)
def test_message_without_hits_promises_no_law(searcher, error, reason):
    outcome = run(searcher, FakeLLM(error), "zzzz")
    assert (outcome.kind, outcome.hits) == (Kind.PROVISIONS, ())
    assert outcome.message.en == f"{reason} {NONE_FOUND}"


@pytest.mark.parametrize(
    ("reply", "queries"), [(None, [QUESTION]), ("No reason", [QUESTION, "No reason"])]
)
def test_search_without_the_first_call_uses_the_raw_text(searcher, reply, queries):
    run(searcher, FakeLLM(ModelError("boom")), reply=reply, event_date=date(2023, 2, 1))
    assert searcher.asked[:2] == (queries, date(2023, 2, 1))


def test_a_bug_is_not_hidden(searcher):
    with pytest.raises(RuntimeError):
        run(searcher, FakeLLM(RuntimeError("bug")))


@pytest.mark.parametrize(
    ("question", "replies", "kind"),
    [
        (QUESTION, [facts(language="taglish"), draft()], Kind.ANSWER),
        (QUESTION, [missing(language="taglish")], Kind.FOLLOW_UP),
        (QUESTION, [facts(language="taglish", topic="wages")], Kind.DECLINED),
        (QUESTION, [facts(language="taglish", event_date=date(2020, 1, 1))], Kind.DECLINED),
        ("Ano ang Article 282?", [facts(language="taglish", topic="article_lookup")], Kind.ARTICLE),
        (QUESTION, [facts(language="taglish"), ModelError("boom")], Kind.PROVISIONS),
    ],
)
def test_outcome_carries_the_language_of_the_question(searcher, question, replies, kind):
    outcome = run(searcher, FakeLLM(*replies), question)
    assert (outcome.kind, outcome.language) == (kind, "taglish")


def test_outcome_has_no_language_when_the_model_was_not_reached(searcher):
    assert run(searcher, FakeLLM(ModelError("boom"))).language is None


@pytest.mark.parametrize(
    ("error", "reason"),
    [(ModelError("boom"), UNAVAILABLE), (LimitReached(3600), PAUSED)],
)
def test_named_article_is_shown_when_the_model_is_not_available(searcher, error, reason):
    outcome = run(searcher, FakeLLM(error), "What does Article 282 say?")
    assert (outcome.kind, outcome.message.en) == (Kind.ARTICLE, reason)
    assert [p.provision_id for p in outcome.articles] == ["lc-282", "lc-297"]


def test_unknown_article_number_falls_back_to_search_when_the_model_is_not_available(searcher):
    outcome = run(searcher, FakeLLM(ModelError("boom")), "Article 999 dismissed on probation")
    assert outcome.kind == Kind.PROVISIONS and outcome.hits
    assert outcome.message.en.startswith("Artikulo has no Labor Code article numbered 999.")


@pytest.mark.parametrize(
    ("question", "replies", "retry"),
    [
        (QUESTION, [ModelError("boom")], True),
        (QUESTION, [facts(), LimitReached(40)], True),
        ("What does Article 282 say?", [LimitReached(40)], True),
        (QUESTION, [facts(), draft()], False),
        (QUESTION, [facts(topic="wages")], False),
    ],
)
def test_outcome_says_when_asking_again_can_help(searcher, question, replies, retry):
    assert run(searcher, FakeLLM(*replies), question).retry is retry
