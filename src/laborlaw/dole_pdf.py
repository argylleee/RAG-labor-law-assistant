"""Turns DOLE's Labor Code PDF into articles. The app quotes this text as law."""

import html
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path

from pypdf import PageObject, PdfReader

# Legal text is 9.5pt. Page numbers are 8, footnotes 5.5, footnote markers 6 and 3.5.
MIN_SIZE, MAX_SIZE = 9, 16

# Lines that end the article above them and are not law.
HEADING = re.compile(
    r"PRELIMINARY TITLE|(Book|Title|Chapter) (One|Two|Three|Four|Five|Six|Seven|[IVX]+(-A)?) *[–-]"
    r"|Done in the City of Manila"
)
ARTICLE = re.compile(r"ART\. *(\d[\d ]*)\.")
FIRST_LINE = re.compile(r"(?:\[([^\]]*)\])?(?:(.*?)–)?(.*)", re.DOTALL)  # [former] title – text
LIST_ITEM = re.compile(r"\(?([a-z]{1,4}|\d{1,2})\) |\d\. ")


@dataclass(frozen=True)
class RawArticle:
    number: int
    former_number: str | None  # text, because some are lettered, such as "245-A"
    title: str
    text: str


def page_fragments(page: PageObject) -> tuple[list[tuple], list[tuple]]:
    """A page's (y, x, text) fragments: those kept as law, in content order, and those dropped."""
    fragments: list[tuple] = []  # (size, y, x, text)

    def visit(text, cm, tm, font, size):
        text = text.replace("\n", "")
        if text:
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            fragments.append((round(size * abs(tm[3] * cm[3]), 1), y, x, text))

    page.extract_text(visitor_text=visit)
    legal_ys = [
        y for size, y, _, text in fragments if MIN_SIZE <= size <= MAX_SIZE and text.strip()
    ]
    kept: list[tuple] = []
    dropped: list[tuple] = []
    for size, y, x, text in fragments:
        # Article 110 sets one word, "monetary", in 8pt in the middle of a line.
        small_word = (
            size < MIN_SIZE
            and re.search("[A-Za-z]", text)
            and any(abs(y - other) <= 3 for other in legal_ys)
        )
        keep = MIN_SIZE <= size <= MAX_SIZE or small_word
        (kept if keep else dropped).append((y, x, text))
    return kept, dropped


def body_text(pdf: Path) -> str:
    """The text set in legal-text sizes and any smaller word inside it, one printed line per line, blank line between paragraphs."""
    out: list[str] = []
    for page in PdfReader(pdf).pages:
        lines: list[list] = []  # [y, x, text]
        for y, x, text in page_fragments(page)[0]:
            if not lines or abs(lines[-1][0] - y) > 3:
                lines.append([y, x, ""])
            # Fragments carry their own spaces. Adding more would split words.
            lines[-1][2] += text
        lines = [line for line in lines if line[2].strip()]
        margin = min((x for _, x, _ in lines), default=0)
        previous_y = None
        for y, x, text in lines:
            indent = x - margin
            # Lines are 12pt apart, paragraphs 21pt. A new page has no gap, only the indent.
            # An indent of 50 or more is a row of the disability schedule.
            starts = indent >= 50 or (indent >= 15 if previous_y is None else previous_y - y >= 17)
            if starts:
                out.append("")
            out.append(text.strip())
            previous_y = y
    return "\n".join(out)


def split_articles(text: str) -> list[RawArticle]:
    blocks: list[tuple[int, list[str]]] = []  # article number, its paragraphs
    paragraphs = None  # None outside an article
    new_paragraph = False
    for line in text.split("\n"):
        line = " ".join(line.split())
        if not line:
            new_paragraph = True
        elif match := ARTICLE.match(line):
            paragraphs = [line[match.end() :].strip()]
            blocks.append((int(match[1].replace(" ", "")), paragraphs))
            new_paragraph = False
        elif HEADING.match(line):
            paragraphs = None
        elif paragraphs is not None:
            previous = paragraphs[-1]
            if new_paragraph or (
                LIST_ITEM.match(line) and previous.endswith((":", ";", "; and", "; or"))
            ):
                paragraphs.append(line)
            elif re.search(r"\w-$", previous):  # a compound broken at its hyphen
                paragraphs[-1] += line
            else:
                paragraphs[-1] += " " + line
            new_paragraph = False

    articles = []
    for number, paragraphs in blocks:
        former, title, body = FIRST_LINE.match("\n".join(paragraphs)).groups()
        former = (former or "").replace(" ", "")
        if title is None:  # Article 310 has no dash: its title opens the sentence.
            title = body
        articles.append(
            RawArticle(
                number,
                former or None,
                " ".join(title.split()).rstrip(" ."),
                body.strip(),
            )
        )
    return articles


def build_vocabulary(lawphil: Path) -> set[str]:
    """Words of Lawphil's copy of PD 442, plus what DOLE prints whole and Lawphil lacks."""
    page = lawphil.read_text(encoding="cp1252")
    page = re.sub(r"(?is)<(script|style).*?</\1>|<[^>]+>", "", page)
    words = {word.lower() for word in re.findall(r"[A-Za-z]+", html.unescape(page))}
    # Article 129 prints "house helper". Lawphil has neither word, only "househelper".
    return words | {"house", "helper"}


def _splits(text: str, vocabulary: set[str]) -> Iterator[re.Match]:
    """Pairs that read as one broken word: "lo nger", or "labor -saving"."""

    def known(word: str) -> bool:
        word = word.lower()
        return word in vocabulary and (len(word) > 1 or word in ("a", "i"))

    # shortcut: finds words broken once. Join repeatedly if a PDF breaks one word twice.
    end = 0
    for match in re.finditer(r"(?<![A-Za-z])(?=(([A-Za-z]+)( -| )([A-Za-z]+)))", text):
        _, first, gap, second = match.groups()
        if match.start() < end:
            continue
        if gap == " -" or (
            (first + second).lower() in vocabulary and not (known(first) and known(second))
        ):
            end = match.end(1)
            yield match


def repair_words(text: str, vocabulary: set[str]) -> str:
    for match in reversed(list(_splits(text, vocabulary))):
        _, first, gap, second = match.groups()
        joined = first + ("-" if gap == " -" else "") + second
        text = text[: match.start()] + joined + text[match.end(1) :]
    return text


def suspect_splits(text: str, vocabulary: set[str]) -> list[str]:
    return [match[1] for match in _splits(text, vocabulary)]


def apply_corrections(articles: list[RawArticle], corrections: list[dict]) -> list[RawArticle]:
    """Each entry has `article`, `find`, `replace` and, for a title, `"field": "title"`."""
    by_number = {article.number: article for article in articles}
    for entry in corrections:
        number, field = entry["article"], entry.get("field", "text")
        article = by_number.get(number)
        found = getattr(article, field).count(entry["find"]) if article else 0
        if found != 1:
            raise ValueError(f"article {number}: {entry['find']!r} matches {found} times, not once")
        fixed = getattr(article, field).replace(entry["find"], entry["replace"])
        by_number[number] = replace(article, **{field: fixed})
    return list(by_number.values())
