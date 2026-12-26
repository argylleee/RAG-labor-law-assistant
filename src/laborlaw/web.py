"""Web app."""

import time
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from laborlaw import settings
from laborlaw.embed import Embedder
from laborlaw.llm import LLM
from laborlaw.search import Searcher

HERE = Path(__file__).parent
PHILIPPINES = timezone(timedelta(hours=8))  # no daylight saving time, and hosts run on UTC
MAX_QUESTION_CHARS = 1_000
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
    app.state.llm = LLM(settings.groq_api_key())
    yield


app = FastAPI(lifespan=lifespan, openapi_url=None)  # no public API, so no API docs
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


@app.middleware("http")
async def add_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.update(HEADERS)
    return response


def long_date(day: date) -> str:
    return f"{day:%B} {day.day}, {day.year}"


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
