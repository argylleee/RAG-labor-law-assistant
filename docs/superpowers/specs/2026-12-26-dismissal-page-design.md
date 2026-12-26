# Dismissal question page: design

Date: 2026-12-26
Status: approved 2026-12-26. Look and page structure replaced by [Artikulo](2026-12-27-artikulo-site-design.md) on 2026-12-27.
Parent: [Philippine labor law assistant](2026-12-25-ph-labor-law-rag-design.md), step 7 of its build order, for dismissal only.
Mockup: [2026-12-26-dismissal-page-mockup.html](2026-12-26-dismissal-page-mockup.html). It is the reference for layout, color and type.

Items marked **[call]** are choices made while writing this document. The project owner has not confirmed them.

## Purpose

A worker in the Philippines who lost a job opens this page on a phone, writes what happened in English or Taglish, and sees what the Labor Code says. The exact words of the law stay visible, with the article number large enough to quote to HR or DOLE.

## Goals

1. Show every result the backend can return: an answer, a follow-up question, matching articles without an answer, an article lookup, and a refusal.
2. Use words that a person with no technical background understands.
3. Work on a 320 px wide phone, with a keyboard, with a screen reader, and without JavaScript.
4. Keep the free limits from being used up by one browser.

## Non-goals

- Deploying. The page is built and measured locally.
- Wages, leave, and the work location box from the parent design. Dismissal rules are national and the backend does not use a location.
- The evaluation results page, because there are no results yet.
- Dark mode. The paper colors carry meaning.
- Accounts, saved questions, and analytics.

## What would make this a failure

- Someone reads the app's explanation as the law, or the law as the app's explanation.
- A repealed article looks current.
- The page shows a "quote" that is not in the law.
- A question ends up in a log, a URL or a shared phone's cache.

## Approaches

| Approach | Trade-off |
|---|---|
| **Server-rendered pages with FastAPI and Jinja (chosen)** | Both are already installed. Nothing to build, works without JavaScript. Each question is a full page load |
| Separate JavaScript front end | Smoother updates, but adds a build step, a second set of dependencies, and a slower first load on a phone |

The parent design already chose server-rendered pages.

## Look

The idea is a carbon-copy office form. Color shows who is speaking.

| Name | Value | Use |
|---|---|---|
| Carbon | `#20307a` | Page background, button, typed text |
| Deep carbon | `#172259` | Law text on yellow, button hover |
| Ink | `#161b33` | Text on white and pink |
| White | `#ffffff` | The form, and the app's explanation |
| Yellow | `#ffe57a` | Exact law text, and nothing else |
| Pink | `#f8c3cd` | No written answer |

- Besley 800 for the headline and article numbers. Libre Franklin 400 to 800 for everything else. Both use the SIL Open Font License. The app serves the files itself, about 48 KB in total, so no visitor data goes to a font host.
- On wide screens the answer is a spread: explanation on white, law on yellow, one row per point. On phones each point sits directly above its law.

## Behavior

### Asking

- One form at `/`: the question (required, up to 1,000 characters) and the last day of work (optional).
- Three example links fill in the question. They use `/?example=1`, so no question text is ever in a URL.
- The note under the question reads: "Please leave out names and company names. This service uses AI to write the answer, and AI can make mistakes. To do this, your question is sent to another company's AI. We do not save your question."
- After pressing the button, the button reads "Checking the law" and cannot be pressed twice. This is the only script on the page.

### Results

| Result | What the page shows |
|---|---|
| Answer | The short answer, then each point beside its quote, then what the answer assumes |
| Follow-up | The question as the headline, with a reply box. The form carries the original question and the date the visitor typed, so the server stores nothing |
| Matching articles, no answer | Pink sheet with the reason, then the articles |
| Article lookup | The articles with that number. The page explains that the Labor Code was renumbered in 2015, so one number can mean two articles |
| Refusal | Pink sheet with the reason, and no articles, because showing them would suggest that they apply **[call]** |

- Each article shows its current number, its former number when there is one, its title, its status with the date, and a link to the source, all visible without a tap. The status comes before the text, so repealed law never looks current. The whole text opens on tap. The source opens in a new tab, so the answer is not lost.
- An article that is no longer in force says so in words, with the date it ended.
- The quote on the page is cut from the stored law text. The backend check ignores capital letters and spacing, so the model's own copy may differ slightly from the law. The page shows whole sentences, because a quote can stop before a condition such as "except for a just cause". A list item is shown with the line that opens the list, such as "It shall be unlawful".
- The page shows the date the law was applied for, so a visitor can notice a wrong date.
- Without a written answer, at most five articles are shown, with "These articles may be related. Not all of them apply to you."
- An error keeps what the person typed.

### Limits

- 5 submissions per browser per day, by Philippine date. A follow-up reply counts as one, and the reply to the fifth question is still accepted. A question that the AI could not take does not count, and the page has a "Try again" button for it.
- The count is kept in a cookie, and not by IP address. **[call]** Many mobile users in the Philippines share one address, so an address limit could lock out strangers. Clearing cookies gets around it. A cap of 26 AI calls a day for everyone together protects the credits.
- One question runs at a time. A second visitor sees "Someone else's question is being checked. Please try again in a minute." This does not use up one of their 5.
- Requests over 20,000 bytes are refused.

### Words

Messages from the backend change to plain language:

| Case | New message |
|---|---|
| Out of scope | "This service only covers losing your job under the Philippine Labor Code. Another law, a DOLE order or a court ruling may apply to your question." |
| Wages or leave | "This service only covers losing your job. It cannot answer questions about pay or leave yet." |
| Law does not settle it | "The Labor Code articles in this service do not clearly answer your question. Another law, a DOLE order or a court ruling may apply." |
| Daily limit | "We have reached the limit for written answers for now. Please try again later." |
| AI not available | "We cannot write an answer right now. Please try again later." |
| Citation check failed | "We wrote an answer but could not match it to the exact words of the law, so we are not showing it." |
| No article found | "We did not find a matching article. Asking in English may help." |

### Privacy and safety

- Questions travel only in the body of a POST request, which the server does not log.
- Pages with a question are sent with `Cache-Control: no-store`, for people on shared phones.
- A content security policy allows only the app's own styles, fonts and script.

## Constraints

- No new Python dependency.
- The container stays under 420,000,000 bytes at 512 MB and 0.1 CPU, now with the search index loaded.
- "Today" is the date in the Philippines (UTC+8), because the host runs on UTC.

## Known limits

- The citation check covers quotes. It does not check the app's own explanation, so the evaluation has to measure that.
- Written answers can only be tested with fake replies until there is a Gemini key.
- A fluent Tagalog speaker should check the headline and the example question.

## Left to the builder

Template structure, class names, and test layout.
