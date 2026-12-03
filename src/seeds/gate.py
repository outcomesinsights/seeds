"""The resolve gate: what still holds a seed open (bead seeds-29ml).

``resolved`` means the discussion is over (seeds-txeg, ruled 2026-12-02). So a
seed with open items must not become resolved by accident. One helper,
:func:`resolution_blockers`, names those items, and every path that makes a
seed resolved calls it BEFORE it writes anything: ``seeds resolve``,
``seeds trellis`` and ``seeds answer``. ``seeds blocked``, ``seeds ready`` and
``seeds show`` read the same helper through :meth:`seeds.store.Store.is_blocked`,
so the views and the gate agree.

Three kinds of item hold a seed open:

- a child whose status is ``captured`` or ``exploring``;
- a question seed on the seed's ``questioned-by`` edges whose status is
  ``captured`` or ``exploring``;
- an open-questions list in the body that no dated RULED line follows.

A deferred child or question seed does not block. Deferring is a decision
("not now"), so the parent's discussion can be over (Ryan, 2026-12-02).
``seeds abandon`` is not gated: abandoning ends a discussion without a ruling,
which is legitimate with open items.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from seeds.models import RelationType, SeedStatus

if TYPE_CHECKING:
    from seeds.seedfile import SeedRecord

OPEN_STATUSES = (SeedStatus.CAPTURED, SeedStatus.EXPLORING)
"""The statuses that hold a parent or an asked-about seed open."""

ALLOW_OPEN_FLAG = "--allow-open"

CHILD = "child"
QUESTION = "question"
BODY_LIST = "body-list"

_OPEN_QUESTIONS_HEADING = re.compile(r"^(#{1,6})\s+open questions?\s*$", re.IGNORECASE)
_HEADING = re.compile(r"^(#{1,6})\s")
_LIST_ITEM = re.compile(r"^\s*(?:[-*]|\d+\.)\s")
_RULED = re.compile(r"^[#>*\s]*RULED\b.{0,40}?\d{4}-\d{2}-\d{2}")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
# Heading words that name an open-questions list in a form the gate does not
# read (bead seeds-tgh2). ``seeds doctor`` reports such headings so a person
# can rename them to the gate's form.
_OPEN_QUESTIONS_VARIANT = re.compile(
    r"not ruled|open question|still open|unresolved", re.IGNORECASE
)


class SeedLookup(Protocol):
    """What :func:`resolution_blockers` reads: a seed by id, and its children.

    :class:`seeds.store.Store` provides both. ``seeds winnow`` works on a list
    of records, and passes an index over that list instead.
    """

    def get(self, seed_id: str) -> SeedRecord | None: ...

    def get_children(self, parent_id: str) -> list[SeedRecord]: ...


@dataclass(frozen=True)
class Blocker:
    """One open item that holds a seed open.

    ``kind`` is :data:`CHILD`, :data:`QUESTION` or :data:`BODY_LIST`. A child
    or a question seed carries ``seed_id``, ``title`` and ``status``. A body
    list carries ``line`` (1-based, in the body) and ``heading``.
    """

    kind: str
    seed_id: str = ""
    title: str = ""
    status: SeedStatus | None = None
    line: int = 0
    heading: str = ""

    def describe(self) -> str:
        """One line for the refusal and for ``seeds blocked``."""
        if self.kind == BODY_LIST:
            return (
                f"¶ body line {self.line}: {self.heading} "
                f"(no dated RULED line follows the list)"
            )
        mark = "?" if self.kind == QUESTION else "○"
        status = self.status.value if self.status else "?"
        return f"{mark} {self.seed_id} ({self.kind}, {status}): {self.title}"


def _unfenced_lines(body: str) -> list[tuple[int, str | None]]:
    """Each body line with its 1-based number; a line inside a fence is None.

    Seed bodies fence verbatim logs and examples, and a heading or a RULED
    line inside a fence is quoted text, not structure. The fence lines
    themselves are also None.
    """
    out: list[tuple[int, str | None]] = []
    fence: str | None = None
    for number, line in enumerate(body.splitlines(), start=1):
        match = _FENCE.match(line)
        if fence is None:
            if match:
                fence = match.group(1)
                out.append((number, None))
                continue
            out.append((number, line))
            continue
        # Inside a fence: only a run of the same character, at least as long,
        # closes it (CommonMark).
        if (
            match
            and match.group(1)[0] == fence[0]
            and len(match.group(1)) >= len(fence)
        ):
            fence = None
        out.append((number, None))
    return out


def body_list_blockers(body: str) -> list[Blocker]:
    """Every open-questions list in ``body`` that no dated RULED line follows.

    A heading ``#``..``######`` whose text is "Open question(s)" (any case)
    starts a list. Its items are the lines that start with ``- ``, ``* `` or
    ``N. ``, up to the next heading of the same or a higher level. The list is
    answered when any line after its last item matches the dated RULED form,
    for example ``## RULED 2026-12-02 (Ryan): ...``. An empty list does not
    block.
    """
    lines = _unfenced_lines(body)
    out: list[Blocker] = []
    for index, (number, text) in enumerate(lines):
        if text is None:
            continue
        start = _OPEN_QUESTIONS_HEADING.match(text)
        if start is None:
            continue
        level = len(start.group(1))
        last_item: int | None = None
        for later in range(index + 1, len(lines)):
            other = lines[later][1]
            if other is None:
                continue
            heading = _HEADING.match(other)
            if heading and len(heading.group(1)) <= level:
                break
            if _LIST_ITEM.match(other):
                last_item = later
        if last_item is None:
            continue
        ruled = any(
            other is not None and _RULED.match(other)
            for _, other in lines[last_item + 1 :]
        )
        if not ruled:
            out.append(Blocker(kind=BODY_LIST, line=number, heading=text.strip()))
    return out


def ruled_lines(body: str) -> list[int]:
    """The 1-based body line numbers that hold a dated RULED line, outside fences.

    The same RULED form that answers a body list (:func:`body_list_blockers`).
    """
    return [
        number
        for number, text in _unfenced_lines(body)
        if text is not None and _RULED.match(text)
    ]


def unseen_open_question_headings(body: str) -> list[tuple[int, str]]:
    """Open-question headings the gate cannot see, as (line, heading text).

    A heading outside a fence whose text names open questions ("not ruled",
    "open question", "still open", "unresolved", any case) but is not the
    gate's ``Open questions`` form. The gate reads no list under such a
    heading, so its questions do not hold the seed open.
    """
    out: list[tuple[int, str]] = []
    for number, text in _unfenced_lines(body):
        if text is None or not _HEADING.match(text):
            continue
        if _OPEN_QUESTIONS_HEADING.match(text):
            continue
        if _OPEN_QUESTIONS_VARIANT.search(text):
            out.append((number, text.strip()))
    return out


def resolution_blockers(store: SeedLookup, record: SeedRecord) -> list[Blocker]:
    """Everything that holds ``record`` open: children, question seeds, body lists.

    Reads ``record`` as given, so a caller that is about to change the body
    (``seeds answer``) passes the record with the new body. It writes nothing.
    """
    out = [
        Blocker(kind=CHILD, seed_id=c.id, title=c.title, status=c.status)
        for c in store.get_children(record.id)
        if c.status in OPEN_STATUSES
    ]
    questions: list[SeedRecord] = []
    for edge in record.relationships:
        if edge.rel_type is not RelationType.QUESTIONED_BY:
            continue
        question = store.get(edge.target_id)
        if question is not None and question.status in OPEN_STATUSES:
            questions.append(question)
    questions.sort(key=lambda q: (q.created_at, q.id))
    out.extend(
        Blocker(kind=QUESTION, seed_id=q.id, title=q.title, status=q.status)
        for q in questions
    )
    out.extend(body_list_blockers(record.body))
    return out


def refusal_lines(
    record: SeedRecord, blockers: list[Blocker], action: str
) -> list[str]:
    """The refusal text: each blocker, the override flag, then the alternatives.

    ``action`` completes "cannot be ..." (``"resolved"``, for example).
    """
    count = len(blockers)
    items, verb = ("item", "holds") if count == 1 else ("items", "hold")
    lines = [
        f"Error: {record.id} cannot be {action}: {count} open {items} "
        f"still {verb} it open.",
    ]
    lines.extend(f"  {blocker.describe()}" for blocker in blockers)
    lines.append(
        f"Pass {ALLOW_OPEN_FLAG} to override the gate, or close each item first:"
    )
    kinds = {blocker.kind for blocker in blockers}
    if BODY_LIST in kinds:
        lines.append(
            "  - answer the body questions: add a dated RULED line after the "
            "list (RULED YYYY-MM-DD: ...)"
        )
    if QUESTION in kinds:
        lines.append('  - answer a question seed: seeds answer <question-id> "..."')
    if kinds & {CHILD, QUESTION}:
        lines.append(
            '  - seeds defer <id> -r "revisit when ..."  '
            "(a deferred item does not block)"
        )
        lines.append('  - seeds abandon <id> -r "why it was dropped"')
    return lines
