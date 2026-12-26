from pathlib import Path

import pytest

from laborlaw.corpus import ENDED, load_corpus
from laborlaw.law import Law, key

CORPUS = load_corpus(Path("data/provisions.json"))
LAW = Law(CORPUS)


def test_every_article_has_its_own_key():
    assert len({key(p) for p in CORPUS}) == len(CORPUS) == 319
    assert all(LAW.get(key(p)) is p for p in CORPUS)


def notes(name):
    return [(text.en, key(linked)) for text, linked in LAW.notes(LAW.get(name))]


def test_old_number_that_now_means_something_else_is_explained():
    first = "Article 282 is a different article now: Assistance by the Department of Labor."
    assert notes("297")[0] == (first, "282")


def test_article_whose_number_used_to_mean_another_says_so():
    note = (
        "If your papers are from before 2015, their Article 282 is now Article 297: "
        "Termination by Employer."
    )
    assert (note, "297") in notes("282")


def test_article_whose_number_used_to_mean_a_repealed_one_says_so():
    note = (
        "If your papers are from before 2015, their Article 130 is a different article that is no "
        f"longer in force: {LAW.get('old-130').title}."
    )
    assert (note, "old-130") in notes("130")


def test_old_number_inside_the_text_is_translated():
    assert notes("292")[-1] == ("The Article 283 mentioned here is now Article 298.", "298")


@pytest.mark.parametrize(
    ("name", "old_and_new"),
    [
        ("258", ["263 278", "264 279"]),
        ("266", ["218 225", "264 279"]),
        ("133", ["288 303", "289 304"]),
        ("238", ["253 264", "253-A 265", "256 268"]),
        ("128", ["217 224"]),  # 129 is a number of today
        ("310", []),
        # Its 289 and 290 were already renumbered once, so they mean 303 and 304, not 304 and 305.
        ("41", []),
    ],
)
def test_every_old_number_in_a_list_is_translated(name, old_and_new):
    shown = [text.en for text, _ in LAW.mentions(LAW.get(name))]
    pairs = [pair.split() for pair in old_and_new]
    assert shown == [f"The Article {o} mentioned here is now Article {n}." for o, n in pairs]


def test_every_note_that_leads_to_an_ended_article_says_so():
    ended = 0
    for provision in CORPUS:
        for text, linked in LAW.notes(provision):
            says_so = "no longer in force" in text.en and "wala na" in text.fil.casefold()
            assert says_so == (linked.status in ENDED), (key(provision), text)
            ended += says_so
    assert ended > 2


def test_number_in_the_text_that_is_already_new_gets_no_note():
    assert "34" in LAW.get("38").text and "39" in LAW.get("38").text
    assert not [text for text, _ in notes("38") if "mentioned here" in text]


def test_old_numbers_inside_the_law_are_found_in_21_places():
    # Counted by hand from the data on 2026-12-27.
    found = [text for p in CORPUS for text, _ in LAW.notes(p) if "mentioned here" in text.en]
    assert len(found) == 21


def test_neighbors_are_the_five_before_and_after():
    assert [key(p) for p in LAW.neighbors(LAW.get("297"))] == [str(n) for n in range(292, 303)]


def test_neighbors_stop_at_the_ends_of_the_code():
    assert [key(p) for p in LAW.neighbors(LAW.get("1"))] == ["1", "2", "3", "4", "5", "6"]
    last = max(p.current_number for p in CORPUS if p.current_number)
    assert key(LAW.neighbors(LAW.get(str(last)))[-1]) == str(last)
    assert LAW.neighbors(LAW.get("old-130")) == []


@pytest.mark.parametrize("wrong", ["", "0", "9999", "lc-297", "old-297", "297 ", "²97"])
def test_unknown_key_has_no_article(wrong):
    assert LAW.get(wrong) is None
