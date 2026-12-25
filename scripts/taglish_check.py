"""Shows how well the first model call reads Taglish questions. Needs GROQ_API_KEY."""

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

from laborlaw import settings
from laborlaw.llm import LLM, LimitReached, ModelError
from laborlaw.understand import understand

ROOT = Path(__file__).parents[1]
QUESTIONS = ROOT / "evals/questions/taglish_check.jsonl"
CACHE_DIR = ROOT / "evals/cache"
# Fixed, not date.today(): the date is in the prompt, so saved responses would expire nightly.
TODAY = date(2026, 12, 25)


def main(argv=None, *, cache_dir=CACHE_DIR, http_client=None, sleep=time.sleep) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=settings.UNDERSTAND_MODEL)
    model = parser.parse_args(argv).model

    key = settings.groq_api_key()
    llm = LLM(key, cache_dir=cache_dir, http_client=http_client)
    cases = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines()]
    right = failed = 0

    for case in cases:
        while True:
            try:
                facts = understand(llm, case["question"], None, TODAY, model=model)
            except LimitReached as limit:
                if limit.daily:
                    print(f"Groq daily limit reached. Run again in {limit.retry_after:.0f} s.")
                    print("Saved responses are kept, so only the rest will be asked.")
                    return 1
                print(f"Minute limit, waiting {limit.retry_after:g} s")
                sleep(limit.retry_after)
                continue
            except ModelError as error:
                if not key:
                    print(
                        "No API key, and not every response is saved. Set GROQ_API_KEY in the "
                        "environment or in a .env file in the current folder."
                    )
                    return 1
                facts, problem = None, error
            break

        print(f"\n{case['id']}: {case['question']}")
        if facts is None:
            failed += 1
            print(f"  no reply:      {problem}")
            continue
        right += facts.topic == case["topic"]
        print(f"  topic:         {facts.topic} (expected {case['topic']})")
        print(f"  english query: {facts.english_query}")
        print(f"  key terms:     {', '.join(case['key_terms'])}")

    print(f"\nTopics right: {right} of {len(cases)} ({model})")
    if failed:
        print(f"{failed} questions got no reply, so this run is not a result.")
    return 1 if failed else 0


if __name__ == "__main__":
    # Model text can hold characters that a redirected Windows console cannot encode.
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
