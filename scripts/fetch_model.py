"""Download the embedding model files into MODEL_DIR and verify them."""

import hashlib
import urllib.request

from laborlaw.settings import MODEL_DIR

BASE_URL = (
    "https://huggingface.co/intfloat/multilingual-e5-small/resolve/"
    "614241f622f53c4eeff9890bdc4f31cfecc418b3/onnx/"
)
FILES = {
    "model_qint8_avx512_vnni.onnx": "dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88",
    "sentencepiece.bpe.model": "cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865",
}


def sha256(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        target = MODEL_DIR / name
        if target.exists() and sha256(target) == expected:
            continue
        partial = target.with_name(name + ".part")
        urllib.request.urlretrieve(BASE_URL + name, partial)
        actual = sha256(partial)
        if actual != expected:
            partial.unlink()
            raise SystemExit(f"{name}: SHA-256 mismatch, got {actual}")
        partial.replace(target)
        print(f"fetched {target}")


if __name__ == "__main__":
    main()
