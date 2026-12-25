import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("taglish_check", ROOT / "scripts/taglish_check.py")
taglish_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(taglish_check)

CONTENT = json.dumps(
    {
        "topic": "dismissal",
        "language": "taglish",
        "event_date": None,
        "months_of_service": None,
        "english_query": "termination without just cause",
        "missing_facts": [],
        "follow_up_question": None,
    }
)


@pytest.fixture(autouse=True)
def no_real_key(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)


@pytest.fixture
def run(tmp_path, fake_groq):
    fake_groq.content = CONTENT
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        fake_groq.status = 200

    def run(*argv):
        return taglish_check.main(
            list(argv),
            cache_dir=tmp_path / "cache",
            http_client=fake_groq.http_client,
            sleep=sleep,
        )

    run.waits = waits
    return run


def test_questions_file():
    lines = taglish_check.QUESTIONS.read_text(encoding="utf-8").splitlines()
    cases = [json.loads(line) for line in lines]
    assert len(cases) == len({case["id"] for case in cases}) == 10
    assert all(case.keys() == {"id", "question", "topic", "key_terms"} for case in cases)
    topics = Counter(case["topic"] for case in cases)
    assert topics == {"dismissal": 7, "wages": 1, "leave": 1, "out_of_scope": 1}


def test_always_answering_dismissal_does_not_pass(run, monkeypatch, capsys):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    assert run() == 0  # the fake says "dismissal" to every question
    assert "Topics right: 7 of 10" in capsys.readouterr().out


def test_scores_topics_and_costs_nothing_the_second_time(run, fake_groq, monkeypatch, capsys):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    assert run() == 0
    assert fake_groq.calls == 10
    output = capsys.readouterr().out
    assert "Topics right: 7 of 10" in output
    assert "termination without just cause" in output
    assert "test-key" not in output

    monkeypatch.delenv("GROQ_API_KEY")  # saved responses need no key
    assert run() == 0
    assert fake_groq.calls == 10


def test_model_option(run, fake_groq, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    assert run("--model", "openai/gpt-oss-120b") == 0
    assert {request["model"] for request in fake_groq.requests} == {"openai/gpt-oss-120b"}


def test_without_key_or_saved_responses(run, fake_groq, capsys):
    assert run() == 1
    assert fake_groq.calls == 0
    assert "GROQ_API_KEY" in capsys.readouterr().out


def test_waits_out_a_minute_limit(run, fake_groq, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    fake_groq.status, fake_groq.headers = 429, {"retry-after": "7"}
    assert run() == 0
    assert run.waits == [7]
    assert fake_groq.calls == 11


def test_stops_on_a_daily_limit(run, fake_groq, monkeypatch, capsys):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    fake_groq.status, fake_groq.headers = 429, {"retry-after": "3600"}
    assert run() == 1
    assert run.waits == []
    assert fake_groq.calls == 1
    assert "daily limit" in capsys.readouterr().out


def test_a_failed_reply_is_not_a_pass(run, fake_groq, monkeypatch, capsys):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    fake_groq.status = 401
    assert run() == 1
    output = capsys.readouterr().out
    assert "AuthenticationError" in output
    assert "Topics right: 0 of 10" in output
    assert "10 questions got no reply" in output
