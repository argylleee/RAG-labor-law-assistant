# Artikulo

A free, open source website that answers English and Taglish questions about dismissal under the Philippine Labor Code. It shows each answer beside the exact words of the law.

This is legal information, not legal advice.

The code is MIT licensed. The license does not cover the legal text.

## Pages

The site is in Tagalog and English.

- `/` asks a question and shows the answer.
- `/law` lists all 319 articles, and `/law/297` shows one. Search accepts numbers from before and after the 2015 renumbering. These pages do not use AI.
- `/help` explains how to reach DOLE.
- `/about` explains what the site covers and how it handles questions.

## Run it

```
docker build -t laborlaw .
docker run --rm -p 8000:8000 laborlaw
```

Then open http://localhost:8000. Written answers need a Gemini API key: put `GEMINI_API_KEY=...` in a file named `.env` and add `--env-file .env` to the second command. Without a key, the page shows the matching articles and no written answer.

Use a key from a Google Cloud project with billing turned on. Without billing, Google may use the questions to improve its products and let people read them. The app cannot tell the two apart. The monthly credits of a Google AI Pro plan can pay for the calls. Keep auto-reload off so that spending stops when the credits run out.

The app makes at most 26 AI calls a day, about 13 questions (`AI_CALLS_PER_DAY` in `src/laborlaw/settings.py`). The count restarts with the app.

Each visitor can ask 5 questions a day, counted in a cookie. The app checks one question at a time and does not save or log questions.

## Free hosting limits

The target host has 512 MB of memory and about 0.1 CPU. Vector search stays on only if the container stays up, peaks under 420,000,000 bytes and embeds one short query in under 3,000 ms.

On 2026-12-26 a local container with these limits peaked at 285,655,040 bytes after three questions without an API key, embedded the query in 99 ms and took about 40 seconds to start. `USE_VECTORS` in `src/laborlaw/settings.py` therefore stays `True`. This has not been confirmed on the real host. To measure it again:

```bash
docker build -t laborlaw .
docker run -d --name mem --memory=512m --memory-swap=512m --cpus=0.1 -p 8000:8000 laborlaw
curl -s localhost:8000/healthz
docker exec mem cat /sys/fs/cgroup/memory.peak
```
