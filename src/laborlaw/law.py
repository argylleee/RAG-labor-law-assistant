"""The articles as pages: their addresses and how they lead to each other."""

import re
from collections.abc import Iterator, Sequence

from laborlaw import texts
from laborlaw.corpus import ENDED, Provision
from laborlaw.texts import Text

NEIGHBORS = 5
NUMBER = r"\d+(?:-[A-Z])?"
# One number or a list of them: "Articles 253, 253-A and 256".
CITED = re.compile(rf"\bArticles? ({NUMBER}(?:(?:, and |, | and | or ){NUMBER})*)")


def key(provision: Provision) -> str:
    """How an address names an article: "297", or "old-130" without a number of today."""
    return provision.provision_id.removeprefix("lc-")


class Law:
    def __init__(self, corpus: Sequence[Provision]) -> None:
        self.articles = tuple(corpus)  # in number order, those without a number of today last
        self._by_key = {key(provision): provision for provision in corpus}
        self._by_former = {p.former_number: p for p in corpus if p.former_number}
        self._numbered = [p for p in corpus if p.current_number is not None]

    def get(self, name: str) -> Provision | None:
        return self._by_key.get(name)

    def neighbors(self, provision: Provision) -> list[Provision]:
        """The article with those just before and after it. Empty without a number of today."""
        if provision.current_number is None:
            return []
        at = self._numbered.index(provision)
        return self._numbered[max(0, at - NEIGHBORS) : at + NEIGHBORS + 1]

    def notes(self, provision: Provision) -> list[tuple[Text, Provision]]:
        """What the 2015 renumbering changed around this article, each with the article meant."""
        return [*self._own_numbers(provision), *self.mentions(provision)]

    def mentions(self, provision: Provision) -> list[tuple[Text, Provision]]:
        """The numbers of today for the old numbers inside the text."""
        cited = [self._by_key[name.removeprefix("lc-")] for name in provision.references]
        numbers = []
        for found in CITED.findall(provision.text):
            named = re.findall(NUMBER, found)
            # A list with a number that fits no link was renumbered some other way: say nothing.
            if all(
                any(n in (p.former_number, str(p.current_number)) for p in cited) for n in named
            ):
                numbers += named
        notes = []
        for mentioned in dict.fromkeys(numbers):
            # The text can also use a number of today, which needs no note.
            if any(str(p.current_number) == mentioned for p in cited):
                continue
            for p in cited:
                if p.former_number == mentioned and p.current_number:
                    note = texts.OLD_NUMBER_IN_TEXT.format(old=mentioned, new=p.current_number)
                    notes.append((_with_status(note, p), p))
        return notes

    def _own_numbers(self, provision: Provision) -> Iterator[tuple[Text, Provision]]:
        old, number = provision.former_number, provision.current_number
        if old and (now := self.get(old)):
            yield _with_status(texts.OLD_NUMBER_REUSED.format(old=old, title=now.title), now), now
        if number and (before := self._by_former.get(str(number))):
            if before.current_number:
                note = texts.OWN_NUMBER_REUSED.format(
                    n=number, new=before.current_number, title=before.title
                )
                yield _with_status(note, before), before
            else:
                yield texts.OWN_NUMBER_ENDED.format(n=number, title=before.title), before


def _with_status(note: Text, linked: Provision) -> Text:
    return texts.join(note, texts.LINKED_ENDED) if linked.status in ENDED else note
