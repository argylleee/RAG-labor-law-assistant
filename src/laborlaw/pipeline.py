"""Joins the steps: `ask()` is what the web page and the evaluation call."""

import logging
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from typing import Literal

from laborlaw import settings
from laborlaw.answer import Draft, citation_problems, draft_answer
from laborlaw.corpus import Provision
from laborlaw.llm import LLM, LimitReached, ModelError
from laborlaw.search import Hit, Searcher, SearchOptions
from laborlaw.understand import Understanding, understand

log = logging.getLogger(__name__)

DISMISSAL_ONLY = (
    "This service only covers losing your job. It cannot answer questions about pay or leave yet."
)
OUT_OF_SCOPE = (
    "This service only covers losing your job under the Philippine Labor Code. Another law, a "
    "DOLE order or a court ruling may apply to your question."
)
NOT_SETTLED = (
    "The Labor Code articles in this service do not clearly answer your question. Another law, a "
    "DOLE order or a court ruling may apply."
)
PAUSED = "We have reached the limit for written answers for now. Please try again later."
UNAVAILABLE = "We cannot write an answer right now. Please try again later."
UNCITED = (
    "We wrote an answer but could not match it to the exact words of the law, so we are not "
    "showing it."
)
# How a message without a written answer ends, with and without law to show.
MATCHING = "These articles may be related. Not all of them apply to you."
NONE_FOUND = "We did not find a matching article. Asking in English may help."

MAX_ARTICLES = 10
# Atomic, so that "30 days" cannot be read as article 3 nor "1,000" as article 1.
NUMBER = (
    r"(?>(?:\d{1,2}(?:,\d{3})+|\d{3}(?:,000)+|\d{1,6})(?:-[a-z](?![a-z]))?)(?![a-z0-9]|\.\d)"
    r"(?![\s-]*(?:(?:calendar|working|na)\s+)?"
    r"(?:%|php(?![a-z])(?!\s*\d)|(?:days?|months?|mos?|years?|yrs?|weeks?|hours?|times|pesos?|percent"
    r"|araw|oras|linggo|linggong|buwan|buwang|taon|taong|beses)(?![a-z])))"
)
PREFIX = r"(?:(?:no\b\.?|number|bilang|#)\s*)?"
RANGE = rf"{PREFIX}({NUMBER})(?:\s*(?:-|\u2013|\u2014|to|hanggang)\s*{PREFIX}({NUMBER}))?"
SEPARATOR = r"\s*(?:,(?:\s*(?:and|or|at|o|&)(?![a-z]))?|&|(?:and|or|at|o)(?![a-z]))\s*"
# "Art. 282", "Article No. 282", "mga artikulo 282 hanggang 284 at 290"
ARTICLE_LIST = re.compile(
    rf"\b(?:articles?|arts?\.?|artikulo)\s*({RANGE}(?:{SEPARATOR}{RANGE})*)",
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
    # Of the question. None if the model did not read it.
    language: Literal["english", "taglish"] | None = None
    retry: bool = False  # the AI could not be reached, so asking again can help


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
        without = _without_answer(error, _search(searcher, queries, day), day)
        # A word search does not find an article by its number.
        named = _articles(searcher, _article_numbers(question))
        if not named.articles:
            return without
        message = f"{_reason(error)} {named.message}".strip()
        return replace(named, message=message, retry=True)

    outcome = _outcome(searcher, llm, question, reply, facts, event_date, today)
    return replace(outcome, language=facts.language)


def _outcome(
    searcher: Searcher,
    llm: LLM,
    question: str,
    reply: str | None,
    facts: Understanding,
    event_date: date | None,
    today: date,
) -> Outcome:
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
        return _without_answer(error, hits, day)

    # Checked first: a draft that declines has no claims, so it would fail the citation check.
    if not draft.can_answer:
        return Outcome(Kind.DECLINED, NOT_SETTLED, hits=hits, event_date=day)
    if problems := citation_problems(draft, list(hits), day):
        log.warning("citation check failed: %s", "; ".join(problems))
        return Outcome(Kind.PROVISIONS, f"{UNCITED} {MATCHING}", hits=hits, event_date=day)
    return Outcome(Kind.ANSWER, "", draft=draft, hits=hits, event_date=day)


def long_date(day: date) -> str:
    return f"{day:%B} {day.day}, {day.year}"


def _covered(day: date, today: date) -> bool:
    return settings.COVERAGE_START <= day <= today


def _outside_coverage(day: date, today: date) -> Outcome:
    message = (
        f"The date in your question is {long_date(day)}. This service covers dates from "
        f"{long_date(settings.COVERAGE_START)} to {long_date(today)}."
    )
    if day > today:
        message += " Enter today's date to see the law as it stands now."
    return Outcome(Kind.DECLINED, message, event_date=day)


def _search(searcher: Searcher, queries: list[str], day: date) -> tuple[Hit, ...]:
    # The searcher itself leaves out blank queries.
    options = SearchOptions(vectors=settings.USE_VECTORS)
    return tuple(
        searcher.search(queries, day, options, token_budget=settings.MAX_LEGAL_TEXT_TOKENS)
    )


def _without_answer(error: LimitReached | ModelError, hits: tuple[Hit, ...], day: date) -> Outcome:
    log.warning("no written answer: %s", error)  # these messages hold no visitor text
    message = f"{_reason(error)} {MATCHING if hits else NONE_FOUND}"
    return Outcome(Kind.PROVISIONS, message, hits=hits, event_date=day, retry=True)


def _reason(error: LimitReached | ModelError) -> str:
    if isinstance(error, ModelError):
        return UNAVAILABLE
    if error.daily:
        return PAUSED
    seconds = max(1, math.ceil(error.retry_after))
    wait = f"{seconds} second{'' if seconds == 1 else 's'}"
    return f"Too many people are asking right now. Please try again in {wait}."


def _article_numbers(question: str) -> list[str]:
    """The numbers named, without repeats. One more than the limit shows that it was passed."""
    numbers: dict[str, None] = {}
    for listed in ARTICLE_LIST.finditer(question):
        for first, last in re.findall(RANGE, listed[1], re.IGNORECASE):
            for number in _expand(first, last):
                numbers[number] = None
                if len(numbers) > MAX_ARTICLES:
                    return list(numbers)
    return list(numbers)


def _expand(first: str, last: str) -> Iterable[str]:
    """Every number of a range. "245-A" and a range that runs backwards are not expanded."""
    ends = [end.replace(",", "").upper() for end in (first, last) if end]
    if len(ends) == 2 and all(end.isdecimal() for end in ends):
        low, high = map(int, ends)
        if low <= high:
            return map(str, range(low, high + 1))
    return ends


def _articles(searcher: Searcher, numbers: list[str]) -> Outcome:
    found = {number: searcher.lookup_article(number) for number in numbers[:MAX_ARTICLES]}
    notes = []
    if missing := [number for number, articles in found.items() if not articles]:
        notes.append(f"This app has no Labor Code article numbered {' or '.join(missing)}.")
    if len(numbers) > MAX_ARTICLES:
        notes.append(f"Only the first {MAX_ARTICLES} article numbers in your question are shown.")
    articles = tuple(dict.fromkeys(p for group in found.values() for p in group))
    kind = Kind.ARTICLE if articles else Kind.DECLINED
    return Outcome(kind, " ".join(notes), articles=articles)
