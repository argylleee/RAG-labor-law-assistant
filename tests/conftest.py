import json
from pathlib import Path

import httpx
import pytest

from laborlaw.dole_pdf import body_text
from laborlaw.llm import Reply


class FakeGemini:
    """Stands in for Gemini's HTTP API. Set the attributes, then pass `http_client` to `LLM`."""

    def __init__(self):
        self.requests: list[dict] = []
        self.urls: list[str] = []
        self.keys: list[str | None] = []
        self.status = 200
        self.retry_delay = "7s"  # sent with status 429
        self.content = "{}"  # the model's reply text
        self.finish_reason = "STOP"
        self.body: str | None = None  # replaces the whole JSON response body
        self.error: type[httpx.TransportError] | None = None
        self.http_client = httpx.Client(transport=httpx.MockTransport(self._handle))

    @property
    def calls(self) -> int:
        return len(self.requests)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        self.urls.append(str(request.url))
        self.keys.append(request.headers.get("x-goog-api-key"))
        if self.error:
            raise self.error("fake failure", request=request)
        if self.body is not None:
            return httpx.Response(self.status, text=self.body)
        if self.status == 429:
            error = {"details": [{"retryDelay": self.retry_delay}]}
            return httpx.Response(429, json={"error": error})
        reply = {
            "candidates": [
                {
                    "content": {"role": "model", "parts": [{"text": self.content}]},
                    "finishReason": self.finish_reason,
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 11,
                "candidatesTokenCount": 4,
                "thoughtsTokenCount": 3,
                "totalTokenCount": 18,
            },
        }
        return httpx.Response(self.status, json=reply)


@pytest.fixture
def fake_gemini():
    fake = FakeGemini()
    yield fake
    fake.http_client.close()


class SpyLLM:
    """Stands in for `LLM`. Records the call and returns `value` in a `Reply`."""

    def __init__(self):
        self.value = None  # set by the test, any schema
        self.prompt = self.model = self.max_output_tokens = None

    def complete(self, *, model, prompt, schema, max_output_tokens) -> Reply:
        self.model, self.prompt, self.max_output_tokens = model, prompt, max_output_tokens
        return Reply(self.value, 0, 0, cached=False)


@pytest.fixture
def spy_llm():
    return SpyLLM()


@pytest.fixture(scope="session")
def pdf_text():
    pdf = Path("downloads/labor-code-2022.pdf")
    if not pdf.exists():
        pytest.skip("PDF is not in the repo")
    return body_text(pdf)
