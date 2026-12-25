"""The only module that talks to a model provider: Groq with strict JSON output."""

import hashlib
import json
import math
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import groq
import httpx
from pydantic import BaseModel

TIMEOUT_SECONDS = 30
# The only JSON Schema keywords Groq documents for strict mode.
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
        super().__init__(f"Groq rate limit reached, retry after {retry_after:g} seconds")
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
    ):
        # Without a key there is no client: Groq() would fall back to GROQ_API_KEY.
        self._client = (
            groq.Groq(
                api_key=api_key, max_retries=0, timeout=TIMEOUT_SECONDS, http_client=http_client
            )
            if api_key
            else None
        )
        self._cache_dir = cache_dir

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
        if not self._client:
            raise ModelError("no API key and no saved response")

        try:
            completion = self._client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema.__name__,
                        "strict": True,
                        "schema": strict_schema,
                    },
                },
                max_completion_tokens=max_output_tokens,
                reasoning_effort="low",
                include_reasoning=False,
            )
            choice = completion.choices[0]
            if choice.finish_reason != "stop":
                raise ModelError(f"reply ended early: {choice.finish_reason}")
            content = choice.message.content
            reply = Reply(
                schema.model_validate_json(content),
                completion.usage.prompt_tokens,
                completion.usage.completion_tokens,
                cached=False,
            )
        except groq.RateLimitError as error:
            raise LimitReached(_retry_after(error.response)) from None
        except ModelError:
            raise
        except Exception as error:  # noqa: BLE001
            # Anything else from the provider. `from None`: the cause can quote the prompt.
            status = getattr(error, "status_code", "")
            raise ModelError(f"{type(error).__name__} {status}".strip()) from None

        if path:
            _save(path, content, reply)
        return reply


def _strict(node: dict) -> dict:
    """Rewrites a pydantic JSON schema into the subset Groq's strict mode accepts."""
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
    try:
        seconds = float(response.headers["retry-after"])
    except KeyError, ValueError:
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
