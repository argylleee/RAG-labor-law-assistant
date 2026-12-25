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
PAUSED = (
    "Written answers are paused until the free daily limit resets. "
    "Here is the law that matches your question."
)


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

    def complete(self, **_):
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
    assert (outcome.message, outcome.event_date) == ("", TODAY)
    assert outcome.draft == draft()
    assert "lc-296" in found(outcome)


def test_missing_fact_gets_one_follow_up(searcher):
    llm = FakeLLM(missing())
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.FOLLOW_UP, 1)
    assert outcome.message == "What reason did the employer give?"


@pytest.mark.parametrize("reply", ["I don't know", ""])
def test_any_reply_ends_the_follow_ups(searcher, reply):
    llm = FakeLLM(missing(), draft(assumptions=["No reason was given."]))
    outcome = run(searcher, llm, reply=reply)
    assert (outcome.kind, llm.calls) == (Kind.ANSWER, 2)
    assert outcome.draft.assumptions == ["No reason was given."]


@pytest.mark.parametrize("question", [None, " "])
def test_missing_fact_without_a_question_is_answered(searcher, question):
    llm = FakeLLM(facts(missing_facts=["reason"], follow_up_question=question), draft())
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.ANSWER, 2)


@pytest.mark.parametrize("day", [TODAY + timedelta(days=1), date(2021, 12, 31)])
def test_extracted_date_outside_the_coverage_is_declined(searcher, day):
    llm = FakeLLM(facts(event_date=day))
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.DECLINED, 1)
    assert "2022-01-01" in outcome.message and "2026-12-25" in outcome.message
    assert ("today's date" in outcome.message) == (day > TODAY)


@pytest.mark.parametrize("day", [TODAY + timedelta(days=1), date(2021, 12, 31)])
def test_typed_date_outside_the_coverage_costs_no_call(searcher, day):
    llm = FakeLLM()
    outcome = run(searcher, llm, event_date=day)
    assert (outcome.kind, llm.calls) == (Kind.DECLINED, 0)
    assert "2022-01-01" in outcome.message and "2026-12-25" in outcome.message
    assert ("today's date" in outcome.message) == (day > TODAY)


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
    assert outcome.message == "This version covers dismissal only."
    assert outcome.event_date is None


def test_out_of_scope_is_declined(searcher):
    llm = FakeLLM(facts(topic="out_of_scope"))
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.DECLINED, 1)
    assert "court ruling may apply" in outcome.message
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
    assert (outcome.message, outcome.event_date) == ("", None)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("article 245-a", ["lc-256"]),
        # 297 is also the former number of lc-312, and 282 that of lc-297: listed once.
        ("Article 297 and Article 282", ["lc-297", "lc-312", "lc-282"]),
        ("Articles 282 and 245-A", ["lc-282", "lc-297", "lc-256"]),
        ("Article 282 or article 999", ["lc-282", "lc-297"]),
    ],
)
def test_article_numbers_in_one_question(searcher, question, expected):
    llm = FakeLLM(facts(topic="article_lookup"))
    assert ids(run(searcher, llm, question).articles) == expected


def test_unknown_article_number_is_declined(searcher):
    llm = FakeLLM(facts(topic="article_lookup"))
    outcome = run(searcher, llm, "What does Article 999 say?")
    assert (outcome.kind, llm.calls) == (Kind.DECLINED, 1)
    assert outcome.message == "This app has no Labor Code article numbered 999."


def test_article_question_without_a_number_is_answered_from_search(searcher):
    llm = FakeLLM(facts(topic="article_lookup"), draft())
    outcome = run(searcher, llm, "Which article is about probation after 6 months?")
    assert (outcome.kind, llm.calls) == (Kind.ANSWER, 2)


def test_no_hits_is_declined_without_a_second_call(searcher):
    llm = FakeLLM(facts(english_query="qqqq"))
    outcome = run(searcher, llm, "zzzz")
    assert (outcome.kind, llm.calls, outcome.hits) == (Kind.DECLINED, 1, ())
    assert "court ruling may apply" in outcome.message
    assert outcome.event_date == TODAY


def test_question_the_law_does_not_settle_is_declined_with_the_law(searcher):
    # A declining draft has no claims, so it would fail the citation check if that came first.
    llm = FakeLLM(facts(), draft(can_answer=False))
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.DECLINED, 2)
    assert "court ruling may apply" in outcome.message
    assert outcome.hits and outcome.draft is None


def test_failed_citation_check_shows_the_law_and_logs_no_visitor_text(searcher, caplog):
    llm = FakeLLM(
        missing(english_query="SECRET-QUERY probationary"),
        draft(quote="SECRET-QUOTE that is not in the law", answer="SECRET-ANSWER"),
    )
    with caplog.at_level(logging.DEBUG):
        outcome = run(searcher, llm, f"{QUESTION} SECRET-QUESTION", reply="SECRET-REPLY")
    assert (outcome.kind, llm.calls) == (Kind.PROVISIONS, 2)
    assert "citation check" in outcome.message
    assert outcome.hits and outcome.draft is None
    assert "claim 1 (lc-296): quote is not in the provision" in caplog.text
    assert "SECRET" not in caplog.text


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (LimitReached(12.2), "Please try again in 13 seconds."),
        (LimitReached(60), "Please try again in 60 seconds."),
        (LimitReached(3600), PAUSED),
        (
            ModelError("boom"),
            (
                "No written answer is shown because the answer service is not available. "
                "Here is the law that matches your question."
            ),
        ),
    ],
)
@pytest.mark.parametrize("first_call", [True, False])
def test_unavailable_model_still_shows_the_law(searcher, error, message, first_call):
    llm = FakeLLM(error) if first_call else FakeLLM(facts(), error)
    outcome = run(searcher, llm)
    assert (outcome.kind, llm.calls) == (Kind.PROVISIONS, 1 if first_call else 2)
    assert outcome.message == message
    assert "lc-296" in found(outcome)
    assert outcome.event_date == TODAY


@pytest.mark.parametrize(
    ("reply", "queries"), [(None, [QUESTION]), ("No reason", [QUESTION, "No reason"])]
)
def test_search_without_the_first_call_uses_the_raw_text(searcher, reply, queries):
    run(searcher, FakeLLM(ModelError("boom")), reply=reply, event_date=date(2023, 2, 1))
    assert searcher.asked[:2] == (queries, date(2023, 2, 1))


def test_a_bug_is_not_hidden(searcher):
    with pytest.raises(RuntimeError):
        run(searcher, FakeLLM(RuntimeError("bug")))
