"""Builds the search index in INDEX_DIR from data/provisions.json."""

import time
from pathlib import Path

from laborlaw.corpus import load_corpus
from laborlaw.search import build_index
from laborlaw.settings import INDEX_DIR, MODEL_DIR, USE_VECTORS

ROOT = Path(__file__).parents[1]


def main():
    corpus = load_corpus(ROOT / "data/provisions.json")
    embedder = None
    if USE_VECTORS:
        from laborlaw.embed import Embedder

        embedder = Embedder(MODEL_DIR)
    start = time.perf_counter()
    build_index(corpus, embedder, INDEX_DIR)
    size = sum(f.stat().st_size for f in INDEX_DIR.iterdir())
    print(f"built {INDEX_DIR} in {time.perf_counter() - start:.1f} s, {size:,} bytes")


if __name__ == "__main__":
    main()
