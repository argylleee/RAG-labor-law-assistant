"""The only module that talks to a model provider: Gemini with JSON output."""

import hashlib
import json
import math
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
from pydantic import BaseModel

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
TIMEOUT_SECONDS = 30
A_DAY = 86_400
# Enough for our schemas. Gemini ignores or rejects some of the other JSON Schema keywords.
SCHEMA_KEYWORDS = {
    "type",
    "properties",
    "required",
    "additionalProperties",
    "items",
    "enum",
    "anyOf",
    "$defs",
    "$ref",
}


@dataclass(frozen=True)
class Reply[T]:
    value: T
    input_tokens: int
    output_tokens: int
    cached: bool


class LimitReached(Exception):
    def __init__(self, retry_after: float):
        super().__init__(f"rate limit reached, retry after {retry_after:g} seconds")
        self.retry_after = retry_after  # seconds
        self.daily = retry_after > 60


class ModelError(Exception):
    """No usable reply. The message never includes the prompt."""


class LLM:
    def __init__(
        self,
        api_key: str | None,
        cache_dir: Path | None = None,
        http_client: httpx.Client | None = None,
        calls_per_day: int | None = None,
    ):
        self._api_key = api_key
        self._cache_dir = cache_dir
        self._client = http_client or httpx.Client(timeout=TIMEOUT_SECONDS)
        self._calls_per_day = calls_per_day
        self._day, self._calls = _today(), 0

    def complete[T: BaseModel](
        self, *, model: str, prompt: str, schema: type[T], max_output_tokens: int
    ) -> Reply[T]:
        strict_schema = _strict(schema.model_json_schema())
        path = None
        if self._cache_dir:
            key = json.dumps([model, prompt, strict_schema, max_output_tokens])
            path = self._cache_dir / f"{hashlib.sha256(key.encode()).hexdigest()}.json"
            if reply := _load(path, schema):
                return reply
        if not self._api_key:
            raise ModelError("no API key and no saved response")
        self._count_call()

        try:
            response = self._client.post(
                URL.format(model=model),
                headers={"x-goog-api-key": self._api_key},
                json={
                    "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "maxOutputTokens": max_output_tokens,
                        "thinkingConfig": {"thinkingLevel": "LOW"},
                        "responseFormat": {
                            "text": {"mimeType": "APPLICATION_JSON", "schema": strict_schema}
                        },
                    },
                    "store": False,  # keep questions out of the project's logs
                },
            )
            if response.status_code == 402:  # no credits left
                raise LimitReached(A_DAY)
            if response.status_code == 429:
                raise LimitReached(_retry_after(response))
            if response.status_code != 200:
                raise ModelError(f"status {response.status_code}")
            data = response.json()
            candidate = data["candidates"][0]
            if candidate["finishReason"] != "STOP":
                raise ModelError(f"reply ended early: {candidate['finishReason']}")
            parts = candidate["content"]["parts"]
            content = "".join(part["text"] for part in parts if not part.get("thought"))
            usage = data["usageMetadata"]
            reply = Reply(
                schema.model_validate_json(content),
                usage["promptTokenCount"],
                usage["candidatesTokenCount"] + usage.get("thoughtsTokenCount", 0),
                cached=False,
            )
        except LimitReached, ModelError:
            raise
        except Exception as error:  # noqa: BLE001
            # Anything else from the provider. `from None`: the cause can quote the prompt.
            raise ModelError(type(error).__name__) from None

        if path:
            _save(path, content, reply)
        return reply

    # shortcut: the count is in memory, so a restart resets it. Keep it in a file or database if
    # the app runs on a host that restarts often or in more than one process.
    def _count_call(self) -> None:
        if self._calls_per_day is None:
            return
        if self._day != (today := _today()):
            self._day, self._calls = today, 0
        if self._calls >= self._calls_per_day:
            raise LimitReached(A_DAY)
        self._calls += 1


def _today() -> date:
    return datetime.now(UTC).date()


def _strict(node: dict) -> dict:
    """Rewrites a pydantic JSON schema into the subset we send, with every field required."""
    strict = {}
    for keyword, value in node.items():
        if keyword not in SCHEMA_KEYWORDS:
            continue
        if keyword in ("properties", "$defs"):  # the keys here are names, not keywords
            value = {name: _strict(child) for name, child in value.items()}
        elif keyword == "anyOf":
            value = [_strict(child) for child in value]
        elif keyword == "items":
            value = _strict(value)
        strict[keyword] = value
    if strict.get("type") == "object":
        strict["additionalProperties"] = False
        strict["required"] = list(strict.get("properties", {}))
    return strict


def _retry_after(response: httpx.Response) -> float:
    if "PerDay" in response.text:  # the name of the limit. The delay beside it is too short.
        return A_DAY
    try:
        details = response.json()["error"]["details"]
        delay = next(detail["retryDelay"] for detail in details if "retryDelay" in detail)
        seconds = float(delay.removesuffix("s"))
    except ValueError, KeyError, TypeError, AttributeError, StopIteration:
        return 60
    return seconds if math.isfinite(seconds) and seconds >= 0 else 60


def _load[T: BaseModel](path: Path, schema: type[T]) -> Reply[T] | None:
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        return Reply(
            schema.model_validate_json(saved["content"]),
            saved["input_tokens"],
            saved["output_tokens"],
            cached=True,
        )
    except OSError, ValueError, KeyError, TypeError:
        return None  # missing, damaged or out of date: ask again


def _save(path: Path, content: str, reply: Reply) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    saved = {
        "content": content,
        "input_tokens": reply.input_tokens,
        "output_tokens": reply.output_tokens,
    }
    # Write beside the target, then rename, so a half-written file never has the real name.
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(saved, file)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
