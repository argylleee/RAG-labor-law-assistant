"""Web app."""

import logging
import re
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Form, Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from laborlaw import settings
from laborlaw.answer import law_quote
from laborlaw.corpus import Provision, Status
from laborlaw.embed import Embedder
from laborlaw.llm import LLM
from laborlaw.pipeline import MATCHING, UNCITED, Kind, Outcome, ask, long_date
from laborlaw.search import Searcher

log = logging.getLogger(__name__)

HERE = Path(__file__).parent
PHILIPPINES = timezone(timedelta(hours=8))  # no daylight saving time, and hosts run on UTC
MAX_QUESTION_CHARS = 1_000
MAX_REQUEST_BYTES = 20_000
EXAMPLES = (
    "I was let go for poor performance during probation. Is that allowed?",
    "Nagsara ang kumpanya. May separation pay ba ako?",
    "What does Article 282 say?",
)
HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; font-src 'self'; script-src 'self'; "
        "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}

# Keeps memory and AI costs steady on a small host.
one_at_a_time = threading.Lock()


@asynccontextmanager
async def lifespan(app: FastAPI):
    embedder = None
    app.state.embed_ms = None
    if settings.USE_VECTORS:
        embedder = Embedder(settings.MODEL_DIR)
        # Timed once here: hosts poll /healthz too often to embed on each request.
        start = time.perf_counter()
        embedder.embed_queries(["Tinanggal ako sa trabaho"])
        app.state.embed_ms = round((time.perf_counter() - start) * 1000)
    app.state.searcher = Searcher(settings.INDEX_DIR, embedder)
    app.state.llm = LLM(settings.gemini_api_key(), calls_per_day=settings.AI_CALLS_PER_DAY)
    yield


app = FastAPI(lifespan=lifespan, openapi_url=None)  # no public API, so no API docs
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


@app.middleware("http")
async def guard(request: Request, call_next):
    length = request.headers.get("content-length", "")
    if request.method == "POST" and not length.isdecimal():
        response = Response("This request has no length.", 411)
    elif request.method == "POST" and (len(length) > 9 or int(length) > MAX_REQUEST_BYTES):
        response = Response("This is too long. Please go back and shorten it.", 413)
    else:
        response = await call_next(request)
    response.headers.update(HEADERS)
    if request.method == "POST":
        response.headers["Cache-Control"] = "no-store"  # phones are shared
    return response


templates.env.filters["long_date"] = long_date


def today(now: datetime | None = None) -> date:
    """The date in the Philippines."""
    return (now or datetime.now(UTC)).astimezone(PHILIPPINES).date()


def _page(request: Request, name: str, status_code: int = 200, **context) -> Response:
    context |= {
        "checked_on": request.app.state.searcher.checked_on,
        "coverage_start": settings.COVERAGE_START,
        "disclaimer": settings.DISCLAIMER,
        "examples": EXAMPLES,
        "max_chars": MAX_QUESTION_CHARS,
        "today": today(),
    }
    return templates.TemplateResponse(request, name, context, status_code)


@app.get("/healthz")
def healthz():
    return {"ok": True, "embed_ms": app.state.embed_ms}


@app.get("/")
def home(request: Request, example: str = ""):
    # Links carry a number, so that no question is ever in a URL.
    question = {str(n): text for n, text in enumerate(EXAMPLES, 1)}.get(example, "")
    return _page(request, "ask.html", question=question)


@app.post("/")
def check_the_law(
    request: Request,
    question: Annotated[str, Form()] = "",
    event_date: Annotated[str, Form()] = "",
    original: Annotated[str, Form()] = "",  # the first question, sent along with a reply
    reply: Annotated[str, Form()] = "",
):
    question, original, reply = map(_clean, (question, original, reply))
    is_reply = bool(original)
    typed = {"question": question, "event_date": event_date, "original": original, "reply": reply}

    def refuse(error: str, status_code: int = 400, **changes) -> Response:
        return _page(request, "ask.html", status_code, error=error, **typed | changes)

    if not (reply if is_reply else question):
        if is_reply:
            return refuse("Please write your reply first. If you do not know, say so.")
        return refuse("Please write what happened first.")
    if max(map(len, (question, original, reply))) > MAX_QUESTION_CHARS:
        return refuse(f"Please shorten this to {MAX_QUESTION_CHARS:,} characters or fewer.")
    try:
        day = date.fromisoformat(event_date) if event_date else None
    except ValueError:
        error = "That date does not look right. Please check it, or leave it empty."
        return refuse(error, event_date="")

    asked = _asked_today(request)
    limit = settings.QUESTIONS_PER_VISITOR_PER_DAY
    if asked >= limit + is_reply:  # one more for a reply that the last question asked for
        return refuse(f"You have asked {limit} questions today. Please come back tomorrow.", 429)
    if not one_at_a_time.acquire(blocking=False):
        error = "Someone else's question is being checked. Please try again in a minute."
        return refuse(error, 503)
    try:
        outcome = ask(
            request.app.state.searcher,
            request.app.state.llm,
            original or question,
            reply=reply if is_reply else None,
            event_date=day,
            today=today(),
        )
    except Exception as error:  # noqa: BLE001
        log.error("ask failed: %s", type(error).__name__)  # the message can quote the visitor
        return refuse("Something went wrong on our side. Please try again.", 500)
    finally:
        one_at_a_time.release()

    if outcome.kind == Kind.FOLLOW_UP:
        # The visitor's own date only: a guessed one would override what the reply says.
        follow_up = {"original": question, "event_date": event_date, "outcome": outcome}
        return _count(_page(request, "ask.html", **follow_up), asked + 1)
    points = _points(outcome) if outcome.kind == Kind.ANSWER else []
    if points is None:
        message = f"{UNCITED} {MATCHING}"
        outcome = replace(outcome, kind=Kind.PROVISIONS, message=message)
    typed["question"] = original or question
    page = _page(request, "result.html", outcome=outcome, points=points, **typed)
    return page if outcome.retry else _count(page, asked + 1)


# shortcut: clearing cookies resets the count, add a server-side count per visitor if one drains
# AI_CALLS_PER_DAY. Not by IP address: many mobile users in the Philippines share one.
def _asked_today(request: Request) -> int:
    day, _, count = request.cookies.get("asked", "").partition(":")
    valid = day == today().isoformat() and re.fullmatch(r"[0-9]{1,3}", count)
    return int(count) if valid else 0


def _count(response: Response, asked: int) -> Response:
    value = f"{today().isoformat()}:{asked}"
    response.set_cookie("asked", value, max_age=86_400, httponly=True, samesite="lax")
    return response


def _clean(text: str) -> str:
    # Browsers send each line break as two characters but count it as one.
    return text.replace("\r\n", "\n").strip()


def _points(outcome: Outcome) -> list[tuple[str, Provision, str]] | None:
    """Each claim with its article and the law's own words. None if any words are not found."""
    points = []
    for claim in outcome.draft.claims:
        for provision in (hit.provision for hit in outcome.hits):
            if provision.provision_id == claim.provision_id and (
                quote := law_quote(claim.quote, provision.text)
            ):
                points.append((claim.text, provision, quote))
                break
        else:
            return None
    return points


def status_line(provision: Provision) -> str:
    ended = long_date(provision.effective_to) if provision.effective_to else ""
    match provision.status:
        case Status.REPEALED:
            return f"Repealed. This is no longer the law since {ended}."
        case Status.SUPERSEDED:
            return f"Replaced by a newer version on {ended}."
        case Status.SUSPENDED:
            return "Suspended. This is not the law right now."
    return f"In force since {long_date(provision.effective_from)}."


templates.env.filters["status_line"] = status_line
