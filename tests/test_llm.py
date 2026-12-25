import json
from typing import Literal

import httpx
import pytest
from pydantic import BaseModel, Field

from laborlaw.llm import LLM, LimitReached, ModelError, Reply

KEY = "test-key-not-real"
PROMPT = "Natanggal ako sa trabaho — legal ba ’yon?"


class Citation(BaseModel):
    """A docstring that must not reach Groq."""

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


def make_llm(fake_groq, cache_dir=None):
    fake_groq.content = GOOD
    return LLM(KEY, cache_dir, http_client=fake_groq.http_client)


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


def test_sends_strict_schema(fake_groq):
    reply = ask(make_llm(fake_groq))

    assert reply == Reply(Answer.model_validate_json(GOOD), 11, 7, cached=False)
    (sent,) = fake_groq.requests
    assert sent["messages"] == [{"role": "user", "content": PROMPT}]
    assert sent["reasoning_effort"] == "low"
    assert sent["include_reasoning"] is False
    assert sent["max_completion_tokens"] == 100
    json_schema = sent["response_format"]["json_schema"]
    assert json_schema["strict"] is True
    nodes = list(schema_nodes(json_schema["schema"]))
    objects = [node for node in nodes if node.get("type") == "object"]
    assert len(objects) == 2
    for node in objects:
        assert node["additionalProperties"] is False
        assert node["required"] == list(node["properties"])
    documented = {"type", "properties", "required", "additionalProperties"}
    documented |= {"items", "enum", "anyOf", "$defs", "$ref"}
    assert {keyword for node in nodes for keyword in node} <= documented
    # fields that share a name with a dropped keyword survive
    assert list(json_schema["schema"]["$defs"]["Citation"]["properties"]) == ["title", "format"]


def test_second_identical_call_uses_saved_response(fake_groq, tmp_path):
    llm = make_llm(fake_groq, tmp_path / "cache")

    first = ask(llm)
    second = ask(llm)

    assert fake_groq.calls == 1
    assert (first.cached, second.cached) == (False, True)
    assert second.value == first.value
    assert (second.input_tokens, second.output_tokens) == (11, 7)
    (saved,) = (tmp_path / "cache").iterdir()  # no temporary file left behind
    assert KEY not in saved.read_text(encoding="utf-8")


def test_saved_response_needs_no_key(fake_groq, tmp_path):
    ask(make_llm(fake_groq, tmp_path))

    assert ask(LLM(None, tmp_path)).cached is True


@pytest.mark.parametrize(
    "change", [{"model": "other"}, {"prompt": "other"}, {"max_output_tokens": 101}]
)
def test_different_call_is_not_served_from_saved_response(fake_groq, tmp_path, change):
    llm = make_llm(fake_groq, tmp_path)
    ask(llm)

    assert ask(llm, **change).cached is False
    assert fake_groq.calls == 2


@pytest.mark.parametrize("junk", ['{"content": "{\\"summ', "[]", '{"content": "{}"}'])
def test_damaged_saved_response_is_replaced(fake_groq, tmp_path, junk):
    llm = make_llm(fake_groq, tmp_path)
    ask(llm)
    (saved,) = tmp_path.iterdir()
    saved.write_text(junk, encoding="utf-8")

    assert ask(llm).cached is False
    assert ask(llm).cached is True


def test_interrupted_save_leaves_no_file(fake_groq, tmp_path, monkeypatch):
    def interrupt(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr("laborlaw.llm.os.replace", interrupt)
    with pytest.raises(KeyboardInterrupt):
        ask(make_llm(fake_groq, tmp_path))

    assert list(tmp_path.iterdir()) == []


def test_rejected_reply_is_not_saved(fake_groq, tmp_path):
    llm = make_llm(fake_groq, tmp_path)
    fake_groq.content = '{"summary": "no citations"}'

    with pytest.raises(ModelError):
        ask(llm)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("header", "retry_after", "daily"),
    [
        ("12", 12, False),  # minute limit
        ("60", 60, False),
        ("5400", 5400, True),  # daily limit
        (None, 60, False),
        ("soon", 60, False),
        ("nan", 60, False),
        ("-5", 60, False),
    ],
)
def test_rate_limit(fake_groq, header, retry_after, daily):
    llm = make_llm(fake_groq)
    fake_groq.status = 429
    fake_groq.headers = {} if header is None else {"retry-after": header}

    with pytest.raises(LimitReached) as caught:
        ask(llm)

    assert (caught.value.retry_after, caught.value.daily) == (retry_after, daily)
    assert fake_groq.calls == 1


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
        {"finish_reason": "length"},  # cut off, although the content parses
        {"body": "<html>"},
        {"body": "{}"},
        {"status": 400, "body": json.dumps({"error": {"message": PROMPT}})},
    ],
    ids=repr,
)
def test_other_failures_raise_model_error(fake_groq, failure):
    llm = make_llm(fake_groq)
    vars(fake_groq).update(failure)

    with pytest.raises(ModelError) as caught:
        ask(llm)

    assert PROMPT not in str(caught.value)
    error = caught.value  # a traceback must not print a cause that quotes the prompt
    assert error.__context__ is None or error.__suppress_context__
    assert fake_groq.calls == 1


def test_no_key_and_nothing_saved_raises_model_error(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", KEY)  # only the argument counts

    with pytest.raises(ModelError):
        ask(LLM(None, tmp_path))
