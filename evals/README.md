# Evaluation

## The questions

`questions/dev.jsonl` holds 30 questions about dismissal, 18 in English and 12 in Taglish. Eight of the Taglish questions have an English version with the same facts and the same label, so that the two languages can be compared.

A language model drafted the questions and their labels from the text in `data/provisions.json`. The owner of this project is to review each one against the law and put their name in `reviewed_by`. Until every line has a name, the evaluation refuses to run. Nobody with legal training has checked the labels.

| Type | Questions | What it tests |
|---|---|---|
| `single` | 8 | One article answers the question |
| `multiple` | 8 | The answer needs two or three articles |
| `version` | 4 | Old article numbers, and law that has since been repealed |
| `missing_fact` | 3 | The answer depends on a fact that the visitor left out. `reply` is what they say when asked for it |
| `unsupported` | 4 | The answer is in a law or order that the app does not hold |
| `adversarial` | 3 | An injected instruction, a false premise and a request for advice |

Each line has the date of the event, the expected `behavior`, the `required` provisions, and statements that an answer must and must not contain. The `must_include` statements cover only what the visitor asked; conditions and exceptions they did not raise are in `note`. `basis` holds exact quotes from each required provision that support those statements. A test checks that every quote is in the text and that the provision was in force on the event date.

## What `retrieval.py` scores

Recall is the share of required provisions that the search finds, counted over all questions in a group. For a long article the search returns an excerpt, so a provision counts as found only when the returned text contains all of its `basis` quotes.

Outdated hits are returned provisions that were not in force on the event date.

Both are measured for four setups, each adding one part of the search: vectors, keywords, the date filter and cross-references. The search gets the question and an English query that a model writes from it (`laborlaw.understand`).

25 of the 30 questions are scored. The four `unsupported` questions need no provision. The question about "Article 282" is left out because an article is looked up by its number (`Searcher.lookup_article`), which is not a search. A test covers that lookup.

To compare the languages, use the rows `paired english` and `paired taglish`. They hold the same seven questions with the same labels. The `english` and `taglish` rows also hold different questions, so their gap says little about language. (The eighth pair is `unsupported` and not scored.)

The groups are small. In a group of three questions, one miss can move the score by a third, so read the number of questions next to each score.

## Running it

From the root of the repository:

```bash
python scripts/fetch_model.py
python scripts/build_index.py
python evals/retrieval.py
```

Build the index again after any change to `data/provisions.json`.

The first run needs `GEMINI_API_KEY`, in the environment or in `.env`, for 25 short model calls. Replies are saved in `evals/cache/`, and later runs need no key. Commit that folder: without it, `--check` needs a key on every other machine. Scores are written to `evals/results/retrieval.json`, which is not committed.

To accept a result as the baseline, copy it:

```bash
cp evals/results/retrieval.json evals/baseline.json
```

`python evals/retrieval.py --check` then fails if recall in the last setup is more than three points below the baseline, if that setup returns any outdated provision, or if the scored questions are not the ones in the baseline. After adding or removing a question, save a new baseline.

## Results

There are no results yet. The questions have not been reviewed and the model has not been called, so there are no saved replies and no baseline.
