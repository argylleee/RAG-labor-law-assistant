import json
from pathlib import Path

import httpx
import pytest

from laborlaw.dole_pdf import body_text
from laborlaw.llm import Reply


class FakeGroq:
    """Stands in for Groq's HTTP API. Set the attributes, then pass `http_client` to `LLM`."""

    def __init__(self):
        self.requests: list[dict] = []
        self.status = 200
        self.headers: dict[str, str] = {}
        self.content = "{}"  # the model's reply text
        self.finish_reason = "stop"
        self.body: str | None = None  # replaces the whole JSON response body
        self.error: type[httpx.TransportError] | None = None
        self.http_client = httpx.Client(transport=httpx.MockTransport(self._handle))

    @property
    def calls(self) -> int:
        return len(self.requests)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        if self.error:
            raise self.error("fake failure", request=request)
        if self.body is not None:
            headers = {"content-type": "application/json", **self.headers}
            return httpx.Response(self.status, headers=headers, text=self.body)
        completion = {
            "id": "chatcmpl-fake",
            "object": "chat.completion",
            "created": 0,
            "model": self.requests[-1]["model"],
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": self.content},
                    "finish_reason": self.finish_reason,
                }
            ],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
        }
        return httpx.Response(self.status, headers=self.headers, json=completion)


@pytest.fixture
def fake_groq():
    fake = FakeGroq()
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
