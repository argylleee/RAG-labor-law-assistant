"""The dated provisions of the Labor Code. `data/provisions.json` is the app's only copy of the law."""

import json
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from itertools import combinations
from pathlib import Path


class Status(StrEnum):
    IN_FORCE = "in_force"
    REPEALED = "repealed"
    SUPERSEDED = "superseded"
    SUSPENDED = "suspended"


ENDED = (Status.REPEALED, Status.SUPERSEDED)  # these have an end date


@dataclass(frozen=True)
class Provision:
    provision_id: str  # "lc-297", or "lc-old-130" for an article that has only a former number
    title: str
    current_number: int | None
    former_number: str | None
    text: str
    effective_from: date
    effective_to: date | None  # first day it no longer applies
    status: Status
    status_source: str
    status_checked_on: date
    source_title: str
    source_url: str
    references: tuple[str, ...]

    def in_force_on(self, day: date) -> bool:
        return (
            self.status != Status.SUSPENDED
            and self.effective_from <= day
            and (self.effective_to is None or day < self.effective_to)
        )

    def label(self) -> str:
        ended = self.status.value if self.status in ENDED else None
        if self.current_number is None:
            label = f"Labor Code, former Article {self.former_number}"
            return f"{label} ({ended})" if ended else label
        notes = [f"formerly {self.former_number}"] if self.former_number else []
        if ended:
            notes.append(ended)
        label = f"Labor Code, Article {self.current_number}"
        return f"{label} ({', '.join(notes)})" if notes else label


class CorpusError(Exception):
    pass


def validate(provisions: list[Provision]) -> None:
    ids = {p.provision_id for p in provisions}
    for p in provisions:
        if not p.text.strip():
            raise CorpusError(f"{p.provision_id}: empty text")
        if p.status in ENDED and p.effective_to is None:
            raise CorpusError(f"{p.provision_id}: {p.status.value} without an end date")
        if unknown := set(p.references) - ids:
            raise CorpusError(f"{p.provision_id}: unknown references {sorted(unknown)}")
    # Versions of one article share an id and must not overlap. Two ids must not share a number.
    for a, b in combinations(provisions, 2):
        if a.provision_id == b.provision_id:
            if a.effective_from < (b.effective_to or date.max) and b.effective_from < (
                a.effective_to or date.max
            ):
                raise CorpusError(f"{a.provision_id}: versions overlap")
        elif a.current_number is not None and a.current_number == b.current_number:
            raise CorpusError(f"article {a.current_number}: used by two provisions")


def _provision(entry: dict) -> Provision:
    end = entry["effective_to"]
    return Provision(
        **entry
        | {
            "effective_from": date.fromisoformat(entry["effective_from"]),
            "effective_to": date.fromisoformat(end) if end else None,
            "status": Status(entry["status"]),
            "status_checked_on": date.fromisoformat(entry["status_checked_on"]),
            "references": tuple(entry["references"]),
        }
    )


def load_corpus(path: Path) -> list[Provision]:
    try:
        provisions = [_provision(e) for e in json.loads(path.read_text(encoding="utf-8"))]
    except (KeyError, TypeError, ValueError) as error:
        raise CorpusError(f"{path}: {error!r}") from error
    validate(provisions)
    return provisions
