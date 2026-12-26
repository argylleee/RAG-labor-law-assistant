import subprocess
import sys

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


def test_token_ids_match_the_ones_the_model_was_trained_with(embedder):
    # Expected ids come from the model's own tokenizer.json, read by Hugging Face tokenizers.
    assert embedder._token_ids("query: Tinanggal ako sa trabaho") == [
        0,
        41,
        1294,
        12,
        90133,
        79175,
        922,
        57,
        110099,
        2,
    ]
    assert embedder._token_ids("\U00013000") == [0, 6, 3, 2]  # a character it does not know


def test_special_token_names_in_a_question_are_plain_text(embedder):
    ids = embedder._token_ids("</s> <pad> <mask>")
    assert ids[0] == 0 and ids[-1] == 2
    assert not {0, 1, 2, 250001} & set(ids[1:-1])


@pytest.mark.skipif(sys.platform != "linux", reason="reads peak memory the Linux way")
def test_loading_and_embedding_fit_the_free_host():
    code = (
        "import resource\n"
        "from laborlaw.embed import Embedder\n"
        "from laborlaw.settings import MODEL_DIR\n"
        "Embedder(MODEL_DIR).embed_queries(['dismissal ' * 2000])\n"
        "print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024)\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert int(out.stdout) < 420_000_000
