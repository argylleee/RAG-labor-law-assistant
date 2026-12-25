import hashlib
import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest

from laborlaw.corpus import CorpusError, Provision, Status, load_corpus
from laborlaw.dole_pdf import RawArticle

ROOT = Path(__file__).parents[1]
CORPUS = ROOT / "data/provisions.json"
spec = importlib.util.spec_from_file_location("ingest", ROOT / "scripts/ingest.py")
ingest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ingest)

ENTRY = {
    "provision_id": "lc-1",
    "title": "Title",
    "current_number": 1,
    "former_number": None,
    "text": "Text.",
    "effective_from": "1974-11-01",
    "effective_to": None,
    "status": "in_force",
    "status_source": "source",
    "status_checked_on": "2026-09-04",
    "source_title": "title",
    "source_url": "https://example.com",
    "references": [],
}


def provision(**changes) -> Provision:
    fields = ENTRY | {
        "effective_from": date(1974, 11, 1),
        "status_checked_on": date(2026, 9, 4),
        "status": Status.IN_FORCE,
        "references": (),
    }
    return Provision(**fields | changes)


def write_corpus_with(tmp_path: Path, problem: str) -> Path:
    second = ENTRY | {"provision_id": "lc-2", "current_number": 2}
    bad = {
        "duplicate_current_number": {"current_number": 1},
        "overlapping_versions": {"provision_id": "lc-1", "current_number": 1},
        "unknown_reference": {"references": ["lc-999"]},
        "empty_text": {"text": " "},
        "repealed_without_end_date": {"status": "repealed"},
        "missing_field": {},
        "bad_date": {"effective_from": "yesterday"},
    }[problem]
    second |= bad
    if problem == "missing_field":
        del second["title"]
    path = tmp_path / "provisions.json"
    path.write_text(json.dumps([ENTRY, second]), encoding="utf-8")
    return path


def test_end_date_is_the_first_day_it_no_longer_applies():
    p = provision(effective_from=date(2020, 1, 1), effective_to=date(2026, 9, 26))
    assert p.in_force_on(date(2026, 9, 25))
    assert not p.in_force_on(date(2026, 9, 26))


def test_not_in_force_before_it_starts():
    assert not provision().in_force_on(date(1974, 10, 31))


def test_suspended_is_never_in_force():
    assert not provision(status=Status.SUSPENDED).in_force_on(date(2026, 8, 1))


@pytest.mark.parametrize(
    ("changes", "label"),
    [
        ({}, "Labor Code, Article 1"),
        ({"former_number": "245-A"}, "Labor Code, Article 1 (formerly 245-A)"),
        ({"status": Status.REPEALED}, "Labor Code, Article 1 (repealed)"),
        (
            {"status": Status.REPEALED, "former_number": "3"},
            "Labor Code, Article 1 (formerly 3, repealed)",
        ),
        (
            {"status": Status.REPEALED, "current_number": None, "former_number": "130"},
            "Labor Code, former Article 130 (repealed)",
        ),
    ],
)
def test_label(changes, label):
    assert provision(**changes).label() == label


@pytest.mark.parametrize(
    "problem",
    [
        "duplicate_current_number",
        "overlapping_versions",
        "unknown_reference",
        "empty_text",
        "repealed_without_end_date",
        "missing_field",
        "bad_date",
    ],
)
def test_bad_corpus_is_rejected(tmp_path, problem):
    with pytest.raises(CorpusError):
        load_corpus(write_corpus_with(tmp_path, problem))


@pytest.fixture(scope="module")
def corpus():
    return {p.provision_id: p for p in load_corpus(CORPUS)}


def test_real_corpus(corpus):
    assert "lc-298" in corpus["lc-292"].references  # the text says "Article 283"
    assert not corpus["lc-old-130"].in_force_on(date(2022, 1, 1))
    assert corpus["lc-297"].label() == "Labor Code, Article 297 (formerly 282)"
    assert len(corpus) == 319


@pytest.mark.parametrize("number", [57, 77])
def test_apprentice_and_learner_articles_end_with_ra_12063(corpus, number):
    p = corpus[f"lc-{number}"]
    assert p.in_force_on(date(2023, 6, 1))
    assert not p.in_force_on(date(2025, 6, 1))
    assert p.label() == f"Labor Code, Article {number} (repealed)"
    assert corpus["lc-78"].in_force_on(date(2025, 6, 1))


def test_househelper_articles_are_repealed(corpus):
    repealed = [n for n in range(138, 152) if not corpus[f"lc-{n}"].in_force_on(date(2022, 1, 1))]
    assert repealed == list(range(139, 151))


def test_partly_repealed_article_stays_in_force(corpus):
    assert corpus["lc-210"].in_force_on(date(2026, 1, 1))
    assert "RA 12214" in corpus["lc-210"].status_source
    assert "RA 12214" not in corpus["lc-204"].status_source


def test_hash_mismatch_stops_ingest(tmp_path):
    (tmp_path / "source").write_bytes(b"changed")
    source = {"file": "source", "sha256": hashlib.sha256(b"original").hexdigest()}
    with pytest.raises(CorpusError, match="SHA-256"):
        ingest.checked_file(tmp_path, source)


def test_citations():
    text = "Under Articles 253, 253-A and 256, and Article 34 of this Code. See Article 34."
    assert ingest.citations(text) == ["Articles 253, 253-A and 256", "Article 34"]


ARTICLES = [RawArticle(1, None, "One", "See Article 2."), RawArticle(2, None, "Two", "Text.")]
DECISION = {"article": 1, "cites": "Article 2", "resolves_to": ["lc-2"], "evidence": "Subject."}


def test_references_are_resolved(capsys):
    assert ingest.resolve_references(ARTICLES, [DECISION]) == {1: ["lc-2"]}
    assert "as current number: 2 Two" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("decisions", "message"),
    [
        ([], "no decision"),
        ([DECISION, DECISION | {"cites": "Article 9"}], "matches no citation"),
        ([DECISION, DECISION], "two decisions"),
    ],
)
def test_reference_decisions_must_match_citations(decisions, message):
    with pytest.raises(CorpusError, match=message):
        ingest.resolve_references(ARTICLES, decisions)


@pytest.mark.parametrize("entries", [[{"articles": [9]}], [{"articles": [1]}, {"articles": [1]}]])
def test_amendments_must_name_each_article_once(entries):
    with pytest.raises(CorpusError):
        ingest.by_article(entries, {1, 2})


def test_ingest_reproduces_the_committed_file(request):
    if not (ROOT / "downloads/lawphil_pd442.html").exists():
        pytest.skip("Lawphil page is not in the repo")
    built = ingest.build(ROOT, body=request.getfixturevalue("pdf_text"))
    assert built.encode() == CORPUS.read_bytes()
