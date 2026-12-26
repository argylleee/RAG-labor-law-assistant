import json
from datetime import date
from typing import Literal

import httpx
import pytest
from pydantic import BaseModel, Field

from laborlaw.llm import LLM, LimitReached, ModelError, Reply

KEY = "test-key-not-real"
PROMPT = "Natanggal ako sa trabaho — legal ba ’yon?"


class Citation(BaseModel):
    """A docstring that must not reach the model."""

    title: str
    format: Literal["article", "rule"] = "article"


class Answer(BaseModel):
    summary: str = Field(max_length=200, description="short")
    note: str | None = None
    citations: list[Citation]


GOOD = json.dumps(
    {"summary": "Oo — ’yan", "note": None, "citations": [{"title": "Art. 297", "format": "rule"}]}
)


def ask(llm, **changes):
    args = {"model": "m", "prompt": PROMPT, "schema": Answer, "max_output_tokens": 100}
    return llm.complete(**args | changes)


def make_llm(fake_gemini, cache_dir=None):
    fake_gemini.content = GOOD
    return LLM(KEY, cache_dir, http_client=fake_gemini.http_client)


def schema_nodes(node):
    """Yields every schema object, treating the keys of `properties` and `$defs` as names."""
    yield node
    for keyword, value in node.items():
        if keyword in ("properties", "$defs"):
            children = value.values()
        elif keyword == "anyOf":
            children = value
        elif keyword == "items":
            children = [value]
        else:
            continue
        for child in children:
            yield from schema_nodes(child)


def test_sends_strict_schema(fake_gemini):
    reply = ask(make_llm(fake_gemini))

    assert reply == Reply(Answer.model_validate_json(GOOD), 11, 7, cached=False)
    (sent,) = fake_gemini.requests
    assert fake_gemini.urls == [
        "https://generativelanguage.googleapis.com/v1beta/models/m:generateContent"
    ]
    assert fake_gemini.keys == [KEY]  # in a header, never in the address
    assert sent["contents"] == [{"role": "user", "parts": [{"text": PROMPT}]}]
    assert sent["store"] is False
    config = sent["generationConfig"]
    assert config["thinkingConfig"] == {"thinkingLevel": "LOW"}
    assert config["maxOutputTokens"] == 100
    json_format = config["responseFormat"]["text"]
    assert json_format["mimeType"] == "APPLICATION_JSON"
    nodes = list(schema_nodes(json_format["schema"]))
    objects = [node for node in nodes if node.get("type") == "object"]
    assert len(objects) == 2
    for node in objects:
        assert node["additionalProperties"] is False
        assert node["required"] == list(node["properties"])
    documented = {"type", "properties", "required", "additionalProperties"}
    documented |= {"items", "enum", "anyOf", "$defs", "$ref"}
    assert {keyword for node in nodes for keyword in node} <= documented
    # fields that share a name with a dropped keyword survive
    assert list(json_format["schema"]["$defs"]["Citation"]["properties"]) == ["title", "format"]


def test_second_identical_call_uses_saved_response(fake_gemini, tmp_path):
    llm = make_llm(fake_gemini, tmp_path / "cache")

    first = ask(llm)
    second = ask(llm)

    assert fake_gemini.calls == 1
    assert (first.cached, second.cached) == (False, True)
    assert second.value == first.value
    assert (second.input_tokens, second.output_tokens) == (11, 7)
    (saved,) = (tmp_path / "cache").iterdir()  # no temporary file left behind
    assert KEY not in saved.read_text(encoding="utf-8")


def test_saved_response_needs_no_key(fake_gemini, tmp_path):
    ask(make_llm(fake_gemini, tmp_path))

    assert ask(LLM(None, tmp_path)).cached is True


@pytest.mark.parametrize(
    "change", [{"model": "other"}, {"prompt": "other"}, {"max_output_tokens": 101}]
)
def test_different_call_is_not_served_from_saved_response(fake_gemini, tmp_path, change):
    llm = make_llm(fake_gemini, tmp_path)
    ask(llm)

    assert ask(llm, **change).cached is False
    assert fake_gemini.calls == 2


@pytest.mark.parametrize("junk", ['{"content": "{\\"summ', "[]", '{"content": "{}"}'])
def test_damaged_saved_response_is_replaced(fake_gemini, tmp_path, junk):
    llm = make_llm(fake_gemini, tmp_path)
    ask(llm)
    (saved,) = tmp_path.iterdir()
    saved.write_text(junk, encoding="utf-8")

    assert ask(llm).cached is False
    assert ask(llm).cached is True


def test_interrupted_save_leaves_no_file(fake_gemini, tmp_path, monkeypatch):
    def interrupt(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr("laborlaw.llm.os.replace", interrupt)
    with pytest.raises(KeyboardInterrupt):
        ask(make_llm(fake_gemini, tmp_path))

    assert list(tmp_path.iterdir()) == []


def test_rejected_reply_is_not_saved(fake_gemini, tmp_path):
    llm = make_llm(fake_gemini, tmp_path)
    fake_gemini.content = '{"summary": "no citations"}'

    with pytest.raises(ModelError):
        ask(llm)
    assert list(tmp_path.iterdir()) == []


def limit_body(delay=None, quota="GenerateRequestsPerMinutePerProjectPerModel"):
    details = [{"@type": "type.googleapis.com/google.rpc.QuotaFailure"}]
    details[0]["violations"] = [{"quotaId": quota}]
    if delay is not None:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay})
    return json.dumps({"error": {"code": 429, "message": PROMPT, "details": details}})


@pytest.mark.parametrize(
    ("status", "body", "retry_after", "daily"),
    [
        (429, limit_body("12s"), 12, False),
        (429, limit_body("12.5s"), 12.5, False),
        (429, limit_body(), 60, False),
        (429, limit_body("soon"), 60, False),
        (429, limit_body("nans"), 60, False),
        (429, limit_body("-5s"), 60, False),
        (429, limit_body("12s", "GenerateRequestsPerDayPerProjectPerModel"), 86_400, True),
        (429, "<html>", 60, False),
        (429, "[]", 60, False),
        (402, "{}", 86_400, True),  # no credits left
    ],
)
def test_rate_limit(fake_gemini, status, body, retry_after, daily):
    llm = make_llm(fake_gemini)
    fake_gemini.status, fake_gemini.body = status, body

    with pytest.raises(LimitReached) as caught:
        ask(llm)

    assert (caught.value.retry_after, caught.value.daily) == (retry_after, daily)
    assert PROMPT not in str(caught.value)
    assert fake_gemini.calls == 1


def test_calls_per_day_are_capped(fake_gemini, tmp_path, monkeypatch):
    day = date(2026, 12, 26)
    monkeypatch.setattr("laborlaw.llm._today", lambda: day)
    fake_gemini.content = GOOD
    llm = LLM(KEY, tmp_path, http_client=fake_gemini.http_client, calls_per_day=2)
    ask(llm)
    ask(llm)  # saved, so it costs nothing
    ask(llm, prompt="second")
    with pytest.raises(LimitReached) as caught:
        ask(llm, prompt="third")
    assert caught.value.daily and fake_gemini.calls == 2

    day = date(2026, 12, 27)
    ask(llm, prompt="third")
    assert fake_gemini.calls == 3


@pytest.mark.parametrize(
    "failure",
    [
        {"error": httpx.ReadTimeout},
        {"error": httpx.ConnectError},
        {"status": 500},
        {"status": 401},
        {"content": "not json " + PROMPT},
        {"content": '{"summary": 1}'},
        {"content": None},
        {"finish_reason": "MAX_TOKENS"},  # cut off, although the content parses
        {"finish_reason": "SAFETY"},
        {"body": '{"promptFeedback": {"blockReason": "SAFETY"}}'},
        {"body": "<html>"},
        {"body": "{}"},
        {"status": 400, "body": json.dumps({"error": {"message": PROMPT}})},
    ],
    ids=repr,
)
def test_other_failures_raise_model_error(fake_gemini, failure):
    llm = make_llm(fake_gemini)
    vars(fake_gemini).update(failure)

    with pytest.raises(ModelError) as caught:
        ask(llm)

    assert PROMPT not in str(caught.value)
    error = caught.value  # a traceback must not print a cause that quotes the prompt
    assert error.__context__ is None or error.__suppress_context__
    assert fake_gemini.calls == 1


def test_no_key_and_nothing_saved_raises_model_error(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)  # only the argument counts

    with pytest.raises(ModelError):
        ask(LLM(None, tmp_path))
