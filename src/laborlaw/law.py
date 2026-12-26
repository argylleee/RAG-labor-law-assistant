"""The articles as pages: their addresses and how they lead to each other."""

from collections.abc import Sequence

from laborlaw.corpus import Provision


def key(provision: Provision) -> str:
    """How an address names an article: "297", or "old-130" without a number of today."""
    return provision.provision_id.removeprefix("lc-")


class Law:
    def __init__(self, corpus: Sequence[Provision]) -> None:
        self.articles = tuple(corpus)  # in number order, those without a number of today last
        self._by_key = {key(provision): provision for provision in corpus}

    def get(self, name: str) -> Provision | None:
        return self._by_key.get(name)
