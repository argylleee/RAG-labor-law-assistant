"""Finds the provisions that answer a query, as the law stood on one day."""

import json
import math
import re
import shutil
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import numpy as np

from laborlaw.corpus import Provision, load_corpus

if TYPE_CHECKING:  # importing it loads onnxruntime, which keyword search does not need
    from laborlaw.embed import Embedder

CHUNK_TOKENS = 400
TOP_CHUNKS = 20  # per query and method
RRF_K = 60


@dataclass(frozen=True)
class SearchOptions:
    vectors: bool = True
    keywords: bool = True
    date_filter: bool = True
    references: bool = True


@dataclass(frozen=True)
class Hit:
    provision: Provision
    excerpt: str  # whole text, or matching paragraphs when long
    via: Literal["search", "reference"]


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 3.5)


# A paragraph that opens like this only limits the one before it. "Unless", "Subject to" and
# "Notwithstanding" open full rules in this corpus.
DEPENDENT = re.compile(
    r'[ "“(\[]*(?:Provided|Except|The foregoing|[^.,;:]{0,40}?\bthe preceding paragraph)\b',
    re.IGNORECASE,
)
MARKER = re.compile(r'[ "“\[]*(?:(?P<letter>\(?[a-z]{1,2}\))|(?P<number>\(?\d+[.)]))')
GAP = "[...]"


def _units(text: str) -> list[str]:
    """Paragraphs, with each dependent one kept together with the rule before it."""
    units: list[str] = []
    for paragraph in filter(str.strip, text.split("\n")):
        if units and DEPENDENT.match(paragraph):
            units[-1] += "\n" + paragraph
        else:
            units.append(paragraph)
    return units


def _lead_ins(units: list[str]) -> list[int | None]:
    """For each unit, the position of the sentence that opens its list, if it is in one."""
    matches = [MARKER.match(unit) for unit in units]
    kinds = [match.lastgroup if match else None for match in matches]
    opened: dict[str | None, int] = {}  # kind of the first item to the nearest lead-in
    lead_ins = []
    for i, unit in enumerate(units):
        lead_ins.append(opened.get(kinds[i]))
        if unit.rstrip().endswith(":") and i + 1 < len(units):
            opened[kinds[i + 1]] = i
    return lead_ins


def _with_lead_ins(units: list[str], positions: Iterable[int]) -> set[int]:
    lead_ins = _lead_ins(units)
    found: set[int] = set()
    for position in positions:
        while position is not None and position not in found:
            found.add(position)
            position = lead_ins[position]
    return found


def _render(units: list[str], positions: set[int]) -> str:
    """The units at these positions, with a mark wherever text is left out."""
    lines, last = [], -1
    for i in sorted(positions):
        if i != last + 1:
            lines.append(GAP)
        lines.append(units[i])
        last = i
    if last != len(units) - 1:
        lines.append(GAP)
    return "\n".join(lines)


def _chunks(provision: Provision) -> list[range]:
    """Runs of units up to CHUNK_TOKENS with the title. A longer unit is a chunk of its own."""
    units = _units(provision.text)
    chunks: list[range] = []
    for i in range(len(units)):
        if chunks:
            joined = "\n".join([provision.title, *units[chunks[-1].start : i + 1]])
            if estimate_tokens(joined) <= CHUNK_TOKENS:
                chunks[-1] = range(chunks[-1].start, i + 1)
                continue
        chunks.append(range(i, i + 1))
    return chunks


def _indexed_texts(provision: Provision) -> list[str]:
    units = _units(provision.text)
    return [
        "\n".join([provision.title, *units[chunk.start : chunk.stop]])
        for chunk in _chunks(provision)
    ]


def _fts_table(db: sqlite3.Connection, texts: list[str]) -> None:
    db.execute("CREATE VIRTUAL TABLE chunks USING fts5(text, tokenize='porter unicode61')")
    db.executemany("INSERT INTO chunks(rowid, text) VALUES (?, ?)", enumerate(texts))


def _fts_rank(db: sqlite3.Connection, query: str) -> list[int]:
    # Only quoted words reach MATCH, so nothing in a question is read as search syntax.
    match = " OR ".join(f'"{word}"' for word in re.findall(r"\w+", query))
    if not match:
        return []
    sql = "SELECT rowid FROM chunks WHERE chunks MATCH ? ORDER BY rank"
    return [row for (row,) in db.execute(sql, (match,))]


def _ranked(units: list[str], queries: list[str]) -> list[int]:
    """Positions of the units, best keyword match first, then the rest in their own order."""
    with closing(sqlite3.connect(":memory:")) as db:
        _fts_table(db, units)
        matched = _fts_rank(db, " ".join(queries))
    return list(dict.fromkeys([*matched, *range(len(units))]))


def _cut(units: list[str], order: list[int], limit: int) -> str:
    """The best units that fit in `limit` tokens with their lead-ins. Empty if none fits."""
    chosen: set[int] = set()
    for i in order:
        trial = _with_lead_ins(units, [*chosen, i])
        if estimate_tokens(_render(units, trial)) <= limit:
            chosen = trial
    return _render(units, chosen) if chosen else ""


def build_index(corpus: list[Provision], embedder: Embedder | None, out: Path) -> None:
    """Writes the index to `out`, replacing an older one only after the new one is complete."""
    if out.exists() and any(out.iterdir()) and not (out / "chunks.db").exists():
        raise FileExistsError(f"{out} holds something else than an index")
    new, old = out.with_name(out.name + ".new"), out.with_name(out.name + ".old")
    for leftover in (new, old):
        shutil.rmtree(leftover, ignore_errors=True)
    new.mkdir(parents=True)
    try:
        # A copy of the provisions, so that the index cannot be read against another corpus.
        entries = [asdict(p) for p in corpus]
        (new / "provisions.json").write_text(json.dumps(entries, default=str), encoding="utf-8")
        texts = [text for p in corpus for text in _indexed_texts(p)]
        with closing(sqlite3.connect(new / "chunks.db")) as db, db:
            _fts_table(db, texts)
        if embedder:
            np.save(new / "vectors.npy", embedder.embed_passages(texts))
        if out.exists():
            out.rename(old)
        new.rename(out)
    finally:
        shutil.rmtree(new, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)


class Searcher:
    """Read-only after it is made, and opens its own database connection for each call."""

    def __init__(self, index_dir: Path, embedder: Embedder | None):
        self._embedder = embedder
        self._corpus = load_corpus(index_dir / "provisions.json")
        self.checked_on = min(p.status_checked_on for p in self._corpus)
        self._db_uri = (index_dir / "chunks.db").resolve().as_uri() + "?mode=ro"
        # (position of the provision in the corpus, its units), in the order of the database rows
        self._chunks = [(i, chunk) for i, p in enumerate(self._corpus) for chunk in _chunks(p)]
        self._by_id: dict[str, list[int]] = {}
        for i, p in enumerate(self._corpus):
            self._by_id.setdefault(p.provision_id, []).append(i)
        path = index_dir / "vectors.npy"
        self._vectors = np.load(path) if path.exists() else None
        with closing(sqlite3.connect(self._db_uri, uri=True)) as db:
            rows = db.execute("SELECT count(*) FROM chunks").fetchone()[0]
        vectors = rows if self._vectors is None else len(self._vectors)
        if not rows == vectors == len(self._chunks):
            raise ValueError(
                f"{index_dir}: {len(self._chunks)} chunks, {rows} rows and {vectors} vectors "
                "do not match, rebuild the index"
            )

    def search(
        self,
        queries: list[str],
        day: date,
        options: SearchOptions = SearchOptions(),
        token_budget: int = 3000,
    ) -> list[Hit]:
        if not (options.vectors or options.keywords):
            raise ValueError("search needs vectors or keywords")
        use_vectors = options.vectors and self._embedder is not None and self._vectors is not None
        allowed = [not options.date_filter or p.in_force_on(day) for p in self._corpus]
        # A query without a letter or a digit asks nothing, but still has a vector.
        queries = [query for query in queries if any(c.isalnum() for c in query)]

        rankings: list[list[int]] = []
        if options.keywords or not use_vectors:
            with closing(sqlite3.connect(self._db_uri, uri=True)) as db:
                rankings += [_fts_rank(db, query) for query in queries]
        if use_vectors and queries:
            rankings += self._vector_rankings(queries)

        scores: dict[int, float] = {}
        matched: dict[int, set[int]] = {}  # provision to its best chunk in each ranking
        for ranking in rankings:
            top = [c for c in ranking if allowed[self._chunks[c][0]]][:TOP_CHUNKS]
            seen = set()
            for rank, chunk in enumerate(top, 1):
                scores[chunk] = scores.get(chunk, 0) + 1 / (RRF_K + rank)
                if (i := self._chunks[chunk][0]) not in seen:
                    seen.add(i)
                    matched.setdefault(i, set()).add(chunk)
        best: dict[int, float] = {}
        for chunk, score in scores.items():
            i = self._chunks[chunk][0]
            best[i] = max(best.get(i, 0), score)

        def matched_units(i: int) -> set[int]:
            return {u for c in matched.get(i, ()) for u in self._chunks[c][1]}

        def excerpt(i: int) -> str:
            text = self._corpus[i].text
            if estimate_tokens(text) <= CHUNK_TOKENS:
                return text
            units = _units(text)
            if i in matched:
                return _render(units, _with_lead_ins(units, matched_units(i)))
            order = _ranked(units, queries)  # a long reference that the search did not match
            return _cut(units, order, CHUNK_TOKENS) or _render(
                units, _with_lead_ins(units, order[:1])
            )

        def referenced(hits: list[int]) -> list[int]:
            if not options.references:
                return []
            found = [
                j for i in hits for ref in self._corpus[i].references for j in self._by_id[ref]
            ]
            return [j for j in dict.fromkeys(found) if allowed[j] and j not in hits]

        chosen: dict[int, str] = {}
        oversize: tuple[int, str] | None = None
        used = 0
        for i in sorted(best, key=best.get, reverse=True):
            text = excerpt(i)
            # Up to a third of the budget is held for the references of what is chosen.
            # The best hit is not held back by it.
            reserve = 0
            if chosen:
                refs = referenced([*chosen, i])
                reserve = min(token_budget // 3, sum(estimate_tokens(excerpt(j)) for j in refs))
            room = token_budget - reserve - used
            if estimate_tokens(text) > room:
                if chosen:
                    continue
                # The best hit is cut down to fit instead of being left out. What the search
                # matched comes first, since the keyword order knows nothing of vector matches.
                units = _units(self._corpus[i].text)
                preferred = matched_units(i)
                order = sorted(_ranked(units, queries), key=lambda u: u not in preferred)
                text = _cut(units, order, room)
                if not text:
                    oversize = oversize or (i, _render(units, _with_lead_ins(units, order[:1])))
                    continue
            chosen[i] = text
            used += estimate_tokens(text)
        if not chosen and oversize:
            # Over budget: a paragraph is never split, and nothing else fits.
            chosen = dict([oversize])
            used = estimate_tokens(oversize[1])

        hits = [Hit(self._corpus[i], text, "search") for i, text in chosen.items()]
        for j in referenced(list(chosen)):
            text = excerpt(j)
            if used + estimate_tokens(text) <= token_budget:
                via = "search" if j in matched else "reference"  # skipped above for size
                hits.append(Hit(self._corpus[j], text, via))
                used += estimate_tokens(text)
        return hits

    def _vector_rankings(self, queries: list[str]) -> list[list[int]]:
        vectors = self._embedder.embed_queries(queries)
        if vectors.shape[1] != self._vectors.shape[1]:
            raise ValueError("the index was built with another model, rebuild the index")
        return [np.argsort(-(self._vectors @ vector), kind="stable").tolist() for vector in vectors]

    def lookup_article(self, number: str) -> list[Provision]:
        """Provisions with this number now, then those that had it before the renumbering."""
        number = number.strip().upper()
        current = [p for p in self._corpus if str(p.current_number) == number]
        former = [p for p in self._corpus if p.former_number == number and p not in current]
        return current + former
