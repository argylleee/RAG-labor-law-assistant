import json
import re
from pathlib import Path

import pytest
from pypdf import PdfReader

from laborlaw.dole_pdf import (
    RawArticle,
    apply_corrections,
    body_text,
    build_vocabulary,
    page_fragments,
    repair_words,
    split_articles,
    suspect_splits,
)

DOLE_PDF = Path("downloads/labor-code-2022.pdf")
LAWPHIL = Path("downloads/lawphil_pd442.html")

SAMPLE = """Title I – TERMINATION OF EMPLOYMENT
ART. 29 6. [ 281] Probationary Employment. – Probationary employment shall not
exceed six (6) months, unless a lo nger period applies.
ART. 306. [291] Money Claims . – All money claims shall be filed within
three (3) years."""


def test_split_articles():
    a, b = split_articles(SAMPLE)
    assert (a.number, a.former_number, a.title) == (296, "281", "Probationary Employment")
    assert a.text.startswith("Probationary employment shall not exceed six (6) months")
    assert (b.number, b.former_number, b.title) == (306, "291", "Money Claims")


def test_split_articles_keeps_paragraphs_and_drops_headings():
    first, second = split_articles(
        "ART. 1. Causes. – Any of the following\n"
        "causes of labor-\n"
        "saving:\n"
        "(a) Misconduct within\n"
        "(6) months; and\n"
        "(b) Neglect.\n"
        "\n"
        "A second paragraph.\n"
        "Chapter II – REGULATION OF RECRUITMENT AND PLACEMENT\n"
        "ACTIVITIES\n"
        "ART. 2. [245-A] Last. – Text.\n"
        "\n"
        "Done in the City of Manila, this 1st day of May."
    )
    assert first.text == (
        "Any of the following causes of labor-saving:\n"
        "(a) Misconduct within (6) months; and\n"
        "(b) Neglect.\n"
        "A second paragraph."
    )
    assert (second.former_number, second.text) == ("245-A", "Text.")


def test_repair_words():
    vocab = {"longer", "an", "employee", "labor", "saving", "a", "period"}
    assert repair_words("a lo nger period", vocab) == "a longer period"
    assert repair_words("an employee", vocab) == "an employee"
    assert repair_words("labor -saving", vocab) == "labor-saving"


def test_repair_words_leaves_list_markers_alone():
    assert repair_words("(b) ut", {"but"}) == "(b) ut"
    assert repair_words("b ut", {"but"}) == "but"


def test_suspect_splits_reports_what_repair_missed():
    assert suspect_splits("a lo nger period", {"longer", "a", "period"}) == ["lo nger"]


@pytest.mark.parametrize("field", ["text", "title"])
def test_apply_corrections(field):
    article = RawArticle(1, None, "a b", "a b")
    entry = {"article": 1, "find": "a b", "replace": "ab", "field": field}
    [fixed] = apply_corrections([article], [entry])
    assert getattr(fixed, field) == "ab"


@pytest.mark.parametrize(("number", "find"), [(1, "missing"), (1, "a"), (2, "b")])
def test_correction_must_match_exactly_once(number, find):
    entry = {"article": number, "find": find, "replace": ""}
    with pytest.raises(ValueError):
        apply_corrections([RawArticle(1, None, "t", "a a b")], [entry])


@pytest.fixture(scope="session")
def pdf_text():
    if not DOLE_PDF.exists():
        pytest.skip("PDF is not in the repo")
    return body_text(DOLE_PDF)


def test_real_pdf(pdf_text):
    split = split_articles(pdf_text)
    arts = {a.number: a for a in split}
    assert len(split) == 317
    assert sorted(arts) == list(range(1, 318))
    assert (arts[297].former_number, arts[298].former_number) == ("282", "283")
    assert arts[256].former_number == "245-A"
    assert arts[130].title == "Facilities for Women"
    assert not re.search(r"Article 223\d", " ".join(a.text for a in arts.values()))
    assert all(a.title and a.text for a in split)
    headings = r"ART\. ?\d|\b(Book|Title|Chapter) [\w-]+ – [A-Z]{3}|Done in the City"
    assert not [a.number for a in split if re.search(headings, a.text)]
    assert len(arts[297].text.split("\n")) == 6  # the lead-in and causes (a) to (e)


def test_real_pdf_keeps_the_small_word_in_article_110(pdf_text):
    [article] = [a for a in split_articles(pdf_text) if a.number == 110]
    assert "Such unpaid wages and monetary claims shall be paid in full" in article.text


def test_real_pdf_drops_no_word_from_a_line_of_law(pdf_text):
    lost = []
    for number, page in enumerate(PdfReader(DOLE_PDF).pages, 1):
        kept, dropped = page_fragments(page)
        lost += [
            (number, text)
            for y, _, text in dropped
            # 5pt is wider than body_text's 3, so a raised or lowered word is still seen.
            if re.search("[A-Za-z]", text)
            and any(abs(y - other) <= 5 and line.strip() for other, _, line in kept)
        ]
    assert not lost


def test_real_pdf_has_no_split_words(pdf_text):
    if not LAWPHIL.exists():
        pytest.skip("Lawphil page is not in the repo")
    vocabulary = build_vocabulary(LAWPHIL)
    corrections = json.loads(Path("data/corrections.json").read_text(encoding="utf-8"))
    articles = apply_corrections(split_articles(pdf_text), corrections)
    for a in articles:
        assert not suspect_splits(f"{a.title}\n{a.text}", vocabulary), a.number
        assert repair_words(a.text, vocabulary) == a.text, a.number
