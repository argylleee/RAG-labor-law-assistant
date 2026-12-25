import os
from datetime import date
from pathlib import Path

UNDERSTAND_MODEL = "openai/gpt-oss-20b"
ANSWER_MODEL = "openai/gpt-oss-120b"

# Groq free limits, per model
REQUESTS_PER_MINUTE = 10
REQUESTS_PER_DAY = 100
TOKENS_PER_MINUTE = 8_000
TOKENS_PER_DAY = 200_000

MAX_LEGAL_TEXT_TOKENS = 3_000
MAX_ANSWER_TOKENS = 2_000  # includes reasoning
MAX_UNDERSTAND_TOKENS = 1_000  # includes reasoning

COVERAGE_START = date(2022, 1, 1)
QUESTIONS_PER_VISITOR_PER_DAY = 5

DISCLAIMER = (
    "This is legal information, not legal advice. Court rulings can change or add to this "
    "answer. For help with your case, contact DOLE."
)

# False means keyword search only, for hosts where the model does not fit.
USE_VECTORS = True

MODEL_DIR = Path("models/multilingual-e5-small")
INDEX_DIR = Path("build/index")


def groq_api_key() -> str | None:
    """The key from the environment, else from `.env` in the current folder. Never print it."""
    if key := os.environ.get("GROQ_API_KEY"):
        return key
    try:
        # utf-8-sig: Windows editors can start the file with a byte order mark.
        lines = Path(".env").read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return None
    for line in lines:
        name, _, value = line.strip().removeprefix("export ").partition("=")
        if name.strip() == "GROQ_API_KEY":
            return value.strip().strip("\"'") or None
    return None
