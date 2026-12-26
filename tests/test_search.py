import re
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from laborlaw.corpus import Provision, Status, load_corpus
from laborlaw.search import (
    Searcher,
    SearchOptions,
    _lead_ins,
    _units,
    _with_lead_ins,
    build_index,
    estimate_tokens,
)
from laborlaw.settings import MODEL_DIR

DAY = date(2025, 1, 1)
KEYWORDS_ONLY = SearchOptions(vectors=False)


def provision(provision_id, title, text, number=None, former=None, references=(), ended=None):
    return Provision(
        provision_id=provision_id,
        title=title,
        current_number=number,
        former_number=former,
        text=text,
        effective_from=date(1974, 11, 1),
        effective_to=ended,
        status=Status.REPEALED if ended else Status.IN_FORCE,
        status_source="test",
        status_checked_on=DAY,
        source_title="test",
        source_url="https://example.org",
        references=references,
    )


class FakeEmbedder:
    """Counts words into a few buckets, so that texts with shared words are close."""

    def __init__(self, size=64):
        self.size = size

    def embed_queries(self, texts):
        return self.embed_passages(texts)

    def embed_passages(self, texts):
        vectors = np.zeros((len(texts), self.size), dtype=np.float32)
        for row, text in zip(vectors, texts, strict=True):
            for word in re.findall(r"\w+", text.lower()):
                row[zlib.crc32(word.encode()) % self.size] += 1
            row /= np.linalg.norm(row) or 1
        return vectors


def filler(topic, count=60):
    return " ".join([topic] * count)


LONG = "\n".join(
    [
        filler("apprenticeship"),
        filler("holiday"),
        "The floating status of an employee shall not exceed six months.",
        "Provided, That the employer reports it.",
        filler("cooperative"),
        filler("insurance"),
        "Except in cases of war.",
        filler("uniform"),
    ]
)


@pytest.fixture(scope="module")
def corpus():
    return [
        provision(
            "lc-old-130",
            "Nightwork prohibition",
            "No woman shall be employed in night work.",
            former="130",
            ended=date(2011, 6, 21),
        ),
        provision(
            "lc-298",
            "Closure and Redundancy",
            "Redundancy and retrenchment. Separation pay equals one month salary per year.",
            number=298,
            former="283",
        ),
        provision(
            "lc-299",
            "Due process",
            "An employer shall give written notice stating the causes for termination.",
            number=299,
            references=("lc-298", "lc-old-130"),
        ),
        provision(
            "lc-300",
            "Termination by employee",
            "An employee may end the relationship. Termination needs one month of notice.",
            number=300,
            former="285",
        ),
        provision("lc-301", "Suspension of operations", LONG, number=301),
    ]


@pytest.fixture(scope="module")
def index(corpus, tmp_path_factory):
    out = tmp_path_factory.mktemp("index") / "index"
    build_index(corpus, FakeEmbedder(), out)
    return out


@pytest.fixture(scope="module")
def searcher(index):
    return Searcher(index, FakeEmbedder())


@pytest.fixture(scope="session")
def real_searcher(tmp_path_factory):
    out = tmp_path_factory.mktemp("real") / "index"
    build_index(load_corpus(Path(__file__).parents[1] / "data/provisions.json"), None, out)
    return Searcher(out, None)


def test_checked_on_is_the_oldest_check(index, corpus):
    assert Searcher(index, None).checked_on == min(p.status_checked_on for p in corpus)


def ids(hits):
    return [h.provision.provision_id for h in hits]


def tokens(hits):
    return sum(estimate_tokens(h.excerpt) for h in hits)


def test_estimate_tokens():
    assert [estimate_tokens(t) for t in ("", "a", "a" * 7, "a" * 8)] == [0, 1, 2, 3]


def test_outdated_law_is_filtered_out(searcher):
    assert "lc-old-130" not in ids(searcher.search(["night work of women"], date(2022, 6, 1)))


def test_outdated_law_can_be_found_without_the_filter(searcher):
    hits = searcher.search(
        ["night work of women"], date(2022, 6, 1), SearchOptions(date_filter=False)
    )
    assert "lc-old-130" in ids(hits)


def test_reference_is_added_one_step_away(searcher):
    hits = searcher.search(
        ["written notice stating the causes for termination"], DAY, KEYWORDS_ONLY
    )
    assert [h.via for h in hits if h.provision.provision_id == "lc-298"] == ["reference"]


def test_reference_follows_the_date_filter(searcher):
    query = ["written notice stating the causes"]
    assert "lc-old-130" not in ids(searcher.search(query, DAY, KEYWORDS_ONLY))
    unfiltered = SearchOptions(vectors=False, date_filter=False)
    assert "lc-old-130" in ids(searcher.search(query, DAY, unfiltered))


def test_reference_that_is_also_a_hit_appears_once(searcher):
    hits = searcher.search(["written notice", "redundancy"], DAY, KEYWORDS_ONLY)
    assert [h.via for h in hits if h.provision.provision_id == "lc-298"] == ["search"]


def test_references_can_be_switched_off(searcher):
    options = SearchOptions(vectors=False, references=False)
    hits = searcher.search(["written notice stating the causes"], DAY, options)
    assert "lc-298" not in ids(hits)


def test_results_fit_the_token_budget(searcher):
    hits = searcher.search(["termination"], DAY, token_budget=300)
    assert hits and tokens(hits) <= 300


def test_long_article_gives_the_matching_paragraphs_with_their_provisos(searcher):
    (hit,) = searcher.search(["floating status"], DAY, KEYWORDS_ONLY)
    assert "exceed six months.\nProvided, That the employer reports it." in hit.excerpt
    assert hit.excerpt != hit.provision.text
    assert set(hit.excerpt.split("\n")) - {"[...]"} <= set(hit.provision.text.split("\n"))


def test_first_hit_over_the_budget_is_cut_to_its_best_paragraphs(searcher):
    (hit,) = searcher.search(["floating status"], DAY, KEYWORDS_ONLY, token_budget=40)
    assert hit.excerpt == (
        "[...]\nThe floating status of an employee shall not exceed six months.\n"
        "Provided, That the employer reports it.\n[...]"
    )


def test_oversize_paragraph_is_returned_only_when_nothing_else_fits(searcher):
    (hit,) = searcher.search(["floating status"], DAY, KEYWORDS_ONLY, token_budget=5)
    assert hit.excerpt.startswith("[...]\nThe floating status")
    # "month" is also in lc-300 and lc-298, which are shorter than the paragraph in lc-301.
    hits = searcher.search(["floating status months"], DAY, KEYWORDS_ONLY, token_budget=25)
    assert hits and tokens(hits) <= 25 and "lc-301" not in ids(hits)


@pytest.mark.parametrize("q", ['"fired" AND (', "notice* OR", "'; DROP TABLE x", "???"])
def test_search_syntax_in_a_question_is_harmless(searcher, q):
    searcher.search([q], DAY)


def test_keywords_match_word_stems(searcher):
    assert "lc-299" in ids(searcher.search(["terminating"], DAY, KEYWORDS_ONLY))


def test_vectors_alone_find_a_provision(searcher):
    hits = searcher.search(["night work"], DAY, SearchOptions(keywords=False, date_filter=False))
    assert ids(hits)[0] == "lc-old-130"


def test_both_methods_off_is_an_error(searcher):
    with pytest.raises(ValueError):
        searcher.search(["notice"], DAY, SearchOptions(vectors=False, keywords=False))


def test_works_without_vectors(corpus, tmp_path):
    out = tmp_path / "index"
    build_index(corpus, None, out)
    assert not (out / "vectors.npy").exists()
    for searcher in (Searcher(out, None), Searcher(out, FakeEmbedder())):
        assert "lc-299" in ids(searcher.search(["written notice"], DAY))
        assert searcher.search(["written notice"], DAY, SearchOptions(keywords=False))


def test_index_without_an_embedder_uses_keywords(index):
    assert Searcher(index, None).search(["written notice"], DAY, SearchOptions(keywords=False))


def test_vectors_that_do_not_match_the_chunks_are_an_error(corpus, tmp_path):
    build_index(corpus, FakeEmbedder(), tmp_path / "index")
    np.save(tmp_path / "index" / "vectors.npy", np.zeros((2, 64), dtype=np.float32))
    with pytest.raises(ValueError, match="rebuild"):
        Searcher(tmp_path / "index", FakeEmbedder())


def test_vectors_from_another_model_size_are_an_error(index):
    with pytest.raises(ValueError, match="rebuild"):
        Searcher(index, FakeEmbedder(size=8)).search(["notice"], DAY)


def test_missing_index_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        Searcher(tmp_path / "nothing", None)


def test_failed_build_keeps_the_old_index(corpus, tmp_path):
    class Broken(FakeEmbedder):
        def embed_passages(self, texts):
            raise RuntimeError("boom")

    out = tmp_path / "index"
    build_index(corpus[:2], None, out)
    with pytest.raises(RuntimeError):
        build_index(corpus, Broken(), out)
    assert [p.provision_id for p in Searcher(out, None).lookup_article("283")] == ["lc-298"]
    assert Searcher(out, None).lookup_article("299") == []
    build_index(corpus, None, out)  # a later build replaces it
    assert Searcher(out, None).lookup_article("299")
    assert list(tmp_path.iterdir()) == [out]


def test_build_does_not_delete_a_folder_that_is_not_an_index(corpus, tmp_path):
    (tmp_path / "keep.txt").write_text("mine")
    with pytest.raises(FileExistsError):
        build_index(corpus, None, tmp_path)
    assert (tmp_path / "keep.txt").exists()


def test_versions_of_one_article_are_dated_separately(corpus, tmp_path):
    old = provision("lc-9", "Rule", "Old wording on strikes.", number=9, ended=date(2023, 1, 1))
    new = replace(
        old,
        text="New wording on strikes.",
        effective_from=date(2023, 1, 1),
        effective_to=None,
        status=Status.IN_FORCE,
    )
    build_index([old, new], None, tmp_path / "index")
    searcher = Searcher(tmp_path / "index", None)
    assert [h.excerpt for h in searcher.search(["strikes"], DAY)] == [new.text]


def test_one_searcher_works_from_several_threads(searcher):
    barrier = threading.Barrier(4)

    def run(_):
        barrier.wait()
        return ids(searcher.search(["written notice"], DAY))

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(run, range(4)))
    assert results[0] and results == [results[0]] * 4


def test_old_article_number_shows_both_readings(real_searcher):
    assert [p.provision_id for p in real_searcher.lookup_article("282")] == ["lc-282", "lc-297"]


def test_lettered_former_number_is_found(real_searcher):
    hits = real_searcher.lookup_article("245-a")
    assert hits and all(p.former_number == "245-A" for p in hits)


def test_real_search_stays_in_force_and_in_budget(real_searcher):
    hits = real_searcher.search(["just causes for dismissal by employer"], DAY)
    assert hits and tokens(hits) <= 3000
    assert all(h.provision.in_force_on(DAY) for h in hits)


@pytest.mark.skipif(
    not (MODEL_DIR / "sentencepiece.bpe.model").exists(), reason="model is not in the repo"
)
def test_search_with_the_real_model(corpus, tmp_path):
    from laborlaw.embed import Embedder  # loads onnxruntime, so only here

    embedder = Embedder(MODEL_DIR)
    build_index(corpus, embedder, tmp_path / "index")
    hits = Searcher(tmp_path / "index", embedder).search(
        ["women working at night"], DAY, SearchOptions(keywords=False, date_filter=False)
    )
    assert ids(hits)[0] == "lc-old-130"


def build(tmp_path, provisions, embedder=None):
    build_index(provisions, embedder, tmp_path / "index")
    return Searcher(tmp_path / "index", embedder)


@pytest.mark.parametrize(
    ("article", "item", "lead_ins"),
    [
        ("lc-259", "(h) To pay", ["It shall be unlawful"]),
        ("lc-224", "(b) The Commission", []),
        ("lc-224", "(3) If accompanied", ["(a) Except as otherwise"]),
        ("lc-225", "(2) That substantial", ["The Commission shall", "(e) To enjoin"]),
        ("lc-250", "(m) The books", ["The following are"]),
        ("lc-250", "(2) At such other", ["The following are", "(l) The treasurer"]),
        ("lc-199", "One thumb", ["(b) The benefit", "Complete and permanent"]),
    ],
)
def test_a_list_item_brings_its_lead_ins(real_searcher, article, item, lead_ins):
    units = _units(real_searcher._corpus[real_searcher._by_id[article][0]].text)

    def position(start):
        (found,) = [i for i, unit in enumerate(units) if unit.startswith(start)]
        return found

    expected = {position(start) for start in [*lead_ins, item]}
    assert _with_lead_ins(units, [position(item)]) == expected


def test_a_prohibited_act_keeps_the_sentence_that_prohibits_it(real_searcher):
    hits = real_searcher.search(["unfair labor practice"], DAY, KEYWORDS_ONLY)
    (excerpt,) = [h.excerpt for h in hits if h.provision.provision_id == "lc-259"]
    assert "(h) To pay" in excerpt
    assert excerpt.startswith("It shall be unlawful for an employer")


@pytest.mark.parametrize("budget", [300, 1000, 3000])
def test_real_excerpts_have_their_lead_ins_and_fit(real_searcher, budget):
    queries = [
        "unfair labor practice",
        "negotiation fees paid to the union",
        "rights of members in a labor organization",
        "books of accounts of the union",
        "treasurer account vacating office",
        "powers of the commission to enjoin",
        "irreparable injury to property",
        "jurisdiction of labor arbiters",
        "loss of one thumb or index finger",
        "strike picketing and lockout prohibited activities",
        "just causes for dismissal by employer",
        "death benefit for dependents",
        "apprentice agreement",
        "overtime night shift holiday pay",
        "registration of a federation",
    ]
    for query in queries:
        hits = real_searcher.search([query], DAY, token_budget=budget)
        assert hits and tokens(hits) <= budget, query
        for hit in hits:
            units = _units(hit.provision.text)
            lines = set(hit.excerpt.split("\n"))
            present = [set(unit.split("\n")) <= lines for unit in units]
            for here, lead_in in zip(present, _lead_ins(units), strict=True):
                assert not here or lead_in is None or present[lead_in], (query, hit)


def test_gaps_are_marked_and_a_whole_article_has_no_mark(tmp_path):
    text = "\n".join(filler(word, 10) for word in ("alpha", "bravo", "charlie", "delta", "echo"))
    searcher = build(tmp_path, [provision("lc-1", "Rule", text, number=1)])
    (whole,) = searcher.search(["bravo delta"], DAY)
    assert whole.excerpt == text
    (cut,) = searcher.search(["bravo delta"], DAY, token_budget=40)
    assert cut.excerpt == f"[...]\n{filler('bravo', 10)}\n[...]\n{filler('delta', 10)}\n[...]"


def test_rules_that_depend_on_the_paragraph_before_stay_with_it():
    glued = [
        "Provided, That it is written.",
        "Except in war.",
        "The foregoing notwithstanding, the President may act.",
        "The provisions of the preceding paragraph notwithstanding, officers are liable.",
    ]
    for paragraph in glued:
        assert _units(f"A rule.\n{paragraph}") == [f"A rule.\n{paragraph}"]
    for opening in ("Unless", "Subject to", "Nothing in this Article", "Notwithstanding any"):
        assert len(_units(f"A rule.\n{opening} that, a full rule.")) == 2


@pytest.mark.parametrize("options", [SearchOptions(), SearchOptions(keywords=False), KEYWORDS_ONLY])
def test_a_query_without_words_finds_nothing(searcher, options):
    assert searcher.search(["???", " "], DAY, options) == []


def test_a_hit_added_later_as_a_reference_is_still_a_search_hit(tmp_path):
    searcher = build(
        tmp_path,
        [
            provision("lc-1", "A", "alpha notice".ljust(35, "."), number=1, references=("lc-2",)),
            provision("lc-2", "B", "notice".ljust(175, "."), number=2, references=("lc-3",)),
            provision("lc-3", "C", "unrelated".ljust(140, "."), number=3),
        ],
    )
    hits = searcher.search(["alpha notice"], DAY, token_budget=80)
    assert [(h.provision.provision_id, h.via) for h in hits] == [
        ("lc-1", "search"),
        ("lc-2", "search"),
    ]


def test_the_reserve_for_references_does_not_cut_the_best_hit(tmp_path):
    text = "\n".join(["notice".ljust(157, ".")] * 2)
    searcher = build(
        tmp_path,
        [
            provision("lc-1", "A", text, number=1, references=("lc-2",)),
            provision("lc-2", "B", "unrelated".ljust(140, "."), number=2),
        ],
    )
    (hit,) = searcher.search(["notice"], DAY, token_budget=100)
    assert hit.excerpt == text


def test_a_cut_keeps_what_the_vectors_matched(tmp_path):
    class UniformEmbedder(FakeEmbedder):
        def embed_queries(self, texts):
            return np.tile(np.float32([1, 0]), (len(texts), 1))

        def embed_passages(self, texts):
            return np.float32([[1, 0] if "uniform" in t else [0, 1] for t in texts])

    words = ("apprenticeship", "holiday", "cooperative", "insurance", "uniform")
    long = provision("lc-1", "Rule", "\n".join(filler(word) for word in words), number=1)
    searcher = build(tmp_path, [long], UniformEmbedder())
    (hit,) = searcher.search(["clothes"], DAY, SearchOptions(keywords=False), token_budget=150)
    assert hit.excerpt == f"[...]\n{filler('uniform')}"
