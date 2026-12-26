"""Web app."""

import logging
import re
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Form, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from markupsafe import Markup, escape
from starlette.exceptions import HTTPException

from laborlaw import settings, texts
from laborlaw.answer import LIST_MARKER, marked_text
from laborlaw.corpus import ENDED, Provision, Status
from laborlaw.embed import Embedder
from laborlaw.law import Law, key
from laborlaw.llm import LLM
from laborlaw.pipeline import Kind, Outcome, ask, long_date
from laborlaw.search import Searcher
from laborlaw.texts import Text, join

log = logging.getLogger(__name__)

HERE = Path(__file__).parent
PHILIPPINES = timezone(timedelta(hours=8))  # no daylight saving time, and hosts run on UTC
MAX_QUESTION_CHARS = 1_000
MAX_REQUEST_BYTES = 20_000
MAX_WHOLE_ARTICLE_CHARS = 2_100  # an answer shows only the marked parts of a longer one
# The pages that the language form may go back to. A longer list would let a link leave the site.
OUR_PAGES = re.compile(r"/(law(/(old-)?[0-9]{1,3}(-[A-Z])?)?|help|about)?")
HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; font-src 'self'; script-src 'self'; "
        "img-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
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
    app.state.law = Law(app.state.searcher.corpus)
    app.state.llm = LLM(settings.gemini_api_key(), calls_per_day=settings.AI_CALLS_PER_DAY)
    yield


app = FastAPI(lifespan=lifespan, openapi_url=None)  # no public API, so no API docs
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


@app.middleware("http")
async def guard(request: Request, call_next):
    length = request.headers.get("content-length", "")
    if request.method == "POST" and not length.isdecimal():
        response = _page(request, "error.html", 411, message=texts.APP_ERROR)
    elif request.method == "POST" and (len(length) > 9 or int(length) > MAX_REQUEST_BYTES):
        message = texts.TOO_LONG.format(limit=MAX_QUESTION_CHARS)
        response = _page(request, "error.html", 413, message=message)
    else:
        response = await call_next(request)
    response.headers.update(HEADERS)
    if request.method == "POST":
        response.headers["Cache-Control"] = "no-store"  # phones are shared
    return response


@pass_context
def pick(context, text: tuple[str, str]) -> str:
    """The text in the visitor's language, for places that cannot hold markup."""
    return text[context["language"] == "en"]


@pass_context
def t(context, fil: Text | str, en: str = "", tag: str = "span", **attributes) -> Markup:
    """An element in the visitor's language. It carries the other one for page.js to swap in."""
    text = fil if isinstance(fil, Text) else Text(fil, en)
    shown, other = text if context["language"] == "fil" else reversed(text)
    if shown != other:
        attributes["data_other"] = other
    listed = "".join(
        f' {name.strip("_").replace("_", "-")}="{escape(value)}"'
        for name, value in attributes.items()
        if value is not None
    )
    return Markup(f"<{tag}{listed}>{escape(shown)}</{tag}>")


templates.env.globals |= {"t": t, "texts": texts}
templates.env.filters |= {"key": key, "long_date": long_date, "pick": pick}


def today(now: datetime | None = None) -> date:
    """The date in the Philippines."""
    return (now or datetime.now(UTC)).astimezone(PHILIPPINES).date()


def _language(request: Request) -> Literal["fil", "en"]:
    return "en" if request.cookies.get("lang") == "en" else "fil"


def _page(request: Request, name: str, status_code: int = 200, **context) -> Response:
    context |= {
        "checked_on": request.app.state.searcher.checked_on,
        "coverage_start": settings.COVERAGE_START,
        "dismissal": [request.app.state.law.get(name.removeprefix("lc-")) for name in texts.PLAIN],
        "disclaimer": texts.DISCLAIMER,
        "language": _language(request),
        "max_chars": MAX_QUESTION_CHARS,
        "today": today(),
    }
    return templates.TemplateResponse(request, name, context, status_code)


@app.get("/healthz")
def healthz():
    return {"ok": True, "embed_ms": app.state.embed_ms}


@app.head("/")
@app.get("/")
def home(request: Request):
    return _page(request, "ask.html")


@app.get("/law")
def the_law(request: Request, number: str = ""):
    if not number.strip():
        return _page(request, "law.html", articles=request.app.state.law.articles)
    # People also type "Article 297". "1,000" is one number, not Article 1.
    number = re.sub(r"(?<=[0-9])[,.](?=[0-9]{3}(?![0-9]))", "", number)
    found = re.search(r"[0-9]+(-[a-z])?", number, re.IGNORECASE)
    wanted = (found[0] if found else number.strip())[:20].upper()
    matches = request.app.state.searcher.lookup_article(wanted)
    if len(matches) == 1:
        return RedirectResponse(f"/law/{key(matches[0])}", 303)
    message = (texts.TWO_MATCHES if matches else texts.NO_SUCH_ARTICLE).format(n=wanted)
    context = {"typed": wanted, "message": message, "matches": matches}
    return _page(request, "law.html", 200 if matches else 404, **context)


@app.get("/law/{name}")
def article(request: Request, name: str):
    law = request.app.state.law
    if (provision := law.get(name)) is None:
        raise HTTPException(404)
    context = {"notes": law.notes(provision), "neighbors": law.neighbors(provision)}
    return _page(request, "article.html", provision=provision, **context)


@app.get("/help")
def get_help(request: Request):
    return _page(request, "help.html")


@app.get("/about")
def about(request: Request):
    return _page(request, "about.html")


@app.exception_handler(HTTPException)
def no_page(request: Request, error: HTTPException) -> Response:
    page = _page(request, "error.html", error.status_code, message=texts.NOT_FOUND)
    page.headers.update(error.headers or {})
    return page


@app.exception_handler(RequestValidationError)
def not_text(request: Request, error: RequestValidationError) -> Response:
    return _page(request, "ask.html", 400, error=texts.EMPTY_QUESTION)


@app.post("/language")
def choose_language(
    lang: Annotated[str, Form()] = "", next_page: Annotated[str, Form(alias="next")] = ""
):
    response = RedirectResponse(next_page if OUR_PAGES.fullmatch(next_page) else "/", 303)
    language = "en" if lang == "en" else "fil"
    response.set_cookie("lang", language, max_age=31_536_000, samesite="lax")  # page.js reads it
    return response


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

    def refuse(error: Text, status_code: int = 400, **changes) -> Response:
        return _page(request, "ask.html", status_code, error=error, **typed | changes)

    if not (reply if is_reply else question):
        if is_reply:
            return refuse(texts.EMPTY_REPLY)
        return refuse(texts.EMPTY_QUESTION)
    if max(map(len, (question, original, reply))) > MAX_QUESTION_CHARS:
        return refuse(texts.TOO_LONG.format(limit=MAX_QUESTION_CHARS))
    try:
        day = date.fromisoformat(event_date) if event_date else None
    except ValueError:
        return refuse(texts.BAD_DATE, event_date="")

    asked = _asked_today(request)
    limit = settings.QUESTIONS_PER_VISITOR_PER_DAY
    if asked >= limit + is_reply:  # one more for a reply that the last question asked for
        return refuse(texts.DAY_LIMIT.format(n=limit), 429)
    if not one_at_a_time.acquire(blocking=False):
        return refuse(texts.BUSY, 503)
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
        return refuse(texts.APP_ERROR, 500)
    finally:
        one_at_a_time.release()

    if outcome.kind == Kind.FOLLOW_UP:
        # The visitor's own date only: a guessed one would override what the reply says.
        follow_up = {"original": question, "event_date": event_date, "outcome": outcome}
        return _count(_page(request, "ask.html", **follow_up), asked + 1)
    sections = _sections(outcome) if outcome.kind == Kind.ANSWER else []
    if sections is None:
        sections = []
        message = join(texts.UNCITED, texts.MATCHING)
        outcome = replace(outcome, kind=Kind.PROVISIONS, message=message)
    typed["question"] = original or question
    page = _page(request, "result.html", outcome=outcome, sections=sections, **typed)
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


@dataclass(frozen=True)
class Section:
    """One article of an answer, with everything the answer says about it."""

    provision: Provision
    notes: tuple[str, ...]
    lines: list[list[tuple[str, bool]]]  # an empty line stands for law that is left out
    whole: bool


def _sections(outcome: Outcome) -> list[Section] | None:
    """The articles in the order the answer uses them. None if any quote is not in the law."""
    provisions = {hit.provision.provision_id: hit.provision for hit in outcome.hits}
    claims = outcome.draft.claims
    sections = []
    for name in dict.fromkeys(claim.provision_id for claim in claims):
        about = [claim for claim in claims if claim.provision_id == name]
        if name not in provisions:
            return None
        text = provisions[name].text
        if (lines := marked_text([claim.quote for claim in about], text)) is None:
            return None
        whole = len(text) <= MAX_WHOLE_ARTICLE_CHARS
        notes = tuple(claim.text for claim in about)
        shown = lines if whole else _only_marked(lines)
        sections.append(Section(provisions[name], notes, shown, whole))
    return sections


def _only_marked(lines: list[list[tuple[str, bool]]]) -> list[list[tuple[str, bool]]]:
    shown = []
    for line in lines:
        if any(marked for _, marked in line):
            shown.append(line)
        elif not shown or shown[-1]:
            shown.append([])
    return shown


def _lines(text: str) -> list[list[tuple[str, bool]]]:
    return marked_text([], text) or []


def _marker(line: list[tuple[str, bool]]) -> tuple[str, list[tuple[str, bool]]]:
    """The "(a)" that starts a line of a list, and the rest of the line."""
    words, marked = line[0]
    if not (found := LIST_MARKER.match(words)):
        return "", line
    return found[0].strip(), [(words[found.end() :], marked), *line[1:]]


def status_line(provision: Provision) -> Text:
    labels = {
        Status.IN_FORCE: texts.IN_FORCE,
        Status.REPEALED: texts.REPEALED,
        Status.SUPERSEDED: texts.SUPERSEDED,
        Status.SUSPENDED: texts.SUSPENDED,
    }
    ended = provision.status in ENDED and provision.effective_to
    return labels[provision.status].format(
        date=long_date(ended if ended else provision.effective_from)
    )


templates.env.filters |= {"status_line": status_line, "lines": _lines, "marker": _marker}
