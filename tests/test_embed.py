import numpy as np
import pytest

from laborlaw.embed import Embedder
from laborlaw.settings import MODEL_DIR


@pytest.fixture(scope="module")
def embedder():
    return Embedder(MODEL_DIR)


def test_vectors_have_unit_length(embedder):
    v = embedder.embed_queries(["Tinanggal ako sa trabaho"])
    assert v.shape == (1, 384) and v.dtype == np.float32
    assert np.allclose(np.linalg.norm(v, axis=1), 1.0, atol=1e-5)


def test_taglish_query_is_closer_to_the_right_passage(embedder):
    q = embedder.embed_queries(["Tinanggal ako sa trabaho nang walang dahilan"])
    p = embedder.embed_passages(
        [
            "An employee who is unjustly dismissed from work shall be entitled to reinstatement.",
            "Every employer shall keep a record of apprenticeship agreements.",
        ]
    )
    assert (q @ p.T)[0].argmax() == 0


def test_long_text_is_truncated_but_counted_in_full(embedder):
    text = "dismissal " * 2000
    assert embedder.count_tokens(text) > 512
    assert embedder.embed_passages([text]).shape == (1, 384)


def test_special_tokens_frame_the_text(embedder):
    ids = embedder._tokenizer.encode("dismissal").ids
    assert ids[0] == 0 and ids[-1] == 2  # <s> ... </s>
