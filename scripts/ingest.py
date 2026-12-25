"""Builds data/provisions.json from the two downloaded sources and the reviewed data files."""

import hashlib
import json
import re
import sys
from datetime import date
from pathlib import Path

from laborlaw.corpus import CorpusError, Provision, Status, validate
from laborlaw.dole_pdf import RawArticle, apply_corrections, body_text, split_articles

ROOT = Path(__file__).parents[1]
NUMBER = r"\d+(?:-[A-Z]\b)?"
# Numbers, ranges, and relative forms such as "the next preceding article".
CITATION = re.compile(
    r"\b(?:(?:(?:immediately|next)\s+)?(?:preceding|succeeding|following)(?:\s+\w+)?\s+articles?\b"
    rf"|art(?:icles?|s?\.)\s*{NUMBER}(?:\s*(?:,|and|or|to|-|–)\s*{NUMBER})*)",
    re.IGNORECASE,
)


def read_data(root: Path, name: str):
    return json.loads((root / "data" / name).read_text(encoding="utf-8"))


def checked_file(root: Path, source: dict) -> Path:
    path = root / source["file"]
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != source["sha256"]:
            raise CorpusError(f"{source['file']}: SHA-256 differs from data/manifest.json")
    return path


def lawphil_article(page: str, number: str) -> tuple[str, str]:
    """Title and text of one article on Lawphil's page: its paragraphs up to the next heading."""
    match = re.search(
        rf"<b>Article {number}\.</b>\s*<i>(.*?)</i>(.*?)(?=<b>Article |<p align=\"center\">)",
        page,
        re.DOTALL,
    )
    if not match:
        raise CorpusError(f"Lawphil page: Article {number} not found")
    paragraphs = [" ".join(re.sub(r"<[^>]+>", "", p).split()) for p in match[2].split("</p>")]
    return match[1].strip(" ."), "\n".join(p for p in paragraphs if p)


def by_article(entries: list[dict], numbers: set[int]) -> dict[int, dict]:
    found: dict[int, dict] = {}
    for entry in entries:
        for number in entry.get("articles", []):
            if number not in numbers or number in found:
                raise CorpusError(f"amendments.json: article {number} is unknown or listed twice")
            found[number] = entry
    return found


def citations(text: str) -> list[str]:
    return list(dict.fromkeys(CITATION.findall(text)))


def resolve_references(articles: list[RawArticle], decisions: list[dict]) -> dict:
    """Prints both readings of every cited number, then applies the reviewed decision.

    The result is keyed by article number, or "old-131" for an article with only a former number.
    """
    numbered = [a for a in articles if a.number is not None]
    current = {str(a.number): f"{a.number} {a.title}" for a in numbered}
    former = {a.former_number: f"{a.number} {a.title}" for a in numbered if a.former_number}
    open_decisions: dict[tuple, dict] = {}
    for d in decisions:
        if (key := (d["article"], d["cites"])) in open_decisions:
            raise CorpusError(f"article {key[0]}: two decisions for {key[1]!r}")
        open_decisions[key] = d

    references: dict = {}
    for article in articles:
        name = article.number or f"old-{article.former_number}"
        for cited in citations(article.text):
            print(f"Article {name} cites {cited}")
            for n in re.findall(r"\d+(?:-[A-Z])?", cited):
                print(f"  {n} as current number: {current.get(n, '-')}")
                print(f"  {n} as former number: {former.get(n, '-')}")
            decision = open_decisions.pop((name, cited), None)
            if decision is None:
                raise CorpusError(f"article {name}: no decision for {cited!r}")
            found = references.setdefault(name, [])
            found += [r for r in decision["resolves_to"] if r not in found]
    if open_decisions:
        raise CorpusError(f"references.json: {list(open_decisions)} matches no citation")
    return references


def footnotes(entries: list[dict], numbers: set[int]) -> tuple[dict, dict]:
    """DOLE's footnotes that question an article: the notes for each, and what ends it."""
    notes: dict[int, list[str]] = {}
    ends: dict[int, dict] = {}
    for entry in entries:
        for number in entry["articles"]:
            if number not in numbers or ("effect" in entry and number in ends):
                raise CorpusError(
                    f"amendments.json: footnote {entry['footnote']}, article {number}"
                )
            notes.setdefault(number, []).append(
                f"DOLE footnote {entry['footnote']}: {entry['note']}"
            )
            if "effect" in entry:
                ends[number] = entry
    return notes, ends


def build(root: Path = ROOT, body: str | None = None) -> str:
    """The text of provisions.json. `body` is the PDF's text, if the caller has read it."""
    manifest = read_data(root, "manifest.json")
    amendments = read_data(root, "amendments.json")
    laws = amendments["laws"]
    dole, lawphil = manifest["sources"]["dole"], manifest["sources"]["lawphil"]
    pdf = checked_file(root, dole)
    page = checked_file(root, lawphil).read_text(encoding="cp1252")

    articles = split_articles(body_text(pdf) if body is None else body)
    articles = apply_corrections(articles, read_data(root, "corrections.json"))
    numbers = {a.number for a in articles}
    amended = by_article(amendments["amended"], numbers)
    repealed = by_article(amendments["repealed"], numbers)
    partly = by_article(amendments["partly_repealed"], numbers)
    footnoted, ended = footnotes(amendments["footnoted"], numbers)
    old = []  # repealed articles that have only a former number, with their repeal
    for entry in amendments["repealed"]:
        for former in entry.get("former_articles", []):
            title, text = lawphil_article(page, former)
            old.append((RawArticle(None, former, title, text), entry))
    references = resolve_references(
        articles + [a for a, _ in old], read_data(root, "references.json")
    )

    start = date.fromisoformat(manifest["code_effective"])
    checked = date.fromisoformat(manifest["status_checked_on"])

    def approved(law: str) -> date:
        return date.fromisoformat(laws[law]["approved"])

    def provision(a: RawArticle, source: dict, repeal: dict | None) -> Provision:
        change = amended.get(a.number)
        begin = approved(change["law"]) if change else start
        # A footnote can end an article long before a later law repeals it.
        causes = [c for c in (ended.get(a.number), repeal) if c]
        cause = min(causes, key=lambda c: approved(c["law"]), default=None)
        end = approved(cause["law"]) if cause else None
        status = Status(cause.get("effect", "repealed")) if cause else Status.IN_FORCE
        notes = footnoted.get(a.number, [])
        if cause:
            since = (
                f"approval of {change['law']} ({begin})"
                if change
                else f"the day the Code took effect ({begin})"
            )
            said = [
                f"{c['law']}, Section {c['section']} repealed this article."
                for c in causes
                if "section" in c
            ]
            text_from = f"Text from {source['title']}"
            text_from += f", {change['note']}." if change else "."
            parts = said + notes
            effect = (
                "immediately"
                if laws[cause["law"]].get("takes_effect") == "immediately"
                else "15 days after its publication, on a date not confirmed here"
            )
            parts.append(
                f"Start date: {since}. End date: approval of {cause['law']} ({end}), which took "
                f"effect {effect}."
            )
            parts.append(text_from)
        elif change:
            parts = [f"{source['title']}: {change['note']}. Date shown is the law's approval date."]
            parts += notes
        else:
            silent = "" if notes else ": no amending law in its footnotes"
            parts = [f"{source['title']}{silent}. Date shown is the date the Code took effect."]
            parts += notes
        if part := partly.get(a.number):
            parts.append(part["note"])
        return Provision(
            provision_id=f"lc-{a.number}" if a.number else f"lc-old-{a.former_number}",
            title=a.title,
            current_number=a.number,
            former_number=a.former_number,
            text=a.text,
            effective_from=begin,
            effective_to=end,
            status=status,
            status_source=" ".join(parts),
            status_checked_on=checked,
            source_title=source["title"],
            source_url=source["url"],
            references=tuple(references.get(a.number or f"old-{a.former_number}", ())),
        )

    provisions = [provision(a, dole, repealed.get(a.number)) for a in articles]
    provisions += [provision(a, lawphil, entry) for a, entry in old]

    validate(provisions)
    provisions.sort(key=lambda p: (p.current_number is None, p.current_number or 0, p.provision_id))
    # vars() keeps the field order. Dates become ISO text, and Status is already text.
    return (
        json.dumps([vars(p) for p in provisions], indent=1, ensure_ascii=False, default=str) + "\n"
    )


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        built = build()
    except (CorpusError, ValueError, OSError) as error:
        sys.exit(f"ingest stopped: {error}")
    (ROOT / "data/provisions.json").write_bytes(built.encode())
    print(f"wrote {len(json.loads(built))} provisions")


if __name__ == "__main__":
    main()
