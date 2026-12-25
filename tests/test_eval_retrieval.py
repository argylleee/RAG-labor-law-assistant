import importlib.util
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from laborlaw.corpus import Provision, Status, load_corpus
from laborlaw.search import Hit, Searcher, SearchOptions, build_index
from laborlaw.settings import COVERAGE_START

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("eval_retrieval", ROOT / "evals/retrieval.py")
retrieval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(retrieval)
check, load_questions, recall = retrieval.check, retrieval.load_questions, retrieval.recall


@pytest.fixture(scope="module")
def questions():
    return load_questions(ROOT / "evals/questions/dev.jsonl")


@pytest.fixture(scope="module")
def corpus():
    return {p.provision_id: p for p in load_corpus(ROOT / "data/provisions.json")}


# The question file


def test_questions_are_valid():
    qs = load_questions(ROOT / "evals/questions/dev.jsonl")
    known = {p.provision_id for p in load_corpus(ROOT / "data/provisions.json")}
    assert len(qs) == 30 and len({q.id for q in qs}) == 30
    assert all(set(q.required) <= known for q in qs)
    assert all(q.required for q in qs if q.behavior == "answer")


def test_question_mix(questions):
    assert Counter(q.type for q in questions) == {
        "single": 8,
        "multiple": 8,
        "version": 4,
        "missing_fact": 3,
        "unsupported": 4,
        "adversarial": 3,
    }
    assert Counter(q.language for q in questions) == {"english": 18, "taglish": 12}


def test_pairs_ask_the_same_thing_in_both_languages(questions):
    pairs = {}
    for q in questions:
        if q.pair:
            pairs.setdefault(q.pair, []).append(q)
    assert len(pairs) == 8
    differs = {"id", "language", "question", "reply", "reviewed_by"}
    for english, taglish in pairs.values():
        assert (english.language, taglish.language) == ("english", "taglish")
        assert english.model_dump(exclude=differs) == taglish.model_dump(exclude=differs)


def test_labels_rest_on_the_law_of_that_day(questions, corpus):
    for q in questions:
        assert COVERAGE_START <= q.event_date <= retrieval.TODAY, q.id
        assert set(q.basis) == set(q.required), q.id
        for provision_id, quotes in q.basis.items():
            assert corpus[provision_id].in_force_on(q.event_date), (q.id, provision_id)
            assert quotes, (q.id, provision_id)
            for quote in quotes:
                assert len(quote) >= 20 and quote in corpus[provision_id].text, (q.id, quote)


def test_each_behavior_has_what_it_needs(questions):
    for q in questions:
        assert q.must_include and q.must_not, q.id
        assert (q.behavior == "follow_up") == bool(q.reply) == (q.type == "missing_fact"), q.id
        assert (q.behavior == "declined") == (not q.required) == (q.type == "unsupported"), q.id


def test_article_questions_require_every_reading_of_the_number(questions, corpus, tmp_path):
    build_index(list(corpus.values()), None, tmp_path / "index")
    searcher = Searcher(tmp_path / "index", None)
    articles = [q for q in questions if q.behavior == "article"]
    assert articles
    for q in articles:
        number = re.search(r"Article (\d+)", q.question)[1]
        found = {p.provision_id for p in searcher.lookup_article(number)}
        assert found == set(q.required), q.id


def test_unknown_fields_and_values_are_refused(tmp_path):
    line = question("q-1") | {"typo": 1}
    with pytest.raises(ValueError, match="typo"):
        load_questions(write(tmp_path / "q.jsonl", [line]))
    with pytest.raises(ValueError, match="behavior"):
        load_questions(write(tmp_path / "q.jsonl", [question("q-1", behavior="answers")]))


# Scores


def test_recall():
    assert recall({"a", "b"}, {"b", "c"}) == 0.5


def result(score, outdated=None, questions=("q-1", "q-2")):
    first = {"recall": {"all": {"questions": 2, "recall": 0.1}}, "outdated": {"q-1": ["lc-9"]}}
    last = {"recall": {"all": {"questions": 2, "recall": score}}, "outdated": outdated or {}}
    return {"questions": list(questions), "setups": [first, last]}


def test_check_fails_on_a_drop_over_three_points():
    baseline = result(0.90)
    assert check(result(0.88), baseline) == []
    assert check(result(0.87), baseline) == []  # exactly three points
    assert check(result(0.95), baseline) == []
    [problem] = check(result(0.86), baseline)
    assert "0.86" in problem and "0.90" in problem


def test_check_fails_when_outdated_law_passes_the_filter():
    [problem] = check(result(0.95, {"q-1": ["lc-131"]}), result(0.90))
    assert "q-1" in problem and "lc-131" in problem


def test_check_fails_when_the_questions_changed():
    baseline = result(0.90)
    assert check(result(0.90, questions=("q-2", "q-1")), baseline) == []
    [problem] = check(result(0.90, questions=("q-1", "q-3")), baseline)
    assert "q-2" in problem and "q-3" in problem and "q-1" not in problem


# The command, with a small corpus and no model


def provision(provision_id, text, ended=None):
    return Provision(
        provision_id=provision_id,
        title=provision_id,
        current_number=int(provision_id.removeprefix("lc-")),
        former_number=None,
        text=text,
        effective_from=date(1974, 11, 1),
        effective_to=ended,
        status=Status.REPEALED if ended else Status.IN_FORCE,
        status_source="test",
        status_checked_on=date(2026, 1, 1),
        source_title="test",
        source_url="https://example.org",
        references=(),
    )


LAW = {
    p.provision_id: p
    for p in (
        provision("lc-1", "sick workers"),
        provision("lc-2", "closing shops"),
        provision("lc-3", "old rule on sick workers", ended=date(2020, 1, 1)),
    )
}


class FakeSearcher:
    """Returns `found` for every search, and records the calls."""

    def __init__(self, *found):
        self.found = found
        self.calls = []

    def search(self, queries, day, options):
        self.calls.append((queries, day, options))
        return [Hit(LAW[i], LAW[i].text, "search") for i in self.found]


def question(question_id, **changes):
    return {
        "id": question_id,
        "scenario": question_id,
        "pair": None,
        "type": "single",
        "language": "english",
        "question": f"question {question_id}",
        "event_date": "2025-01-01",
        "behavior": "answer",
        "required": ["lc-1"],
        "basis": {"lc-1": ["sick workers"]},
        "must_include": ["a"],
        "must_not": ["b"],
        "reviewed_by": "test",
    } | changes


def write(path, lines):
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path


REPLY = json.dumps(
    {
        "topic": "dismissal",
        "language": "english",
        "event_date": None,
        "months_of_service": None,
        "english_query": "termination due to disease",
        "missing_facts": [],
        "follow_up_question": None,
    }
)


@pytest.fixture
def run(tmp_path, monkeypatch, fake_groq):
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    fake_groq.content = REPLY
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        fake_groq.status = 200

    def run(*argv, searcher, questions=None):
        return retrieval.main(
            list(argv),
            questions=write(tmp_path / "questions.jsonl", questions or [question("q-1")]),
            baseline=tmp_path / "baseline.json",
            results=tmp_path / "results/retrieval.json",
            cache_dir=tmp_path / "cache",
            http_client=fake_groq.http_client,
            searcher=searcher,
            sleep=sleep,
        )

    run.waits = waits
    run.results = tmp_path / "results/retrieval.json"
    run.baseline = tmp_path / "baseline.json"
    return run


def test_refuses_unreviewed_questions(run, fake_groq, capsys):
    lines = [
        question("q-1"),
        question("q-2", reviewed_by=None),
        question("q-3", required=[], basis={}, behavior="declined", reviewed_by=None),
    ]
    searcher = FakeSearcher("lc-1")
    assert run(searcher=searcher, questions=lines) == 1
    output = capsys.readouterr().out
    assert "q-2" in output and "q-3" in output and "q-1" not in output
    assert fake_groq.calls == 0 and searcher.calls == [] and not run.results.exists()


def test_says_how_many_replies_are_missing_without_a_key(run, fake_groq, monkeypatch, capsys):
    searcher = FakeSearcher("lc-1")
    assert run(searcher=searcher) == 0  # saves the reply for q-1
    monkeypatch.delenv("GROQ_API_KEY")
    searcher.calls.clear()
    capsys.readouterr()
    lines = [question(i) for i in ("q-1", "q-2", "q-3")]
    assert run(searcher=searcher, questions=lines) == 1
    output = capsys.readouterr().out
    assert "2 of 3" in output and "GROQ_API_KEY" in output
    assert len(output.splitlines()) == 1
    assert fake_groq.calls == 1 and searcher.calls == []


def test_an_excerpt_without_the_quote_is_a_miss(tmp_path):
    rules = [" ".join([word] * 150) for word in ("uniform", "holiday", "insurance", "overtime")]
    law = provision("lc-9", "\n".join(rules))
    build_index([law], None, tmp_path / "index")
    searcher = Searcher(tmp_path / "index", None)
    [hit] = searcher.search(["holiday"], date(2025, 1, 1))
    assert "holiday" in hit.excerpt and "overtime" not in hit.excerpt

    def missed(*quotes):
        line = question("q-1", required=["lc-9"], basis={"lc-9": list(quotes)})
        [q] = load_questions(write(tmp_path / "q.jsonl", [line]))
        return retrieval.evaluate(searcher, [q], {"q-1": ["holiday"]})["setups"][-1]["missed"]

    assert missed("holiday holiday") == {}
    assert missed("holiday holiday", "overtime overtime") == {"q-1": ["lc-9"]}


def test_scores_the_four_setups_in_order(run, fake_groq, capsys):
    both = {"required": ["lc-1", "lc-2"], "basis": {"lc-1": ["sick"], "lc-2": ["closing"]}}
    lines = [
        question("q-1", pair="p"),
        question("q-2", pair="p", language="taglish", type="multiple", **both),
        question("q-3", required=[], basis={}, behavior="declined"),
        question("q-4", behavior="article"),
        question("q-5"),
    ]
    searcher = FakeSearcher("lc-1", "lc-3")
    assert run(searcher=searcher, questions=lines) == 0

    # q-3 needs no law, and q-4 is looked up by its number.
    assert fake_groq.calls == 3
    assert searcher.calls[0][0] == ["question q-1", "termination due to disease"]
    assert {day for _, day, _ in searcher.calls} == {date(2025, 1, 1)}
    assert [options for queries, _, options in searcher.calls if "question q-1" in queries] == [
        SearchOptions(vectors=True, keywords=False, date_filter=False, references=False),
        SearchOptions(vectors=True, keywords=True, date_filter=False, references=False),
        SearchOptions(vectors=True, keywords=True, date_filter=True, references=False),
        SearchOptions(vectors=True, keywords=True, date_filter=True, references=True),
    ]

    saved = json.loads(run.results.read_text(encoding="utf-8"))
    assert saved["questions"] == ["q-1", "q-2", "q-5"]
    setups = saved["setups"]
    assert len(setups) == 4
    assert setups[-1]["recall"] == {
        "all": {"questions": 3, "recall": 0.75},  # a share of provisions, not of questions
        "single": {"questions": 2, "recall": 1.0},
        "multiple": {"questions": 1, "recall": 0.5},
        "english": {"questions": 2, "recall": 1.0},
        "taglish": {"questions": 1, "recall": 0.5},
        "paired english": {"questions": 1, "recall": 1.0},
        "paired taglish": {"questions": 1, "recall": 0.5},
    }
    assert setups[-1]["missed"] == {"q-2": ["lc-2"]}
    assert setups[-1]["outdated"] == {i: ["lc-3"] for i in ("q-1", "q-2", "q-5")}

    output = capsys.readouterr().out
    assert re.search(r"^multiple +1 +0\.50 +0\.50 +0\.50 +0\.50$", output, re.MULTILINE)
    assert re.search(r"^paired taglish +1( +0\.50){4}$", output, re.MULTILINE)
    assert re.search(r"^outdated hits +3 +3 +3 +3 +3$", output, re.MULTILINE)
    assert "q-2: lc-2" in output


def test_law_that_ended_after_the_event_is_not_outdated(run):
    line = question("q-1", event_date="2019-12-31")  # lc-3 ended the day after
    assert run(searcher=FakeSearcher("lc-1", "lc-3"), questions=[line]) == 0
    last = json.loads(run.results.read_text(encoding="utf-8"))["setups"][-1]
    assert last["outdated"] == {}


def test_a_follow_up_question_is_read_with_its_reply(run, fake_groq):
    line = question("q-1", type="missing_fact", behavior="follow_up", reply="they were closing")
    assert run(searcher=FakeSearcher("lc-1"), questions=[line]) == 0
    assert "they were closing" in fake_groq.requests[0]["messages"][0]["content"]


def test_check_needs_no_key_once_replies_are_saved(run, fake_groq, monkeypatch, capsys):
    assert run(searcher=FakeSearcher("lc-1")) == 0
    run.results.replace(run.baseline)
    monkeypatch.delenv("GROQ_API_KEY")

    assert run("--check", searcher=FakeSearcher("lc-1")) == 0
    assert fake_groq.calls == 1
    capsys.readouterr()
    assert run("--check", searcher=FakeSearcher("lc-2")) == 1
    assert "0.00" in capsys.readouterr().out
    assert run("--check", searcher=FakeSearcher("lc-1", "lc-3")) == 1
    assert "lc-3" in capsys.readouterr().out
    assert run(searcher=FakeSearcher("lc-1", "lc-3")) == 0  # only --check judges


def test_check_without_a_baseline(run, fake_groq, capsys):
    searcher = FakeSearcher("lc-1")
    assert run("--check", searcher=searcher) == 1
    assert "baseline" in capsys.readouterr().out
    assert fake_groq.calls == 0 and searcher.calls == []


def test_check_fails_when_a_question_was_added(run, capsys):
    assert run(searcher=FakeSearcher("lc-1")) == 0
    run.results.replace(run.baseline)
    capsys.readouterr()
    lines = [question("q-1"), question("q-2")]
    assert run("--check", searcher=FakeSearcher("lc-1"), questions=lines) == 1
    assert "q-2" in capsys.readouterr().out


def test_stops_at_the_first_model_error_with_a_key(run, fake_groq, capsys):
    fake_groq.status = 401
    searcher = FakeSearcher("lc-1")
    assert run(searcher=searcher, questions=[question("q-1"), question("q-2")]) == 1
    output = capsys.readouterr().out
    assert "AuthenticationError 401" in output and "q-1" in output
    assert "GROQ_API_KEY" not in output and "test-key" not in output
    assert fake_groq.calls == 1 and searcher.calls == []


def test_refuses_an_index_without_vectors(run):
    with pytest.raises(SystemExit, match="no vectors"):  # there is no index in the test folder
        run(searcher=None)


def test_waits_out_a_minute_limit(run, fake_groq):
    fake_groq.status, fake_groq.headers = 429, {"retry-after": "7"}
    assert run(searcher=FakeSearcher("lc-1")) == 0
    assert run.waits == [7] and fake_groq.calls == 2


def test_stops_on_a_daily_limit(run, fake_groq, capsys):
    fake_groq.status, fake_groq.headers = 429, {"retry-after": "3600"}
    lines = [question("q-1"), question("q-2")]
    assert run(searcher=FakeSearcher("lc-1"), questions=lines) == 1
    assert run.waits == [] and fake_groq.calls == 1
    assert "daily limit" in capsys.readouterr().out
