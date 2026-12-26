"""Turns text into vectors on the CPU with a small E5 model."""

from pathlib import Path

import numpy as np
import onnxruntime as ort
from sentencepiece import SentencePieceProcessor

MAX_TOKENS = 512


class Embedder:
    def __init__(self, model_dir: Path):
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        self._session = ort.InferenceSession(
            str(model_dir / "model_qint8_avx512_vnni.onnx"),
            options,
            providers=["CPUExecutionProvider"],
        )
        # The tokenizers library needs about 300 MB for this vocabulary, too much for the free host.
        self._tokenizer = SentencePieceProcessor(
            model_file=str(model_dir / "sentencepiece.bpe.model")
        )

    def embed_queries(self, texts: list[str]) -> np.ndarray:
        return self._embed("query: ", texts)

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        return self._embed("passage: ", texts)

    def count_tokens(self, text: str) -> int:
        return len(self._token_ids(text))

    def _token_ids(self, text: str) -> list[int]:
        # The model puts <s>, </s> and <unk> at 0, 2 and 3, and other pieces one above their id here.
        return [0, *(i + 1 if i else 3 for i in self._tokenizer.encode(text)), 2]

    def _embed(self, prefix: str, texts: list[str]) -> np.ndarray:
        # One text per run: the int8 model's output changes with batch padding.
        vectors = [self._embed_one(prefix + text) for text in texts]
        return np.array(vectors, dtype=np.float32).reshape(-1, 384)

    def _embed_one(self, text: str) -> np.ndarray:
        ids = self._token_ids(text)
        if len(ids) > MAX_TOKENS:
            ids = ids[: MAX_TOKENS - 1] + ids[-1:]  # keep the end-of-text token
        inputs = np.array([ids], dtype=np.int64)
        feeds = {
            "input_ids": inputs,
            "attention_mask": np.ones_like(inputs),
            "token_type_ids": np.zeros_like(inputs),
        }
        wanted = {i.name for i in self._session.get_inputs()}
        hidden = self._session.run(None, {k: v for k, v in feeds.items() if k in wanted})[0][0]
        # Without padding the attention mask is all ones, so this is a plain mean.
        mean = hidden.mean(axis=0)
        return mean / np.linalg.norm(mean)
