"""What a store needs to match the 0.8.0 model (bead seeds-tgh2).

``seeds doctor`` prints these piles in its Conformance section. Each pile is
a set of seeds, the reason they are in it, and the command a person runs to
review or fix them. Nothing here writes, and no pile suggests ``seeds
resolve``: a Khan review found that such a pile would resolve seeds that
still hold open items under a variant heading.

The rules come from the modules that own them, so a pile cannot disagree with
the command it names: the resolve gate (:mod:`seeds.gate`) for the blocked,
stale-question, ruling and heading piles, and :mod:`seeds.migrate` for the
``exploring`` and trellis piles.

"Open" means not terminal (captured, exploring or deferred), as in the rest
of ``seeds doctor``.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from seeds.gate import (
    CHILD,
    QUESTION,
    resolution_blockers,
    ruled_lines,
    unseen_open_question_headings,
)
from seeds.migrate import (
    TRELLIS_TAG,
    is_trellis_by_resolution,
    migrated_copy,
)
from seeds.models import RelationType, SeedType, get_parent_id, now_utc
from seeds.store import is_terminal

if TYPE_CHECKING:
    from seeds.seedfile import SeedRecord
    from seeds.store import Store

CONFORMANCE_CAP = 10
"""How many seeds ``seeds doctor`` lists for each pile without --all-ids."""


@dataclass(frozen=True)
class Item:
    """One seed in a pile, and one line of detail about why it is there."""

    seed_id: str
    detail: str


@dataclass
class Pile:
    """One kind of non-conformance: what it is, its seeds, and the command."""

    title: str
    command: str
    items: list[Item] = field(default_factory=list)
    summary: str = ""


def _days(now: datetime, then: datetime) -> int:
    return (now - then).days


def blocked_terminal(store: Store, records: list[SeedRecord]) -> Pile:
    """Terminal seeds that the resolve gate would refuse to resolve today."""
    pile = Pile(
        "Terminal seeds the resolve gate would block",
        "seeds show <id>, then seeds answer or seeds abandon each blocker, "
        "or seeds reopen <id>",
    )
    for record in records:
        if not is_terminal(record):
            continue
        blockers = resolution_blockers(store, record)
        if blockers:
            count = len(blockers)
            noun = "item" if count == 1 else "items"
            pile.items.append(
                Item(record.id, f"{record.status.value}, {count} open {noun}")
            )
    return pile


def unattached_questions(records: list[SeedRecord]) -> Pile:
    """Open question seeds with no ``questions`` edge and no dotted parent."""
    pile = Pile(
        "Open question seeds attached to no seed",
        "seeds show <id>",
    )
    for record in records:
        if record.seed_type != SeedType.QUESTION.value or is_terminal(record):
            continue
        if get_parent_id(record.id) is not None:
            continue
        if any(e.rel_type is RelationType.QUESTIONS for e in record.relationships):
            continue
        pile.items.append(Item(record.id, record.title))
    return pile


def stale_questions(
    store: Store, records: list[SeedRecord], now: datetime | None = None
) -> Pile:
    """Open question seeds that block an open parent, oldest first.

    "Stale" has no threshold: every such question seed is listed, sorted by
    the days since it last changed (``updated_at``), and the age is shown. A
    question seed blocks as a ``questions`` edge or as a dotted child, as the
    gate reads it.
    """
    now = now or now_utc()
    blocks: dict[str, list[str]] = {}
    by_id = {record.id: record for record in records}
    for record in records:
        if is_terminal(record):
            continue
        for blocker in resolution_blockers(store, record):
            if blocker.kind not in (QUESTION, CHILD):
                continue
            question = by_id.get(blocker.seed_id)
            if question is None or question.seed_type != SeedType.QUESTION.value:
                continue
            blocks.setdefault(question.id, []).append(record.id)
    ordered = sorted(blocks, key=lambda seed_id: (by_id[seed_id].updated_at, seed_id))
    pile = Pile(
        "Open question seeds that block an open parent (oldest first)",
        "seeds answer <id> or seeds abandon <id>",
    )
    ages = []
    for seed_id in ordered:
        age = _days(now, by_id[seed_id].updated_at)
        ages.append(age)
        parents = ", ".join(sorted(blocks[seed_id]))
        pile.items.append(Item(seed_id, f"{age}d unchanged, blocks {parents}"))
    if ages:
        parent_ids = {parent for names in blocks.values() for parent in names}
        pile.summary = (
            f"{len(parent_ids)} open parents; median "
            f"{statistics.median(ages):g} days unchanged"
        )
    return pile


def exploring_seeds(records: list[SeedRecord]) -> Pile:
    """Seeds whose status ``seeds migrate`` would change (``exploring``)."""
    pile = Pile("Seeds with the retired status exploring", "seeds migrate")
    for record in records:
        if migrated_copy(record).status is not record.status:
            pile.items.append(Item(record.id, record.title))
    return pile


def trellis_tags(records: list[SeedRecord]) -> tuple[Pile, Pile]:
    """Trellis seeds ``seeds migrate`` would change, and tags it leaves alone.

    The first pile uses the migration's own rule: a seed that is a trellis by
    its resolution and still has the ``trellis`` tag, or lacks the mark. The
    second lists ``trellis``-tagged seeds that are not trellises by their
    resolution. ``seeds migrate`` leaves those tags as they are.
    """
    moved = Pile(
        "Trellis seeds that keep the trellis tag instead of the mark",
        "seeds migrate",
    )
    left = Pile(
        "trellis-tagged seeds that are not trellises (left as a tag)",
        "seeds show <id>",
    )
    for record in records:
        if is_trellis_by_resolution(record):
            copy = migrated_copy(record)
            if copy.tags != record.tags or copy.marks != record.marks:
                moved.items.append(Item(record.id, record.title))
        elif TRELLIS_TAG in record.tags:
            left.items.append(Item(record.id, record.title))
    return moved, left


def open_with_ruling(records: list[SeedRecord]) -> Pile:
    """Open seeds whose body holds a dated RULED line, as the gate reads it."""
    pile = Pile("Open seeds whose body holds a ruling", "seeds show <id>")
    for record in records:
        if is_terminal(record):
            continue
        lines = ruled_lines(record.body)
        if lines:
            where = ", ".join(str(line) for line in lines)
            pile.items.append(Item(record.id, f"RULED on body line {where}"))
    return pile


def variant_headings(records: list[SeedRecord]) -> Pile:
    """Open seeds with headings that may hold open questions the gate cannot see.

    The match is broad on purpose: it also catches analysis and option sections
    labelled "(not ruled)". Narrowing it was measured to drop real question
    sections (seeds-tl6z), so the advice asks for a look instead of a rename.
    """
    pile = Pile(
        "Open seeds with headings that may hold open questions the gate cannot see",
        "seeds show <id>; if the section lists open questions, move them under"
        " ## Open questions. Leave analysis and option sections as they are",
    )
    for record in records:
        if is_terminal(record):
            continue
        headings = unseen_open_question_headings(record.body)
        if headings:
            line, text = headings[0]
            more = f" (+{len(headings) - 1} more)" if len(headings) > 1 else ""
            pile.items.append(Item(record.id, f"line {line}: {text}{more}"))
    return pile


def conformance_piles(store: Store) -> list[Pile]:
    """Every pile, in the order ``seeds doctor`` prints them."""
    records = sorted(store.all(), key=lambda record: record.id)
    moved, left = trellis_tags(records)
    return [
        blocked_terminal(store, records),
        unattached_questions(records),
        stale_questions(store, records),
        exploring_seeds(records),
        moved,
        left,
        open_with_ruling(records),
        variant_headings(records),
    ]
