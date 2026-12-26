import os
from datetime import date
from pathlib import Path

UNDERSTAND_MODEL = "gemini-3.5-flash-lite"
ANSWER_MODEL = "gemini-3.8-flash"
# A question takes up to 2 calls, about $0.025 at the most from 2027-01-01. So 13 questions a day
# stay near the $10 of monthly credits, whoever sends them.
AI_CALLS_PER_DAY = 26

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


def gemini_api_key() -> str | None:
    """The key from the environment, else from `.env` in the current folder. Never print it."""
    if key := os.environ.get("GEMINI_API_KEY"):
        return key
    try:
        # utf-8-sig: Windows editors can start the file with a byte order mark.
        lines = Path(".env").read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return None
    for line in lines:
        name, _, value = line.strip().removeprefix("export ").partition("=")
        if name.strip() == "GEMINI_API_KEY":
            return value.strip().strip("\"'") or None
    return None
