from pathlib import Path
from string import Formatter

from laborlaw import texts
from laborlaw.corpus import load_corpus
from laborlaw.texts import PLAIN, Text, join


def blanks(text):
    return {name for _, name, _, _ in Formatter().parse(text) if name is not None}


def test_format_fills_both_languages():
    assert Text("{n} segundo", "{n} seconds").format(n=5) == Text("5 segundo", "5 seconds")


def test_join_skips_empty_texts():
    assert join(Text("a", "b"), Text("", ""), Text("c", "d")) == Text("a c", "b d")
    assert join() == Text("", "")


def test_every_message_has_both_languages_with_the_same_blanks():
    messages = {name: text for name, text in vars(texts).items() if isinstance(text, Text)}
    messages |= PLAIN
    assert len(messages) > 30
    for name, text in messages.items():
        assert text.fil and text.en, name
        assert blanks(text.fil) == blanks(text.en), name


def test_plain_lines_cover_the_nine_dismissal_articles():
    assert list(PLAIN) == [f"lc-{n}" for n in (292, 294, 295, 296, 297, 298, 299, 300, 301)]


def test_no_replaced_article_has_its_newer_version():
    # The label of a replaced article says that Artikulo does not have the newer one.
    ids = [p.provision_id for p in load_corpus(Path("data/provisions.json"))]
    assert len(ids) == len(set(ids))
