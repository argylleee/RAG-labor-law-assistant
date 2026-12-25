"""Web app."""

import time
from contextlib import asynccontextmanager

from fastapi import FastAPI

from laborlaw import settings
from laborlaw.embed import Embedder


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.embedder = None
    app.state.embed_ms = None
    if settings.USE_VECTORS:
        app.state.embedder = Embedder(settings.MODEL_DIR)
        # Timed once here: hosts poll /healthz too often to embed on each request.
        start = time.perf_counter()
        app.state.embedder.embed_queries(["Tinanggal ako sa trabaho"])
        app.state.embed_ms = round((time.perf_counter() - start) * 1000)
    yield


app = FastAPI(lifespan=lifespan)


@app.get("/healthz")
def healthz():
    return {"ok": True, "embed_ms": app.state.embed_ms}
