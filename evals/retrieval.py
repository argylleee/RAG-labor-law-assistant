"""Measures how much of the law that a question needs is found by the search."""

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from laborlaw import settings
from laborlaw.llm import LLM, LimitReached, ModelError
from laborlaw.search import Searcher, SearchOptions
from laborlaw.understand import understand

ROOT = Path(__file__).parents[1]
QUESTIONS = ROOT / "evals/questions/dev.jsonl"
BASELINE = ROOT / "evals/baseline.json"
RESULTS = ROOT / "evals/results/retrieval.json"
CACHE_DIR = ROOT / "evals/cache"
# Fixed, not date.today(): the date is in the prompt, so saved replies would expire nightly.
TODAY = date(2026, 12, 25)
MAX_DROP = 0.03  # in recall, against the baseline

SETUPS = {
    "vectors": SearchOptions(keywords=False, date_filter=False, references=False),
    "+ keywords": SearchOptions(date_filter=False, references=False),
    "+ date filter": SearchOptions(references=False),
    "+ references": SearchOptions(),
}


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    scenario: str
    pair: str | None  # shared by the English and the Taglish version of one question
    type: Literal["single", "multiple", "version", "missing_fact", "unsupported", "adversarial"]
    language: Literal["english", "taglish"]
    question: str
    reply: str | None = None  # the visitor's answer to the follow-up question
    event_date: date
    behavior: Literal["answer", "follow_up", "declined", "article"]
    required: list[str]
    basis: dict[str, list[str]]  # required provision to the quotes that support the label
    must_include: list[str]
    must_not: list[str]
    note: str | None = None
    reviewed_by: str | None  # only the owner fills this in


def load_questions(path: Path) -> list[Question]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Question.model_validate_json(line) for line in lines]


def recall(required: set[str], found: set[str]) -> float:
    return len(required & found) / len(required)


def _score(questions: list[Question], found: dict[str, set[str]]) -> dict:
    """The share of required provisions found, over all these questions together."""
    required = {f"{q.id} {p}" for q in questions for p in q.required}
    hits = {f"{q.id} {p}" for q in questions for p in found[q.id]}
    return {"questions": len(questions), "recall": recall(required, hits)}


def evaluate(searcher: Searcher, questions: list[Question], queries: dict[str, list[str]]) -> dict:
    groups = {"all": questions}
    for field in ("type", "language"):
        for value in dict.fromkeys(getattr(q, field) for q in questions):
            groups[value] = [q for q in questions if getattr(q, field) == value]
    paired = [q for q in questions if q.pair]
    for language in dict.fromkeys(q.language for q in paired):
        groups[f"paired {language}"] = [q for q in paired if q.language == language]

    setups = []
    for name, options in SETUPS.items():
        found, missed, outdated = {}, {}, {}
        for q in questions:
            hits = searcher.search(queries[q.id], q.event_date, options)
            # The excerpt of a long article can leave out the rule that the answer rests on.
            found[q.id] = set()
            for p in q.required:
                text = "\n".join(h.excerpt for h in hits if h.provision.provision_id == p)
                if text and all(quote in text for quote in q.basis[p]):
                    found[q.id].add(p)
            if missing := sorted(set(q.required) - found[q.id]):
                missed[q.id] = missing
            provisions = [hit.provision for hit in hits]
            if ended := [p.provision_id for p in provisions if not p.in_force_on(q.event_date)]:
                outdated[q.id] = ended
        scores = {group: _score(members, found) for group, members in groups.items()}
        setups.append({"name": name, "recall": scores, "missed": missed, "outdated": outdated})
    return {"questions": [q.id for q in questions], "setups": setups}


def check(result: dict, baseline: dict) -> list[str]:
    """Reasons to fail. Compares the last setup of two results."""
    problems = []
    if changed := set(result["questions"]) ^ set(baseline["questions"]):
        ids = ", ".join(sorted(changed))
        problems.append(f"The baseline was made with other questions. Added or removed: {ids}")
    last, old = result["setups"][-1], baseline["setups"][-1]
    if last["outdated"]:
        problems.append(f"Law not in force on the event date was found: {last['outdated']}")
    score, before = last["recall"]["all"]["recall"], old["recall"]["all"]["recall"]
    if before - score > MAX_DROP + 1e-9:  # 0.90 - 0.87 is slightly over 0.03 in floating point
        problems.append(f"Recall fell from {before:.2f} to {score:.2f}")
    return problems


def _print(result: dict) -> None:
    setups = result["setups"]
    row = "{:<16}{:>9}" + "{:>15}" * len(setups)
    print(row.format("recall", "questions", *(s["name"] for s in setups)))
    for group, score in setups[-1]["recall"].items():
        scores = (f"{s['recall'][group]['recall']:.2f}" for s in setups)
        print(row.format(group, score["questions"], *scores))
    total = setups[-1]["recall"]["all"]["questions"]
    hits = (sum(map(len, s["outdated"].values())) for s in setups)
    print(row.format("outdated hits", total, *hits))
    print("\nNot found by the last setup:")
    for question_id, provisions in setups[-1]["missed"].items():
        print(f"  {question_id}: {', '.join(provisions)}")


def _real_searcher() -> Searcher:
    if not (settings.INDEX_DIR / "vectors.npy").exists():
        # Without vectors the search uses keywords alone, which would be scored as vectors.
        raise SystemExit(f"{settings.INDEX_DIR} has no vectors. Run scripts/build_index.py.")
    from laborlaw.embed import Embedder  # loads onnxruntime, which the tests do without

    return Searcher(settings.INDEX_DIR, Embedder(settings.MODEL_DIR))


def main(
    argv=None,
    *,
    questions=QUESTIONS,
    baseline=BASELINE,
    results=RESULTS,
    cache_dir=CACHE_DIR,
    http_client=None,
    searcher=None,
    sleep=time.sleep,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail on a recall drop of more than 3 points, outdated law or changed questions",
    )
    args = parser.parse_args(argv)

    all_questions = load_questions(questions)
    if unreviewed := [q.id for q in all_questions if not q.reviewed_by]:
        print(f'"reviewed_by" is empty on {len(unreviewed)} of {len(all_questions)} questions:')
        print(", ".join(unreviewed))
        return 1
    if args.check and not baseline.exists():
        print(f"There is no baseline yet at {baseline}.")
        return 1

    # An article is looked up by its number (Searcher.lookup_article), which is not a search.
    scored = [q for q in all_questions if q.required and q.behavior != "article"]
    key = settings.groq_api_key()
    llm = LLM(key, cache_dir=cache_dir, http_client=http_client)
    queries = {}
    for q in scored:
        while q.id not in queries:
            try:
                facts = understand(llm, q.question, q.reply, TODAY)
            except LimitReached as limit:
                if limit.daily:
                    print(f"Groq daily limit reached. Run again in {limit.retry_after:.0f} s.")
                    return 1
                print(f"Minute limit, waiting {limit.retry_after:g} s")
                sleep(limit.retry_after)
            except ModelError as error:
                if key:
                    print(f"{q.id}: the model gave no usable reply ({error}).")
                    return 1
                break
            else:
                queries[q.id] = [q.question, facts.english_query]
    if missing := len(scored) - len(queries):
        print(
            f"{missing} of {len(scored)} questions have no saved reply. "
            "Set GROQ_API_KEY and run again to ask the model."
        )
        return 1

    result = evaluate(searcher or _real_searcher(), scored, queries)
    results.parent.mkdir(parents=True, exist_ok=True)
    results.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    _print(result)
    if not args.check:
        return 0
    problems = check(result, json.loads(baseline.read_text(encoding="utf-8")))
    print("\n" + "\n".join(problems or ["Check passed."]))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
