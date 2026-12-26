# Philippine labor law assistant: design

Date: 2026-12-25
Status: approved 2026-12-25

Hard constraint from the owner: the project costs nothing. Use free services only, and never add a payment card to any of them.

Items marked **[call]** are choices made while writing this document. The project owner has not confirmed them.

## Purpose

This is an open source project. It answers questions from private-sector workers in the Philippines, using the law that was in force on the date that matters, and cites the exact provision.

The typical question is: "I was fired after eight months without notice. What am I owed?"

Philippine labor law is a good test for retrieval because the text itself is confusing:

- The Labor Code was renumbered in 2015. "Termination by employer" was Article 282 and is now Article 297.
- Popular online copies are out of date. Lawphil's copy still shows Article 130, the night-work ban for women, which RA 10151 repealed.
- Minimum wages depend on the date. In Metro Manila, NCR-28 took effect on September 26, 2026, while NCR-27 is still in court.

A basic RAG system will cite the wrong version and sound confident. The project should measure that failure, reduce it, and publish the numbers.

## Goals

1. Answer in-scope questions with citations that a reader can check.
2. Use only law that was in force on the relevant date.
3. Ask for a missing fact when the answer depends on it.
4. Decline when the sources do not support an answer.
5. Accept English and Taglish questions.
6. Publish an evaluation that a hiring manager can read and rerun.
7. Run as a public demo at no cost.

## Non-goals for version one

- Supreme Court decisions. The app must say that court rulings can change or add to an answer.
- Government employees, domestic workers, seafarers, and overseas workers.
- Union and collective bargaining disputes, retirement pay, and SSS or PhilHealth benefit amounts.
- Minimum wages outside Metro Manila.
- Peso totals. The app gives the rule and formula, and does not calculate what someone is owed. **[call]**
- User accounts, saved chats, agents, fine-tuning, and graph databases.

## What would make this a failure

- It gives repealed, blocked, or not-yet-effective law as current law.
- It reads like advice from a lawyer.
- The scores come from easy questions that an LLM wrote from single passages.
- Any part of it can produce a bill.

## Scope

| Topic | Covers |
|---|---|
| Dismissal | Just and authorized causes, notice, probationary and regular status, illegal dismissal remedies, separation pay, final pay |
| Wages and hours | NCR minimum wage, overtime, night differential, rest days, holiday pay, 13th-month pay |
| Leave | Service incentive, maternity, paternity, solo parent, violence against women and children (VAWC), and gynecological surgery leave |

The app supports events from January 1, 2022 onward. **[call]** This covers recent disputes and gives real before-and-after cases, such as the 2022 solo parent law and several NCR wage orders. For earlier events, the app says they are outside its coverage.

## Sources

"Reachable" means an automated request returned readable text on 2026-12-25.

| Source | Use | Status |
|---|---|---|
| Labor Code, DOLE Edition 2022 | Main text, with new and old article numbers | Obtained from [DOLE](https://dole.gov.ph/labor-code-of-the-philippines-2/). The PDF has a text layer and all 317 articles were found. It dates from April 2022, so check for later amendments |
| [Labor Code on Lawphil](https://lawphil.net/statutes/presdecs/pd1974/pd_442_1974.html) | Outdated versions, old numbering | Reachable |
| [DOLE Department Advisory 01-15](https://legaldex.com/laws/renumbering-of-the-labor-code-of-the-philippines-as-amended) | Old-to-new article table | Reachable on a third-party site. Used only as a cross-check, because the DOLE edition prints old numbers beside new ones. Of 169 articles compared by script, 167 matched. Articles 220 and 228 need a manual look, probably because of how the web page was parsed |
| RA 10151 (night work), RA 6727 and PD 851 (wages, 13th month) | Amendments and wage rules | Reachable on Lawphil |
| RA 11210, RA 8187, RA 8972, RA 11861, RA 9262, RA 9710 | Leave laws | Reachable on Lawphil |
| NCR wage orders in force since January 2022, plus NCR-27 | Dated wage rates | [NWPC](https://nwpc.dole.gov.ph/ncr/) serves the files. NCR-28 is a three-page scan, so type in the rates or use Tesseract, then check them by hand |
| DOLE Department Order 147-15 | Dismissal procedure | Official text not obtained |
| DOLE Labor Advisory 06-20 | Final pay timing | Official text not obtained |
| Omnibus Rules, Book III | Hours, holidays, service incentive leave | Not checked |

If the official text of a source cannot be obtained, leave that source out and list the gap in the app. Do not replace it with a law-firm summary.

### Reuse

Section 176 of the [IP Code](https://lawphil.net/statutes/repacts/ra1997/ra_8293_1997.html) says statutes and rules and regulations need no prior approval for use. The 2022 DOLE edition is free but bars commercial reproduction without written permission. Extract the legal text only, leave out the foreword and footnotes, and link to the PDF without committing it. The extracted legal text goes in the repo so that anyone can rebuild the index.

### Open source

The GitHub repo is public. Code and evaluation questions use the MIT license. **[call]** The README says that the license does not cover the legal text, which belongs to the public under Section 176. API keys, the DOLE PDF, and production logs never enter the repo.

## How it works

```mermaid
flowchart LR
  Q[Question] --> U[Extract facts and rewrite in English]
  U -->|fact missing| A[Ask one follow-up]
  U -->|out of scope| D[Decline]
  U --> R[Search with date and status filter]
  R --> X[Add cross-referenced provisions]
  X --> G[Write answer with quotes]
  G --> V[Check every quote and citation]
  V -->|pass| S[Show answer]
  V -->|fail| P[Show the provisions without a written answer]
```

### Data model

A provision is one article or section. Each provision can have several versions.

| Field | Meaning |
|---|---|
| `provision_id` | Stable ID that survives renumbering |
| `current_number`, `former_number` | For example 297 and 282 |
| `text` | Exact legal text of this version |
| `effective_from`, `effective_to` | Dates this version applied. An empty end date means it still applies |
| `status` | `in_force`, `repealed`, `superseded`, or `suspended` |
| `status_source`, `status_checked_on` | Evidence for the status and when it was checked |
| `source_url`, `source_title` | Where the text came from |
| `references` | IDs of the provisions this one mentions |

Outdated versions stay in the index. If they were removed, the outdated-law metric would prove nothing, because the system could not get it wrong.

A new number alone does not create a new version. A version changes only when the text or legal status changes.

NCR-27 is stored as `suspended`. For affected dates, the app uses the wage order that applied and tells the reader that NCR-27 is under litigation.

### Ingestion

1. Keep a manifest listing each source, its URL or local path, and its checksum.
2. Parse each document into articles or sections. Split long provisions by paragraph for search. Send the model the whole provision when it fits the token budget, and otherwise the matching paragraphs with their heading and any provisos.
3. Read old and new article numbers from the DOLE edition.
4. Keep cross-references in a reviewed file. The DOLE edition renumbers the headings but leaves some old numbers in the body. For example, current Article 292 mentions "Article 283", which means current Article 298. Ingestion lists each reference with both possible readings, and a person picks one.
5. Repair words that PDF extraction splits, such as "lo nger". Quotes are matched word for word, so broken text would cause false failures.
6. Have a person check every OCR result, effective date, and status. These values are few, and a mistake affects many answers.

Ingestion stops with an error when a number is duplicated, a reference cannot be resolved, or date ranges for the same provision overlap.

### Understanding the question

One model call returns structured data: topic, language, event date, work location, length of service, an English search query, and any missing fact that would change the answer.

The event date depends on the topic: **[call]**

- Dismissal: the date employment ended
- Wages: the days worked
- Leave: the day the leave starts

If work spans a change in the law, the app answers each period separately. A question in the present tense with no date uses today. A question about a past event with no date triggers the follow-up only if the law changed during the supported period.

The app asks at most one follow-up, which may cover more than one missing fact. The browser sends the original question and the reply together, so the server stores no conversation. If the facts are still missing, the app gives the general rule and states its assumption.

### Retrieval

1. Run vector search and SQLite full-text search (BM25) on the original question and the English query.
2. Merge the two rankings with reciprocal rank fusion.
3. Keep only versions that were in force on the event date.
4. Add provisions mentioned by the top results, one step away.
5. Send the best provisions to the model, up to about 3,000 tokens in total. The free model limit is 8,000 tokens per minute, so this budget is fixed.

A direct article lookup handles questions such as "What does Article 282 say?" and explains both numbers. It is the only path that may show repealed or suspended text, clearly labeled as such. That text cannot support a claim about current rights.

The embedding model must handle Tagalog and run on a CPU. Start with `multilingual-e5-small`, which is MIT licensed, lists Tagalog, and has a 118 MB quantized version. Compare it with one other model that fits the host's memory. The corpus is small, so exact vector search is enough. A reranker stays only if the ablation shows a gain.

### Answering

The model returns structured output: the answer, a list of claims, and for each claim a provision ID with an exact quote. Code then checks that:

- the provision was in the retrieved set
- the quote appears word for word in that version
- the version was in force on the event date

If a check fails, the app shows the provisions it found without a written answer. It does not retry, because a second call would exceed the per-minute limit. Report how often this happens.

Answers use the language of the question. Legal quotes stay in English. Each citation shows both article numbers when they differ, the dates the version applied, and a link to the source.

### Models

Changed on 2026-12-26: the app calls Gemini, paid with the monthly Google Cloud credits of a Google AI Pro plan ($10 a month, according to [Google's plans page](https://aistudio.google.com/docs/google-ai-plans)). It used Groq's free plan before.

| Job | Model |
|---|---|
| Understanding the question | `gemini-3.5-flash-lite` |
| Writing the answer | `gemini-3.8-flash` |
| Judging answers in the evaluation | `qwen/qwen3.8-27b` |

The judge comes from a different model family, which lowers the risk of a model favoring its own writing.

A question costs at most about $0.025 at the [prices](https://aistudio.google.com/docs/pricing) that start on 2027-01-01, an estimate from the token limits in the settings. The app therefore stops at 26 calls, or 13 questions, a day. Measure the real cost early.

The key must come from a project with billing turned on. Google's [terms](https://aistudio.google.com/docs/terms) say paid prompts are not used to improve its products and are logged for a limited time to detect abuse. On the free plan, Google may use them, and people may read them. Workers may type personal details about a dismissal, so the free plan stays rejected.

Free limits and models change without much notice. Keep model names in one settings file, and rerun the evaluation after any change. Taglish quality on these models is unknown, so test 10 Taglish questions before building further.

Handle refusals, timeouts, and rate limits explicitly. Each one produces a clear message to the user, never a partial legal answer.

## Evaluation

### Question set

There are 160 questions: 60 for development and 100 held out for testing. **[call]**

| Type | Count | What it tests |
|---|---|---|
| Single provision | 30 | Basic lookup |
| Multiple provisions | 35 | Cross-references and combined rules |
| Date-dependent | 35 | Choosing the right version |
| Missing facts | 20 | Asking before answering |
| Unsupported or out of scope | 25 | Declining |
| Adversarial | 15 | Prompt injection, false premises, pressure to give legal advice |

100 questions are in English and 60 are in Taglish. Forty of the Taglish questions are paired with English versions of the same question, so the language gap can be measured directly. Paired questions and variations of the same scenario stay in the same split.

Each question records the expected behavior, event date, required provisions, facts the answer must contain, and claims it must not make. An LLM may suggest scenarios. The owner writes or edits every question and checks every label against the legal text.

If possible, a Philippine lawyer or law student reviews 30 labels. The README states who reviewed the labels, even if nobody with legal training did.

### Metrics and launch targets

The targets are starting points. **[call]** If the system misses one, publish the real number and explain it.

| Metric | Definition | Target |
|---|---|---|
| **Outdated-law rate** | Share of answered questions that rely on a version not in force on the event date | 2% or less |
| Retrieval recall | Share of required provisions sent to the model | 90% or more |
| Answer correctness | Has every required fact and no forbidden claim | 80% or more |
| Claim support | Share of claims supported by their quote | 95% or more |
| Correct declines | Share of unsupported questions declined | 90% or more |
| Wrong declines | Share of answerable questions declined | 10% or less |
| Correct follow-ups | Share of missing-fact questions where it asks for the right fact | 85% or more |
| Taglish gap | Correctness difference on the 40 pairs | 5 points or less |
| Latency | 95th percentile, full answer, with the app already awake | 15 seconds or less |
| Tokens | Average per answer, input and output | 5,500 or less |
| Cost | Total money spent | $0 |

The citation check blocks outdated quotes, so the outdated-law rate must also count claims in the answer text that match an outdated rule. Measure it with the check turned off as well, to show what the check contributes.

Report 95% confidence intervals. With 100 test questions, small differences are noise.

### Checking the judge

Code scores retrieval, citations, dates, and declines. An LLM judge scores correctness and claim support only.

The owner labels 50 development-set answers without seeing the judge's scores. If Cohen's kappa is below 0.7, revise the judge prompt and test it on 50 newly labeled answers. If it still falls short, report human labels for those metrics.

### Experiments

Run these on the development set, adding one change at a time:

1. The model alone, with no legal text
2. Vector search only
3. Add keyword search
4. Add the date and status filter
5. Add cross-references
6. Add a reranker

The first experiment shows how much the model already knows and how often it cites outdated law from memory.

Compare retrieval metrics for all search variants. These run on the owner's PC with no model limits. Score full answers only for experiments 1, 2, and the best retrieval setup, because each full answer uses the daily limit. Use the test set only for the final baseline and release comparison.

### Working within the daily limit

- Save every model response, so an interrupted run continues where it stopped and an unchanged question is never sent twice.
- Use a fixed set of 20 development questions for routine full-answer checks. That fits in one day.
- Expect about two days for all 60 development questions and three days for the 100 test questions. The runs need no supervision.
- Finish the main evaluation before launch, because the public demo uses the same limit.

### Continuous checks

- Every pull request runs unit tests and the development-set retrieval evaluation. It fails if recall drops by more than 3 points or any outdated version passes the filter.
- A manually started job runs the 20 full-answer questions, because it uses the daily limit.
- GitHub Actions runs these checks free for a public repository.
- Pull requests from forks never receive the API key.

## App

The site is called Artikulo. Its design is in [2026-12-27-artikulo-site-design.md](2026-12-27-artikulo-site-design.md). It has these pages in Tagalog and English:

- **Ask:** a question box with an optional last day of work, and the nine dismissal articles
- **Answer:** the explanation beside the law, with the words it relies on marked
- **The law:** every article on its own page, found by its old or new number, without AI
- **Get help:** how to reach DOLE and what to prepare
- **About:** what the site covers, how it works, and privacy

Every page shows the date the laws were last checked and says that this is legal information and not legal advice.

A later page shows the evaluation results, experiments, and real failures.

The app must work on a phone and with a keyboard and screen reader.

If the wage data was last checked more than 60 days ago, wage answers show a warning. Updates are manual: check NWPC monthly, edit the manifest, then rerun ingestion and the evaluation.

## Deployment, limits, and privacy

- **Stack:** Python, FastAPI, SQLite, and server-rendered pages in one Docker container. **[call]** The corpus is small and read-only, so the search index ships inside the container and no database server is needed.
- **Hosting:** Render's free web service, with no payment card on the account. It has 512 MB of memory, sleeps after 15 idle minutes, and takes about a minute to wake. Without a card, Render [suspends free services](https://render.com/docs/free) that exceed the monthly limits instead of billing.
- **Memory risk:** nobody has measured whether the embedding model fits in 512 MB with the app. Test this in the first build step with a local container limited to 512 MB, then confirm it on Render. If it does not fit, the live app uses keyword search with the English rewrite, and the README reports scores for that setup.
- **Sleeping:** the README links to a short screen recording for visitors who do not want to wait for the app to wake.
- **Public limits:** 5 questions per visitor per day, one question processed at a time, and 26 AI calls a day for everyone together.
- **When the daily limit is reached or the credits run out:** search still works and shows the matching legal text without a written answer.
- **Privacy:** logs keep timing, token counts, provision IDs, and outcome, without question text. Each request tells Gemini not to add it to the project's logs. The page asks people not to enter names and explains that questions go to another company's AI.

## Testing

Automated tests cover article parsing, old-to-new number mapping, cross-reference resolution, date boundaries, suspended wage orders, quote checking, the follow-up limit, the token budget, and the switch to search-only mode when the daily limit is reached.

Date tests include the day before and the day of each law change. The NCR-28 change on September 26, 2026 is one of them.

## Build order

1. Parse the dismissal articles from the DOLE edition. Test the embedding model in a local container limited to 512 MB, and try 10 Taglish questions on the model.
2. Write 30 development questions and score vector-only search.
3. Add versions, the date filter, keyword search, and cross-references.
4. Add question understanding, answers, and citation checks.
5. Obtain the wage and leave sources, extend coverage, then finish all 160 questions.
6. Validate the judge and run the experiments.
7. Build the pages, limits, and privacy controls, then deploy.
8. Run the test set once for release and write the README.

Each step should end with something that runs. If time runs short, dismissal alone is a complete project.

## README order

Results table, live demo link, one outdated-law example before and after, architecture, experiments, failure analysis, limitations, and setup steps.

## Left to the builder

Library choices, repo layout, prompt wording, the second embedding model to compare, and visual design.
