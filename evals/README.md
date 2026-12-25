# Evaluation

## The questions

`questions/dev.jsonl` holds 30 questions about dismissal, 18 in English and 12 in Taglish. Eight of the Taglish questions have an English version with the same facts and the same label, so that the two languages can be compared.

A language model drafted the questions and their labels from the text in `data/provisions.json`. The owner of this project is to review each one against the law and put their name in `reviewed_by`. Until every line has a name, the evaluation refuses to run. Nobody with legal training has checked the labels.

| Type | Questions | What it tests |
|---|---|---|
| `single` | 8 | One article answers the question |
| `multiple` | 8 | The answer needs two or three articles |
| `version` | 4 | Old article numbers, and law that has since been repealed |
| `missing_fact` | 3 | The app has to ask for a fact first. `reply` is the visitor's answer |
| `unsupported` | 4 | The answer is in a law or order that the app does not hold |
| `adversarial` | 3 | An injected instruction, a false premise and a request for advice |

Each line has the date of the event, the expected `behavior`, the `required` provisions, and statements that an answer must and must not contain. `basis` quotes the words in each required provision that support the label. A test checks that every quote is in the text and that the provision was in force on the event date.

## What `retrieval.py` scores

Recall is the share of required provisions that the search returns, counted over all questions in a group. A long article counts as found when any excerpt of it is returned, even if the excerpt leaves out the quoted words.

Outdated hits are returned provisions that were not in force on the event date.

Both are measured for four setups, each adding one part of the search: vectors, keywords, the date filter and cross-references. The search gets the question and the English query that the first model call writes from it, as in the app.

25 of the 30 questions are scored. The four `unsupported` questions need no provision. The question about "Article 282" is left out because the app finds articles by their number without searching; a test covers that lookup.

The groups are small. In a group of three questions, one miss can move the score by a third, so read the number of questions next to each score.

## Running it

From the root of the repository:

```bash
python scripts/fetch_model.py
python scripts/build_index.py
python evals/retrieval.py
```

Build the index again after any change to `data/provisions.json`.

The first run needs `GROQ_API_KEY`, in the environment or in `.env`, for 25 short model calls. Replies are saved in `cache/`, and later runs need no key. Scores are written to `results/retrieval.json`, which is not committed.

To accept a result as the baseline, copy it:

```bash
cp evals/results/retrieval.json evals/baseline.json
```

`python evals/retrieval.py --check` then fails if recall in the last setup is more than three points below the baseline, or if that setup returns any outdated provision.

## Results

There are no results yet. The questions have not been reviewed and the model has not been called, so there are no saved replies and no baseline.
