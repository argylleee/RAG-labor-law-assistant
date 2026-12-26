from pathlib import Path

import pytest

from laborlaw.corpus import load_corpus
from laborlaw.law import Law, key

CORPUS = load_corpus(Path("data/provisions.json"))
LAW = Law(CORPUS)


def test_every_article_has_its_own_key():
    assert len({key(p) for p in CORPUS}) == len(CORPUS) == 319
    assert all(LAW.get(key(p)) is p for p in CORPUS)


@pytest.mark.parametrize("wrong", ["", "0", "9999", "lc-297", "old-297", "297 ", "²97"])
def test_unknown_key_has_no_article(wrong):
    assert LAW.get(wrong) is None
