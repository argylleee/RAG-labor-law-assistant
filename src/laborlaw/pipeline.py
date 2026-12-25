"""Joins the steps: `ask()` is what the web page and the evaluation call."""

import logging
import math
import re
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from laborlaw import settings
from laborlaw.answer import Draft, citation_problems, draft_answer
from laborlaw.corpus import Provision
from laborlaw.llm import LLM, LimitReached, ModelError
from laborlaw.search import Hit, Searcher, SearchOptions
from laborlaw.understand import understand

log = logging.getLogger(__name__)

DISMISSAL_ONLY = "This version covers dismissal only."
OUT_OF_SCOPE = (
    "This app covers dismissal under the Philippine Labor Code only. Another law, a DOLE order "
    "or a court ruling may apply to your question."
)
NOT_SETTLED = (
    "The Labor Code articles in this app do not settle this question. Another law, a DOLE order "
    "or a court ruling may apply."
)
PAUSED = (
    "Written answers are paused until the free daily limit resets. "
    "Here is the law that matches your question."
)
UNAVAILABLE = (
    "No written answer is shown because the answer service is not available. "
    "Here is the law that matches your question."
)
UNCITED = (
    "No written answer is shown because it did not pass the citation check. "
    "Here is the law that matches your question."
)

NUMBER = r"\d+(?:-[a-z])?\b"
# "Article 282", "Art. 282", "artikulo 282", and lists after the plural: "Articles 282 and 297".
ARTICLE_REFERENCE = re.compile(
    rf"\b(?:articles\s*({NUMBER}(?:\s*(?:,|&|and|at)\s*{NUMBER})*)"
    rf"|(?:article|art\.?|artikulo)\s*({NUMBER}))",
    re.IGNORECASE,
)


class Kind(StrEnum):
    ANSWER = "answer"
    FOLLOW_UP = "follow_up"
    DECLINED = "declined"
    ARTICLE = "article"
    PROVISIONS = "provisions"


@dataclass(frozen=True)
class Outcome:
    kind: Kind
    message: str  # follow-up question, or why there is no written answer
    draft: Draft | None = None
    hits: tuple[Hit, ...] = ()
    articles: tuple[Provision, ...] = ()
    event_date: date | None = None


def ask(
    searcher: Searcher,
    llm: LLM,
    question: str,
    *,
    today: date,
    reply: str | None = None,
    event_date: date | None = None,
) -> Outcome:
    """Always returns an outcome. Without a usable written answer it shows the law itself."""
    if event_date and not _covered(event_date, today):
        return _outside_coverage(event_date, today)

    try:
        facts = understand(llm, question, reply, today)
    except (LimitReached, ModelError) as error:
        day = event_date or today
        queries = [question] if reply is None else [question, reply]
        hits = _search(searcher, queries, day)
        return Outcome(Kind.PROVISIONS, _no_answer_message(error), hits=hits, event_date=day)

    if facts.topic == "out_of_scope":
        return Outcome(Kind.DECLINED, OUT_OF_SCOPE)
    if facts.topic in ("wages", "leave"):
        return Outcome(Kind.DECLINED, DISMISSAL_ONLY)
    # Without a number in it, an article question is answered like any other.
    if facts.topic == "article_lookup" and (numbers := _article_numbers(question)):
        return _articles(searcher, numbers)

    day = event_date or facts.event_date or today
    if not _covered(day, today):
        return _outside_coverage(day, today)
    follow_up = (facts.follow_up_question or "").strip()
    if facts.missing_facts and follow_up and reply is None:
        return Outcome(Kind.FOLLOW_UP, follow_up, event_date=day)

    hits = _search(searcher, [question, facts.english_query], day)
    if not hits:
        return Outcome(Kind.DECLINED, NOT_SETTLED, event_date=day)

    try:
        draft = draft_answer(llm, question, reply, facts, list(hits), day, today=today).value
    except (LimitReached, ModelError) as error:
        return Outcome(Kind.PROVISIONS, _no_answer_message(error), hits=hits, event_date=day)

    # Checked first: a draft that declines has no claims, so it would fail the citation check.
    if not draft.can_answer:
        return Outcome(Kind.DECLINED, NOT_SETTLED, hits=hits, event_date=day)
    if problems := citation_problems(draft, list(hits), day):
        log.warning("citation check failed: %s", "; ".join(problems))
        return Outcome(Kind.PROVISIONS, UNCITED, hits=hits, event_date=day)
    return Outcome(Kind.ANSWER, "", draft=draft, hits=hits, event_date=day)


def _covered(day: date, today: date) -> bool:
    return settings.COVERAGE_START <= day <= today


def _outside_coverage(day: date, today: date) -> Outcome:
    message = f"This app covers event dates from {settings.COVERAGE_START} to {today}."
    if day > today:
        message += " Enter today's date to see the law as it stands now."
    return Outcome(Kind.DECLINED, message, event_date=day)


def _search(searcher: Searcher, queries: list[str], day: date) -> tuple[Hit, ...]:
    # The searcher itself leaves out blank queries.
    options = SearchOptions(vectors=settings.USE_VECTORS)
    return tuple(
        searcher.search(queries, day, options, token_budget=settings.MAX_LEGAL_TEXT_TOKENS)
    )


def _no_answer_message(error: LimitReached | ModelError) -> str:
    if isinstance(error, ModelError):
        return UNAVAILABLE
    if error.daily:
        return PAUSED
    return f"Please try again in {math.ceil(error.retry_after)} seconds."


def _article_numbers(question: str) -> list[str]:
    return [
        number.upper()
        for groups in ARTICLE_REFERENCE.findall(question)
        for number in re.findall(NUMBER, "".join(groups), re.IGNORECASE)
    ]


def _articles(searcher: Searcher, numbers: list[str]) -> Outcome:
    found = (p for number in numbers for p in searcher.lookup_article(number))
    if articles := tuple(dict.fromkeys(found)):
        return Outcome(Kind.ARTICLE, "", articles=articles)
    named = " or ".join(dict.fromkeys(numbers))
    return Outcome(Kind.DECLINED, f"This app has no Labor Code article numbered {named}.")
