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
CITATION = re.compile(
    r"\bArt(?:icles?|s?\.)\s*\d+(?:-[A-Z]\b)?(?:\s*(?:,|and|or)\s*\d+(?:-[A-Z]\b)?)*"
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


def resolve_references(articles: list[RawArticle], decisions: list[dict]) -> dict[int, list[str]]:
    """Prints both readings of every cited number, then applies the reviewed decision."""
    current = {a.number: a.title for a in articles}
    former = {a.former_number: f"{a.number} {a.title}" for a in articles if a.former_number}
    open_decisions: dict[tuple, dict] = {}
    for d in decisions:
        if (key := (d["article"], d["cites"])) in open_decisions:
            raise CorpusError(f"article {key[0]}: two decisions for {key[1]!r}")
        open_decisions[key] = d

    references: dict[int, list[str]] = {}
    for article in articles:
        for cited in citations(article.text):
            print(f"Article {article.number} cites {cited}")
            for n in re.findall(r"\d+(?:-[A-Z])?", cited):
                as_current = f"{n} {current[int(n)]}" if n.isdigit() and int(n) in current else "-"
                print(f"  {n} as current number: {as_current}")
                print(f"  {n} as former number: {former.get(n, '-')}")
            decision = open_decisions.pop((article.number, cited), None)
            if decision is None:
                raise CorpusError(f"article {article.number}: no decision for {cited!r}")
            found = references.setdefault(article.number, [])
            found += [r for r in decision["resolves_to"] if r not in found]
    if open_decisions:
        raise CorpusError(f"references.json: {sorted(open_decisions)} matches no citation")
    return references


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
    references = resolve_references(articles, read_data(root, "references.json"))

    start = date.fromisoformat(manifest["code_effective"])
    checked = date.fromisoformat(manifest["status_checked_on"])

    def approved(law: str) -> date:
        return date.fromisoformat(laws[law]["approved"])

    def repeal_note(entry: dict) -> str:
        return (
            f"{entry['law']}, Section {entry['section']} repealed this article. "
            "Date shown is the law's approval date; the law took effect 15 days after its "
            "publication, on a date not confirmed here."
        )

    def provision(*, number, former, title, text, source, note, end) -> Provision:
        change = amended.get(number)
        return Provision(
            provision_id=f"lc-{number}" if number else f"lc-old-{former}",
            title=title,
            current_number=number,
            former_number=former,
            text=text,
            effective_from=approved(change["law"]) if change else start,
            effective_to=end,
            status=Status.REPEALED if end else Status.IN_FORCE,
            status_source=note,
            status_checked_on=checked,
            source_title=source["title"],
            source_url=source["url"],
            references=tuple(references.get(number, ())),
        )

    provisions = []
    for a in articles:
        if change := amended.get(a.number):
            note = f"{dole['title']}: {change['note']}. Date shown is the law's approval date."
        else:
            note = (
                f"{dole['title']}: no amending law in its footnotes. "
                "Date shown is the date the Code took effect."
            )
        end = None
        if repeal := repealed.get(a.number):
            end = approved(repeal["law"])
            earlier = f", {change['note']}" if change else ""
            note = f"{repeal_note(repeal)} Text from {dole['title']}{earlier}."
        if part := partly.get(a.number):
            note += f" {part['note']}"
        provisions.append(
            provision(
                number=a.number,
                former=a.former_number,
                title=a.title,
                text=a.text,
                source=dole,
                note=note,
                end=end,
            )
        )
    for entry in amendments["repealed"]:
        for former in entry.get("former_articles", []):
            title, text = lawphil_article(page, former)
            provisions.append(
                provision(
                    number=None,
                    former=former,
                    title=title,
                    text=text,
                    source=lawphil,
                    note=repeal_note(entry),
                    end=approved(entry["law"]),
                )
            )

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
