"""Convert a pre-0.7 store — SQLite plus the tracked JSONL — into the tree.

Phase 4 of ``plans/storage-overhaul.md``. ``docs/storage-format.md`` is
normative for what comes out; this module is normative for nothing and is the
bug if the two disagree.

@aguynamedryan set the bar in one sentence on 2026-08-31: *"just fucking make
sure that we get the data in correctly."* Four things follow from that, and
each one is a rule this module keeps rather than a preference:

**The input is the union.** Every id and every field is read from the union
of ``DB`` and ``JSONL``. There is no "convert the DB, then reconcile the JSONL
against it" — that rebuilds the derived-store-overwrites-durable-store shape
(``seeds-fkb8``) inside the migration itself, and the migration is the one
moment where losing a record is unrecoverable by re-running anything.

**Divergence is four conditions and only three are auto-resolvable.** See
:class:`Classification`. A genuine fork — two bodies where neither is a prefix
of the other — is never resolved by rule. Picking a winner there is the exact
silent-collapse error the deliberation caught itself making twice.

**A fork converts to a file, not to an error.** The seed still lands, carrying
both bodies with git conflict markers, and the operator finishes it with the
same merge tooling they use for everything else. Today the same situation is a
deadlock cleared by hand-rebuilding a body and handing it back.

**Nothing is destroyed, and one thing is retired.** Neither source store is
ever rewritten. ``seeds.db`` is never removed either: ``.seeds/.gitignore``
excludes ``*.db``, so git holds no copy of it and a deletion would be final.

``seeds.jsonl`` is the opposite case, and the conversion **stages its
deletion** — where, and only where, git can put it back: inside a work tree,
tracked, and with no uncommitted changes. Leaving it is not tidiness deferred,
it is a defect: nothing writes the file again, so from conversion day it drifts
while still looking authoritative, and the shell loops that grep it keep
returning pre-conversion data and reporting nothing. What has to survive is its
**git history**, not the file — ``seeds history`` reads the JSONL's commits for
everything before a seed's ``converted_at``, so that history must never be
rewritten or filtered out of the repository.

**Once a seed has a file, the tree owns it.** A re-run is additive only. After
conversion the tree is the durable store and the legacy files are stale, so a
legacy id with no file is written -- that is how a straggler a pre-0.7 client
created after conversion is recovered -- and a legacy id whose file already
exists is never written again. A file that is exactly what this run would
produce is counted as already current; a file that differs is reported as
*diverged*, by id, and the run exits non-zero so the operator merges it by
hand. Re-converting used to treat the legacy stores as authoritative for every
id, which silently reverted every seed edited since conversion (seeds-z46j) --
the ``seeds-fkb8`` shape, the derived store overwriting the durable one, rebuilt
inside the migration. Timestamps do not arbitrate this: ``seeds-agk`` showed
they cannot be trusted, and a direct edit of a seed file does not bump one.

Because the state a run leaves behind now depends on which of those conditions
held, :attr:`ConversionReport.revert_command` is computed rather than quoted,
and the report prints the command for the state this run actually created.

The verification half — re-read the tree, rebuild the records, diff them
field-by-field against both the union and the raw sources, then run ``seeds
check`` — lives in :func:`verify` and runs inside :func:`convert`. It is not
polish. The data-pipeline standard's rule is that the code deciding "clean" is
itself code that can be silently wrong, and a converter that reports success is
exactly such a code path.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Literal

from seeds.check import Finding, check_violations
from seeds.gitstage import plan_tracked_deletion, stage_tracked_deletion
from seeds.idgen import is_hash_suffix
from seeds.legacy import (
    DB_FILE,
    JSONL_FILE,
    VESTIGIAL_REL_TYPES,
    LegacyDatabase,
    LegacyMissingTableError,
    LegacyRelationTypeError,
    db_extends_disk,
    first_difference,
    legacy_relation_type,
)
from seeds.models import RelationType, Seed, SeedStatus, rewrite_id_refs
from seeds.seedfile import (
    FILE_SUFFIX,
    MDFORMAT_CONFIG,
    SeedEdge,
    SeedFileError,
    SeedRecord,
    expected_parent,
    format_body,
    is_valid_id,
    parse_seed_file,
    path_for_id,
    read_seed_file,
    render_seed_file,
    seed_files_dir,
    write_mdformat_config,
    write_seed_file,
)
from seeds.store import read_config

__all__ = [
    "LEGACY_EDIT_RECOVERY",
    "LEGACY_RECOVERY",
    "NORMALIZATIONS",
    "Classification",
    "ConversionError",
    "ConversionReport",
    "LegacyActivity",
    "RenameMatch",
    "TreeDivergence",
    "UnionRecord",
    "classify",
    "convert",
    "fork_body",
    "legacy_activity",
    "legacy_findings",
    "match_renames",
    "preview_ids",
    "split_legacy_title",
    "union_records",
    "verify",
]


# --- What is dropped rather than translated ----------------------------------

#: The six test fixtures @aguynamedryan ruled out on 2026-08-31, by exact id.
#: They were verified self-contained first — all empty-bodied, zero relationship
#: rows, and no non-fixture child — so dropping them cannot orphan anything.
#: They stay in git history, which is what makes this recoverable rather than a
#: deletion.
#:
#: An id is repo-local, so this list can only be trusted against the repo it was
#: ruled for. A drop therefore also requires the record to still match the
#: verified profile (empty body, no edges); a ``seeds-71`` somewhere else that
#: holds real deliberation is converted normally. Every drop is reported.
FIXTURE_IDS = frozenset(
    {
        "seeds-71",
        "seeds-71.1",
        "seeds-71.1.1",
        "seeds-71.1.1.1",
        "seeds-71.2",
        "seeds-136",
    }
)

#: Legacy tables the converter drops without translating. ``questions`` predates
#: the v2 question-seeds migration (``seeds-02ur``); re-measured 2026-08-31, all
#: 36 of 36 rows in this repo are orphaned, so the table is entirely debris. The
#: row count is reported so a repo where that is *not* true is visible rather
#: than silently emptied.
LEGACY_TABLES = ("questions",)

#: The closed-set rule, in the one wording both source stores report it with.
#: Shared rather than written twice because the asymmetry it fixes was exactly
#: that: the JSONL path explained itself and the SQLite path raised a bare
#: ``ValueError``, so *which store held the bad row* decided whether the
#: operator got a diagnostic or a stack trace.
_CLOSED_SET_RULE = (
    "is outside the closed set (relates-to, questions, questioned-by). "
    "A directional type with no named inverse cannot be stored in this "
    "format at all (§5.2)"
)


# --- The normalization allowlist ---------------------------------------------


@dataclass(frozen=True)
class Normalization:
    """One declared difference verification is allowed to see and pass.

    Declared rather than implicit because the allowlist is the whole loophole
    in "fails on any difference": anything not named here is a failure, and
    anything named here has to say why it is not data loss.
    """

    name: str
    why: str


#: Every difference :func:`verify` may forgive, and its justification. The list
#: is short on purpose — each entry is a hole in the guarantee.
NORMALIZATIONS: tuple[Normalization, ...] = (
    Normalization(
        "body-trailing-newline",
        "the format canonicalizes a body to exactly one trailing newline (§2), "
        "so bodies are compared with trailing newlines stripped. 282 of this "
        "repo's 314 records differ from canonical form by nothing else, and a "
        "comparison that skipped this would report a ~90% divergence rate that "
        "is not real",
    ),
    Normalization(
        "timestamp-utc",
        "§3 requires every stamp normalized to UTC, so a source stamp carrying "
        "another offset — or, from the JSONL, no offset at all — is converted "
        "once on the way in and compared as the same instant",
    ),
    Normalization(
        "sequence-order",
        "§4 says sequence order is preserved as written and is not otherwise "
        "meaningful, so tags and relationships are compared as multisets",
    ),
    Normalization(
        "fork-conflict-body",
        "a forked id's emitted body is the conflict rendering of two bodies, so "
        "it equals neither source. It is verified by containment instead: both "
        "source bodies must appear in it verbatim",
    ),
    Normalization(
        "materialized-inverse-edge",
        "§5.1 stores every edge at both ends and §5.2 names the inverse, so the "
        "emitted relationship set is a superset of the sources'. Verified as a "
        "superset: every source half must be present, and every added half must "
        "be the inverse of one",
    ),
    Normalization(
        "legacy-title-split",
        "a legacy title spanning more than one line is really a title plus a "
        "body, and §3 allows only one line. Both readers cut it before the "
        "union sees it and prepend the remainder to the body, so verification "
        "compares against the split form rather than forgiving a difference "
        "later. Nothing is lost -- the moved text is asserted present in the "
        "new body verbatim -- and every split seed is named in the report "
        "alongside the rule that cut it",
    ),
    Normalization(
        "declared-drop",
        "the six ruled fixtures and any edge naming a seed that does not exist "
        "are absent from the output by design. Verified against the report: the "
        "set missing from the tree must equal the set the converter said it "
        "dropped",
    ),
)


# --- Errors ------------------------------------------------------------------


class ConversionError(Exception):
    """The conversion cannot proceed, or its own verification failed.

    Raised rather than returned because every case is one where continuing
    would write or bless data the converter cannot vouch for. The message names
    the store, the id, and what is wrong.
    """


# --- Classification ----------------------------------------------------------


class Classification(Enum):
    """How one id's body differs between the two stores.

    Only the first three are auto-resolvable.

    ``DB_ONLY``
        Present in the database, never exported. ``seeds-fkb8`` itself was in
        this state on 2026-08-28.

    ``JSONL_ONLY``
        Present on disk, never imported — the import aborted above it or
        skipped it. @markdanese's 40 seeds (``seeds-1x6b``) sat here for five
        weeks.

    ``DB_EXTENDS_DISK``
        Present in both, and **one body is a prefix of the other**: the
        ordinary append, where the longer body is the shorter plus text and
        taking it loses nothing. ``db_extends_disk``'s docstring records 41 of
        42 content edits across 67 commits as literal appends, so this is the
        common case and the database is almost always the longer side. The
        mirror — the file ahead of a database that never imported it — is the
        same shape with the same safety property and is resolved the same way,
        which is why it is this class and not a fork.

    ``FORK``
        Present in both, and **neither body is a prefix of the other**. Each
        store holds text the other has never seen. This is never auto-resolved:
        any rule that picks a winner deletes deliberation, and the deliberation
        this tool exists to protect is precisely the thing on both sides.
    """

    DB_ONLY = "db-only"
    JSONL_ONLY = "jsonl-only"
    DB_EXTENDS_DISK = "db-extends-disk"
    FORK = "fork"


def classify(db_body: str | None, jsonl_body: str | None) -> Classification:
    """Classify one id from the two stores' bodies. ``None`` means absent."""
    if db_body is not None and jsonl_body is None:
        return Classification.DB_ONLY
    if db_body is None and jsonl_body is not None:
        return Classification.JSONL_ONLY
    if db_body is None or jsonl_body is None:
        raise ConversionError("classify called for an id in neither store")
    if db_extends_disk(db_body, jsonl_body):
        return Classification.DB_EXTENDS_DISK
    if db_extends_disk(jsonl_body, db_body):
        return Classification.DB_EXTENDS_DISK
    return Classification.FORK


# --- The fork rendering ------------------------------------------------------

#: The labels on the conflict markers. They name the *store*, not a branch,
#: because that is the question the operator resolving this has to answer.
_DB_LABEL = "database (.seeds/seeds.db)"
_JSONL_LABEL = "on disk (.seeds/seeds.jsonl)"


def fork_body(db_body: str, jsonl_body: str) -> str:
    """Both bodies in one body, with git conflict markers around each (§6).

    Ordinary merge tooling — an editor's conflict view, ``git checkout
    --ours``, a three-way diff — works on this unchanged, which is the entire
    point of turning a deadlock into a file. ``seeds check`` reports the
    markers as a ``conflict-markers`` violation until they are gone, so an
    unresolved fork cannot quietly become the permanent state of the store.
    """
    top = db_body.strip("\n")
    bottom = jsonl_body.strip("\n")
    lines = [f"<<<<<<< {_DB_LABEL}"]
    if top:
        lines.append(top)
    lines.append("=======")
    if bottom:
        lines.append(bottom)
    lines.append(f">>>>>>> {_JSONL_LABEL}")
    # FENCED, because the markers are the one thing here a formatter must not
    # touch: `=======` is also a setext heading underline, so an unfenced block
    # reads as a heading and `<<<<<<< database` comes back as
    # `# \<<\<<\<<< database`. Inside a fence the bytes are preserved exactly,
    # every marker still starts its own line where merge tooling looks for it,
    # and the store needs no permanent exception to stay canonical.
    return "```\n" + "\n".join(lines) + "\n```\n"


# --- The legacy title split --------------------------------------------------

#: How a title was cut, in the wording the report prints. Named rather than
#: counted because two of the three rules have never fired on real data: an
#: operator whose repo triggers one deserves to see *which* rule touched their
#: title, not just that something did.
SPLIT_AT_BLANK_LINE = "at blank line"
SPLIT_AT_SENTENCE_END = "at sentence end"
SPLIT_AT_FIRST_LINE = "at first line"

#: A sentence terminator, plus any closing punctuation riding on it, with
#: whitespace after. ``v2023.1`` and ``3.4`` are excluded by the whitespace
#: requirement alone -- there is no space after that dot.
_SENTENCE_END = re.compile("[.?!][)\\]\"'\u201d\u2019]*(?=\\s)")

#: What comes after the terminator for it to count: optional opening
#: punctuation, then a capital. A lowercase continuation is mid-sentence.
_SENTENCE_START = re.compile("\\s*[(\\[\"'\u201c\u2018]*[A-Z]")

#: The token before a full stop that makes it an abbreviation rather than the
#: end of a sentence. Every one of these appears in prose this corpus writes,
#: and cutting a title at ``e.g.`` or ``Fig.`` would truncate it silently --
#: which is the one outcome the split is not allowed to have. Compared
#: casefolded, and a *single letter* before the stop is rejected on top of this
#: list, which covers ``e.g.``, ``i.e.`` and ``U.S.`` without naming them.
_ABBREVIATIONS = frozenset(
    {
        "e.g",
        "i.e",
        "vs",
        "cf",
        "etc",
        "al",
        "no",
        "nos",
        "fig",
        "eq",
        "approx",
        "incl",
        "resp",
        "viz",
        "ca",
        "vol",
        "ch",
        "sec",
        "pp",
        "p",
        "dr",
        "mr",
        "mrs",
        "ms",
        "prof",
        "jr",
        "sr",
        "st",
        "inc",
        "co",
        "ltd",
    }
)


def _title_lines(title: str) -> list[str]:
    """``title`` as lines, with blank lines trimmed off both ends."""
    lines = title.split("\n")
    start, end = 0, len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return lines[start:end]


def _sentence_end(line: str) -> int | None:
    """Where the first sentence ends inside ``line``, or ``None``.

    Strictly *inside*: a stop at the end of the line is the same cut as
    :data:`SPLIT_AT_FIRST_LINE` and is reported as that, so this returns only
    the cases where the title is being divided mid-line -- the ones worth
    flagging.
    """
    for match in _SENTENCE_END.finditer(line):
        stop = match.end()
        if not _SENTENCE_START.match(line, stop):
            continue
        before = re.search(r"[\w.]+$", line[: match.start() + 1])
        token = before.group().rstrip(".").casefold() if before else ""
        if token in _ABBREVIATIONS or (len(token) == 1 and token.isalpha()):
            continue
        if not line[:stop].strip():
            continue
        return stop
    return None


def split_legacy_title(title: str, body: str) -> tuple[str, str, str, str]:
    """Split a legacy title that is really a title *plus* a body.

    A pre-0.7 title was a plain SQLite column with nothing enforcing its shape,
    so a few of them hold a whole multi-paragraph thought that someone pasted
    into the wrong field. §3 requires one non-empty line and
    :func:`~seeds.seedfile.write_seed_file` refuses anything else -- measured
    2026-09-01, two of ``code_set_catalog``'s 435 seeds (649 and 1,442
    characters, 7 and 10 lines) made that repo the last one ``seeds convert``
    could not finish.

    Ruled by @aguynamedryan on 2026-09-01, in precedence order:

    1. **A blank line** -- the title ends there. In both real records line 1 is
       a genuine question, line 2 is blank, and the rest is elaboration, so the
       split follows the shape the data already has rather than inventing a
       boundary.
    2. **No blank line** -- the title ends at the first sentence end. A stop
       that is really an abbreviation (``e.g.``, ``Fig.``, ``Dr.``) or a
       version number (``v2023.1``) does not count; see :data:`_ABBREVIATIONS`
       and :func:`_sentence_end`. Silently truncating somebody's title at
       ``e.g.`` would be worse than not splitting there at all.
    3. **Neither** -- the title ends at the end of its first line, which a
       multi-line title always has. The floor exists because rule 2 needs one:
       a title with no blank line and no sentence-ending punctuation still has
       to convert rather than crash.

    Refusing the repo was rejected -- it blocks 435 seeds over 2 records -- and
    so was relaxing the one-line title rule, which would have ``seeds list``
    print a 1,442-character title and empty the rule of meaning.

    Rule 1 fires only where it yields a one-line title, which is to say where
    the blank line is line 2. A first blank line further down leaves a title
    still spanning lines, so the cut is made by rule 2 or rule 3 and reported
    as the rule that actually made it. The moved text is identical either way;
    what differs is only which rule the operator is told about, and they should
    be told the true one.

    Rules 2 and 3 have never fired on real data. That is the argument for
    keeping them simple *and* for naming them in the report.

    Returns ``(title, body, moved, rule)``. ``moved`` is the text taken out of
    the title, and both it and ``rule`` are ``""`` when nothing was moved --
    the caller reports on that, because a content move nobody is told about is
    the silent collapse this whole module refuses to perform.
    """
    lines = _title_lines(title)
    if not lines:
        # An empty title stays empty. Inventing one is not this function's
        # call, and `write_seed_file` refuses it loudly a moment later.
        return "", body, "", ""
    if len(lines) == 1:
        return lines[0].rstrip(), body, "", ""

    blank = next((i for i, line in enumerate(lines) if not line.strip()), None)
    if blank == 1:
        head, tail, rule = lines[0], "\n".join(lines[2:]), SPLIT_AT_BLANK_LINE
    else:
        rest = "\n".join(lines[1:])
        stop = _sentence_end(lines[0])
        if stop is None:
            head, tail, rule = lines[0], rest, SPLIT_AT_FIRST_LINE
        else:
            head, tail, rule = (
                lines[0][:stop],
                f"{lines[0][stop:].strip()}\n{rest}",
                SPLIT_AT_SENTENCE_END,
            )

    head = head.rstrip()
    moved = tail.strip("\n")
    if not moved:
        return head, body, "", ""
    rest_body = body.strip("\n")
    new_body = f"{moved}\n\n{rest_body}" if rest_body else moved
    # Nothing is lost: the text that left the title is in the body verbatim,
    # and the body that was already there is still in it verbatim. Asserted
    # rather than trusted -- this is the one step that moves content between
    # two fields, and it runs before any verification can see it.
    assert moved in new_body
    assert not rest_body or rest_body in new_body
    return head, new_body, moved, rule


def _split_title(seed: Seed, splits: dict[str, str]) -> Seed:
    """Apply :func:`split_legacy_title` to ``seed``, recording it if it fired.

    Called from **both** readers. The legacy JSONL is an export *of* the legacy
    SQLite, so both stores hold the same over-long title; handling it at one
    reader only would turn the crash into a refusal one message later -- the
    lesson the vestigial-``answers`` drop learned the hard way. ``splits`` is
    keyed by id for that reason: one seed split in two stores is one split.
    """
    title, content, moved, rule = split_legacy_title(seed.title, seed.content)
    if moved:
        splits.setdefault(seed.id, rule)
    seed.title = title
    seed.content = content
    return seed


# --- Source records ----------------------------------------------------------


@dataclass(frozen=True)
class _Half:
    """One directed relationship half as some store recorded it."""

    source_id: str
    target_id: str
    rel_type: RelationType
    created_at: datetime


#: One dropped vestigial edge, as ``(source_id, target_id, rel_type)``. Both
#: legacy stores usually hold the same edge — the SQLite and the JSONL export
#: of it — so the drops are unioned on this key and tallied once. The report
#: says how many *edges* were dropped, not how many rows across how many files
#: mentioned them.
_VestigialKey = tuple[str, str, str]


@dataclass
class _Side:
    """One store's view of one seed: the scalars, the tags, and the body."""

    seed: Seed
    origin: Literal["db", "jsonl"]


def _to_utc(stamp: datetime) -> datetime:
    """Normalize one stamp to UTC (§3), reading a naive one as UTC.

    Naive input reaches this only from the JSONL, where the importer already
    reads it as UTC — the file format keeps one rule, not two. The strict
    reader refuses naive input, so this is the single place the leniency lives.
    """
    if stamp.tzinfo is None:
        return stamp.replace(tzinfo=UTC)
    return stamp.astimezone(UTC)


def _seed_to_utc(seed: Seed) -> Seed:
    """A copy of ``seed`` with every stamp normalized to UTC."""
    seed.created_at = _to_utc(seed.created_at)
    seed.updated_at = _to_utc(seed.updated_at)
    if seed.resolved_at is not None:
        seed.resolved_at = _to_utc(seed.resolved_at)
    return seed


@dataclass(frozen=True)
class _DbLoad:
    """Everything one pass over the legacy SQLite store yields.

    A record rather than a tuple because the pass returns five unrelated
    things and the last three are all "what was not read" — positional
    unpacking made which-is-which a matter of counting commas.
    """

    #: Every seed, by id.
    sides: dict[str, _Side] = field(default_factory=dict)
    #: Every relationship half, deduplicated.
    halves: list[_Half] = field(default_factory=list)
    #: Row counts for the tables dropped without translating.
    legacy_rows: dict[str, int] = field(default_factory=dict)
    #: The vestigial edges the reader skipped — see
    #: :data:`~seeds.legacy.VESTIGIAL_REL_TYPES`. Reported for the same reason
    #: the legacy ``questions`` table's row count is: a drop the operator is
    #: told about is a decision, and a drop nobody mentions is data loss.
    vestigial: list[_VestigialKey] = field(default_factory=list)
    #: Optional legacy tables this store does not have, read as empty — see
    #: :data:`~seeds.legacy.OPTIONAL_TABLES`.
    absent_tables: list[str] = field(default_factory=list)


def _load_db(db_path: Path, splits: dict[str, str] | None = None) -> _DbLoad:
    """Read every seed, every relationship half, the table counts and the drops.

    Returns an empty :class:`_DbLoad` when there is no database at all — a repo
    that has only ever had the JSONL (a fresh clone; ``.seeds/seeds.db`` is
    gitignored) converts from the file alone. The mirror case — a database with
    no JSONL beside it, which is what a store predating the export looks like —
    is handled by :func:`_load_jsonl` returning empty in the same way.

    Raises :class:`ConversionError` naming the store and the table when the
    database lacks one of :data:`~seeds.legacy.REQUIRED_TABLES`; a missing
    *optional* table reads as empty and is reported, not refused.
    """
    if not db_path.exists():
        return _DbLoad()

    splits = {} if splits is None else splits
    legacy = _legacy_table_counts(db_path)
    report_collisions: list[str] = []
    report_orphans: list[str] = []

    db = LegacyDatabase(db_path)
    try:
        try:
            absent = db.absent_tables()
        except LegacyMissingTableError as exc:
            raise ConversionError(
                f"{exc.path}: the legacy store has no "
                f"{', '.join(exc.tables)} table, so there is nothing here to "
                "convert"
            ) from exc
        vestigial = db.vestigial_relationship_keys()
        sides: dict[str, _Side] = {}
        for seed in db.list_seeds():
            sides[seed.id] = _Side(
                seed=_split_title(_seed_to_utc(seed), splits), origin="db"
            )
        halves: list[_Half] = []
        seen: set[tuple[str, str, str]] = set()
        # The legacy `questions` table, translated rather than dropped. A
        # question is a seed in 0.7 -- typed `question`, its answer the body,
        # a `questions` edge to what it asks -- so nothing has to be invented
        # and nothing is left behind. A row whose id already names a seed, or
        # which asks about a seed the store does not hold, is reported instead
        # of guessed at.
        translated = 0
        for question, asks_about in db.list_questions():
            if question.id in sides:
                report_collisions.append(question.id)
                continue
            if asks_about not in sides:
                report_orphans.append(f"{question.id} -> {asks_about}")
                continue
            sides[question.id] = _Side(seed=question, origin="db")
            halves.append(
                _Half(
                    source_id=question.id,
                    target_id=asks_about,
                    rel_type=RelationType.QUESTIONS,
                    created_at=question.created_at,
                )
            )
            translated += 1
        if translated:
            legacy.pop("questions", None)
        for seed_id in sides:
            try:
                rels = db.get_relationships(seed_id)
            except LegacyRelationTypeError as exc:
                raise ConversionError(
                    f"{exc.path}: edge {exc.source_id} -> {exc.target_id}: "
                    f"rel_type {exc.rel_type!r} " + _CLOSED_SET_RULE
                ) from exc
            for rel in rels:
                key = (rel.source_id, rel.target_id, rel.rel_type.value)
                if key in seen:
                    continue
                seen.add(key)
                halves.append(
                    _Half(
                        source_id=rel.source_id,
                        target_id=rel.target_id,
                        rel_type=rel.rel_type,
                        created_at=_to_utc(rel.created_at),
                    )
                )
        return _DbLoad(
            sides=sides,
            halves=halves,
            legacy_rows=legacy,
            vestigial=vestigial,
            absent_tables=absent,
        )
    finally:
        db.close()


def _tally_vestigial(keys: Iterable[_VestigialKey]) -> dict[str, int]:
    """How many distinct vestigial edges were dropped, by ``rel_type``.

    Deduplicated across the two source stores: the JSONL is an export of the
    SQLite, so one dropped edge is normally two rows, and reporting "6" for
    three edges would read as data the converter never had.

    Absent types are absent from the mapping, so an empty dict means nothing
    was dropped and the report says nothing.
    """
    counts: dict[str, int] = {}
    for _, _, rel_type in sorted(set(keys)):
        counts[rel_type] = counts.get(rel_type, 0) + 1
    return counts


def _legacy_table_counts(db_path: Path) -> dict[str, int]:
    """Row counts for the tables the converter drops without translating.

    A second, read-only door to the same SQLite file, and deliberately so:
    :class:`~seeds.legacy.LegacyDatabase` has no API for ``questions``, because
    nothing translates that table. Counting the rows is the whole interaction —
    nothing here reads a column.
    """
    counts: dict[str, int] = {}
    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    try:
        present = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        for table in LEGACY_TABLES:
            if table in present:
                counts[table] = conn.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]
    finally:
        conn.close()
    return counts


def _load_jsonl(
    jsonl_path: Path,
    splits: dict[str, str] | None = None,
) -> tuple[dict[str, _Side], list[_Half], list[_VestigialKey]]:
    """Read every record on disk, strictly.

    Strict because this is a migration: a line the converter cannot read is a
    line whose deliberation would be silently absent from the tree, and unlike
    ``seeds import`` — which refuses one record and lands the rest so the tool
    keeps working — there is no later run that picks it up.
    """
    if not jsonl_path.exists():
        return {}, [], []

    splits = {} if splits is None else splits
    sides: dict[str, _Side] = {}
    halves: list[_Half] = []
    vestigial: list[_VestigialKey] = []
    raw_by_id: dict[str, str] = {}
    with open(jsonl_path, encoding="utf-8") as stream:
        for lineno, raw in enumerate(stream, start=1):
            if not raw.strip():
                continue
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ConversionError(
                    f"{jsonl_path}: line {lineno} is not valid JSON ({exc.msg}) — "
                    "unresolved merge conflict markers are the usual cause. "
                    "Resolve the line and re-run; the converter will not skip a "
                    "record it cannot read"
                ) from exc
            if data.get("format_version") != 2:
                raise ConversionError(
                    f"{jsonl_path}: line {lineno} is format_version "
                    f"{data.get('format_version')!r}, and the converter reads "
                    "version 2 only. The v1 -> v2 migration went with the "
                    "store it wrote into, and nothing can run it now.\n\n"
                    "Where seeds.db holds every id this file does -- the usual "
                    "case, since the database was the live store and the JSONL "
                    "its export -- retire the file and convert from the "
                    "database alone, which carries the legacy questions table "
                    "across:\n"
                    "    git rm --cached .seeds/seeds.jsonl && rm "
                    ".seeds/seeds.jsonl\n"
                    "    seeds convert\n"
                    "The file's git HISTORY stays, and `seeds history` still "
                    "reads it for everything before a seed's converted_at.\n\n"
                    "Where this file holds an id seeds.db does not, there is no "
                    "automated path: that record exists only here, in a format "
                    "nothing still reads, and recovering it is by hand"
                )
            seed_id = data.get("id")
            if not isinstance(seed_id, str) or not is_valid_id(seed_id):
                raise ConversionError(
                    f"{jsonl_path}: line {lineno} has id {seed_id!r}, which is "
                    "not a seed id. The filename stem is the id verbatim (§1.1), "
                    "so there is no file this record could be written to"
                )
            if seed_id in sides:
                if raw.strip() == raw_by_id[seed_id]:
                    continue
                raise ConversionError(
                    f"{jsonl_path}: id {seed_id!r} appears on more than one line "
                    "with different content — a botched merge left two records "
                    "for one seed. Resolve them into one line and re-run; "
                    "guessing which is current is exactly the collapse this "
                    "converter refuses to perform"
                )
            raw_by_id[seed_id] = raw.strip()
            seed = _split_title(_seed_from_record(seed_id, data), splits)
            sides[seed_id] = _Side(seed=seed, origin="jsonl")
            halves.extend(
                _halves_from_record(seed, data, jsonl_path, lineno, vestigial)
            )
    return sides, halves, vestigial


def _seed_from_record(seed_id: str, data: dict[str, object]) -> Seed:
    """Build a :class:`Seed` from one v2 JSONL record, strictly."""

    def _text(key: str) -> str:
        value = data.get(key, "")
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ConversionError(
                f"{seed_id}: field {key!r} is {type(value).__name__}, expected a string"
            )
        return value

    def _stamp(key: str, *, required: bool) -> datetime | None:
        value = data.get(key)
        if value is None or value == "":
            if required:
                raise ConversionError(f"{seed_id}: field {key!r} is missing")
            return None
        if not isinstance(value, str):
            raise ConversionError(
                f"{seed_id}: field {key!r} is {type(value).__name__}, "
                "expected an ISO 8601 string"
            )
        try:
            return _to_utc(datetime.fromisoformat(value))
        except ValueError as exc:
            raise ConversionError(
                f"{seed_id}: field {key!r} is not an ISO 8601 timestamp: {value!r}"
            ) from exc

    status_raw = _text("status")
    try:
        status = SeedStatus(status_raw)
    except ValueError as exc:
        raise ConversionError(
            f"{seed_id}: status {status_raw!r} is outside the closed set "
            "(captured, exploring, deferred, resolved, abandoned). The "
            "vocabulary is closed and stays closed (§3)"
        ) from exc

    tags = data.get("tags", [])
    if not isinstance(tags, list) or any(not isinstance(t, str) for t in tags):
        raise ConversionError(f"{seed_id}: field 'tags' is not a list of strings")

    created = _stamp("created_at", required=True)
    updated = _stamp("updated_at", required=True)
    assert created is not None and updated is not None
    return Seed(
        id=seed_id,
        title=_text("title"),
        content=_text("content"),
        status=status,
        seed_type=_text("seed_type"),
        tags=list(tags),
        created_at=created,
        updated_at=updated,
        resolved_at=_stamp("resolved_at", required=False),
        resolution=_text("resolution"),
    )


def _halves_from_record(
    seed: Seed,
    data: dict[str, object],
    path: Path,
    lineno: int,
    vestigial: list[_VestigialKey],
) -> list[_Half]:
    """The outbound relationship halves one v2 record declares.

    Vestigial halves are appended to ``vestigial`` and left out of the result.
    The legacy JSONL is an export *of* the legacy SQLite, so it carries the same
    retired ``answers`` rows; dropping them at only one of the two readers would
    leave the same repos unconvertible for the same reason.
    """
    seed_id = seed.id
    rels = data.get("relationships", [])
    if not isinstance(rels, list):
        raise ConversionError(
            f"{path}: line {lineno} ({seed_id}): 'relationships' is not a list"
        )
    halves: list[_Half] = []
    for rel in rels:
        if not isinstance(rel, dict):
            raise ConversionError(
                f"{path}: line {lineno} ({seed_id}): a relationship is not a mapping"
            )
        target = rel.get("target_id")
        rel_type_raw = rel.get("rel_type")
        if not isinstance(target, str) or not isinstance(rel_type_raw, str):
            raise ConversionError(
                f"{path}: line {lineno} ({seed_id}): a relationship is missing "
                "'target_id' or 'rel_type'"
            )
        if rel_type_raw in VESTIGIAL_REL_TYPES:
            vestigial.append((seed_id, target, rel_type_raw))
            continue
        try:
            rel_type = legacy_relation_type(rel_type_raw)
        except ValueError as exc:
            raise ConversionError(
                f"{path}: line {lineno} ({seed_id}): rel_type {rel_type_raw!r} "
                + _CLOSED_SET_RULE
            ) from exc
        stamp_raw = rel.get("created_at")
        if isinstance(stamp_raw, str) and stamp_raw:
            try:
                stamp = _to_utc(datetime.fromisoformat(stamp_raw))
            except ValueError as exc:
                raise ConversionError(
                    f"{path}: line {lineno} ({seed_id}): relationship created_at "
                    f"is not an ISO 8601 timestamp: {stamp_raw!r}"
                ) from exc
        else:
            # An edge with no stamp of its own is dated from the seed that
            # declares it, which is the only date either store holds for it.
            stamp = seed.created_at
        halves.append(
            _Half(
                source_id=seed_id,
                target_id=target,
                rel_type=rel_type,
                created_at=stamp,
            )
        )
    return halves


# --- Edges: one identity per edge, both ends written -------------------------

#: An edge's identity, independent of which end declared it. A symmetric type
#: is keyed on the unordered pair; a directional one on the ordered pair in its
#: forward direction, so a ``questioned-by`` half and the ``questions`` half it
#: mirrors collapse onto one edge rather than becoming two.
_EdgeKey = tuple[str, str, str]


def _edge_key(half: _Half) -> _EdgeKey:
    if half.rel_type is RelationType.RELATES_TO:
        first, second = sorted((half.source_id, half.target_id))
        return (RelationType.RELATES_TO.value, first, second)
    if half.rel_type is RelationType.QUESTIONED_BY:
        return (RelationType.QUESTIONS.value, half.target_id, half.source_id)
    return (RelationType.QUESTIONS.value, half.source_id, half.target_id)


def _resolve_edges(
    halves: Iterable[_Half], known: frozenset[str]
) -> tuple[dict[str, list[SeedEdge]], list[_EdgeKey]]:
    """Fold every half into whole edges, then write each at both ends (§5.1).

    Two things happen here that the source stores never did.

    The ``questioned-by`` inverse is **materialized**. It did not exist before
    the format froze, so the database holds 57 ``questions`` edges in one
    direction only, and ``seeds check`` on a corpus rendered without them
    reports 57 one-sided-edge violations — every one of them. All 550
    ``relates-to`` halves score zero, which is what says the checker is
    distinguishing rather than firing indiscriminately.

    An edge's ``created_at`` is **collapsed to the earliest** half seen for it.
    §5 says the stamp is the edge's own and is the same value at both ends, so
    two halves stamped differently are one edge recorded twice, not two edges;
    leaving them disagreeing would fail the checker's ``edge-timestamp-mismatch``
    rule on output the converter itself wrote.

    Returns the per-seed edge lists and every edge dropped for naming a seed
    that does not exist — the foreign key SQLite declared but, with the legacy
    rows still in place, never actually held.
    """
    stamps: dict[_EdgeKey, datetime] = {}
    for half in halves:
        key = _edge_key(half)
        current = stamps.get(key)
        if current is None or half.created_at < current:
            stamps[key] = half.created_at

    by_seed: dict[str, list[SeedEdge]] = {}
    dangling: list[_EdgeKey] = []

    def add(source: str, target: str, rel_type: RelationType, at: datetime) -> None:
        edges = by_seed.setdefault(source, [])
        if any(
            e.target_id == target and e.rel_type is rel_type and e.created_at == at
            for e in edges
        ):
            return
        edges.append(SeedEdge(target_id=target, rel_type=rel_type, created_at=at))

    for key, stamp in sorted(stamps.items()):
        rel_value, first, second = key
        if first not in known or second not in known:
            dangling.append(key)
            continue
        if rel_value == RelationType.RELATES_TO.value:
            add(first, second, RelationType.RELATES_TO, stamp)
            if first != second:
                add(second, first, RelationType.RELATES_TO, stamp)
        else:
            add(first, second, RelationType.QUESTIONS, stamp)
            add(second, first, RelationType.QUESTIONED_BY, stamp)

    for edges in by_seed.values():
        edges.sort(key=lambda e: (e.created_at, e.target_id, e.rel_type.value))
    return by_seed, dangling


# --- The union record --------------------------------------------------------


@dataclass(frozen=True)
class FieldDivergence:
    """One field the two stores disagreed about, and how the union settled it.

    Reported, never silent. Replacement is the normal editing verb for a title,
    a status, a type and a resolution — the retired sync's divergence guard
    deliberately did not protect them for that reason — so the live store wins
    them. That is a defensible rule and still a discarded value, so the
    discarded value is printed rather than dropped on the floor.
    """

    seed_id: str
    field_name: str
    in_db: str
    on_disk: str
    kept: str


@dataclass
class UnionRecord:
    """One seed as the union of the two stores holds it, and how its body got there."""

    record: SeedRecord
    classification: Classification
    db_body: str | None
    jsonl_body: str | None
    #: Set when a previous run's fork file was found already resolved by hand,
    #: so this run kept the operator's body instead of re-emitting the conflict.
    kept_resolution: bool = False

    @property
    def is_fork(self) -> bool:
        return self.classification is Classification.FORK


def _canonical_body(body: str) -> str:
    """A body in the one form the format keeps (§2): no trailing blank runs."""
    stripped = body.strip("\n")
    return stripped + "\n" if stripped else ""


def _pick(
    seed_id: str,
    field_name: str,
    db_value: str,
    disk_value: str,
    have_db: bool,
    have_disk: bool,
    divergences: list[FieldDivergence],
) -> str:
    """One scalar field, unioned. The live store wins a disagreement, loudly."""
    if not have_db:
        return disk_value
    if not have_disk:
        return db_value
    if db_value == disk_value:
        return db_value
    divergences.append(
        FieldDivergence(
            seed_id=seed_id,
            field_name=field_name,
            in_db=db_value,
            on_disk=disk_value,
            kept=db_value,
        )
    )
    return db_value


def union_records(
    db_sides: dict[str, _Side],
    jsonl_sides: dict[str, _Side],
    edges: dict[str, list[SeedEdge]],
    *,
    drop_ids: frozenset[str] = frozenset(),
) -> tuple[list[UnionRecord], list[FieldDivergence]]:
    """Build one record per id from the union of ``DB`` and ``JSONL``, field by field.

    Per-field rules, all of them chosen to lose nothing that can be kept:

    - ``created_at`` takes the **earlier** of the two and ``updated_at`` the
      **later**. A seed was created once; the earlier stamp is the one that
      witnessed it, and the later write is the one that happened last.
    - ``tags`` is a genuine set union, in database order with the file's extras
      appended. Nothing is dropped, so nothing needs reporting.
    - ``resolved_at`` follows the status the union settled on: §3 requires it
      for a terminal status and forbids it otherwise, so a stamp on a
      non-terminal seed is dropped and reported, and a terminal seed missing
      one falls back to ``updated_at`` rather than failing the write.
    - the body is :func:`classify`'s four-way call.
    - every other scalar is :func:`_pick`.
    """
    divergences: list[FieldDivergence] = []
    out: list[UnionRecord] = []

    for seed_id in sorted(set(db_sides) | set(jsonl_sides)):
        if seed_id in drop_ids:
            continue
        db_side = db_sides.get(seed_id)
        disk_side = jsonl_sides.get(seed_id)
        have_db = db_side is not None
        have_disk = disk_side is not None
        db_seed = db_side.seed if db_side is not None else None
        disk_seed = disk_side.seed if disk_side is not None else None

        db_body = _canonical_body(db_seed.content) if db_seed is not None else None
        disk_body = (
            _canonical_body(disk_seed.content) if disk_seed is not None else None
        )
        classification = classify(db_body, disk_body)

        if classification is Classification.FORK:
            assert db_body is not None and disk_body is not None
            body = fork_body(db_body, disk_body)
        elif classification is Classification.DB_ONLY:
            assert db_body is not None
            body = db_body
        elif classification is Classification.JSONL_ONLY:
            assert disk_body is not None
            body = disk_body
        else:
            assert db_body is not None and disk_body is not None
            body = db_body if len(db_body) >= len(disk_body) else disk_body

        title = _pick(
            seed_id,
            "title",
            db_seed.title if db_seed else "",
            disk_seed.title if disk_seed else "",
            have_db,
            have_disk,
            divergences,
        )
        status_value = _pick(
            seed_id,
            "status",
            db_seed.status.value if db_seed else "",
            disk_seed.status.value if disk_seed else "",
            have_db,
            have_disk,
            divergences,
        )
        seed_type = _pick(
            seed_id,
            "type",
            db_seed.seed_type if db_seed else "",
            disk_seed.seed_type if disk_seed else "",
            have_db,
            have_disk,
            divergences,
        )
        resolution = _pick(
            seed_id,
            "resolution",
            db_seed.resolution if db_seed else "",
            disk_seed.resolution if disk_seed else "",
            have_db,
            have_disk,
            divergences,
        )

        sides = [s for s in (db_seed, disk_seed) if s is not None]
        created_at = min(s.created_at for s in sides)
        updated_at = max(s.updated_at for s in sides)
        status = SeedStatus(status_value)
        terminal = status in (SeedStatus.RESOLVED, SeedStatus.ABANDONED)
        candidates = [s.resolved_at for s in sides if s.resolved_at is not None]
        if terminal:
            resolved_at: datetime | None = min(candidates) if candidates else updated_at
        else:
            resolved_at = None
            if candidates:
                divergences.append(
                    FieldDivergence(
                        seed_id=seed_id,
                        field_name="resolved_at",
                        in_db=str(db_seed.resolved_at if db_seed else ""),
                        on_disk=str(disk_seed.resolved_at if disk_seed else ""),
                        kept=(
                            f"dropped: §3 forbids resolved_at when status is "
                            f"{status.value!r}"
                        ),
                    )
                )

        tags: list[str] = []
        for source in (db_seed, disk_seed):
            if source is None:
                continue
            for tag in source.tags:
                if tag not in tags:
                    tags.append(tag)

        out.append(
            UnionRecord(
                record=SeedRecord(
                    id=seed_id,
                    title=title,
                    status=status,
                    seed_type=seed_type,
                    created_at=created_at,
                    updated_at=updated_at,
                    parent=expected_parent(seed_id),
                    resolved_at=resolved_at,
                    resolution=resolution,
                    tags=tags,
                    relationships=edges.get(seed_id, []),
                    body=body,
                ),
                classification=classification,
                db_body=db_body,
                jsonl_body=disk_body,
            )
        )
    return out, divergences


# --- The report --------------------------------------------------------------


@dataclass(frozen=True)
class TreeDivergence:
    """A legacy id whose file in the tree differs from what this run would write.

    Never written: once a seed has a file, the tree is the durable store, and
    the legacy side is reported for a human to merge rather than allowed to
    overwrite it (seeds-z46j).
    """

    seed_id: str
    #: The latest ``updated_at`` either legacy store holds for this id.
    legacy_updated_at: datetime
    #: The file's ``converted_at``; ``None`` when it has none, or will not parse.
    converted_at: datetime | None
    #: Whether the file parses at all. One that does not is still never
    #: overwritten: it may be someone's half-finished edit.
    readable: bool = True

    @property
    def legacy_edited_after_conversion(self) -> bool:
        """Whether a pre-0.7 client edited this seed after it was converted."""
        return (
            self.converted_at is not None and self.legacy_updated_at > self.converted_at
        )


@dataclass
class ConversionReport:
    """Everything the conversion did, and everything it refused to do."""

    seeds_dir: Path
    out_dir: Path
    db_present: bool
    jsonl_present: bool
    counts: dict[Classification, int] = field(default_factory=dict)
    written: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    forks: list[str] = field(default_factory=list)
    forks_already_resolved: list[str] = field(default_factory=list)
    #: Legacy ids whose file in the tree differs from what this run would
    #: write. Left untouched -- the tree is authoritative once a file exists
    #: -- and each one keeps the run unclean until a human has looked.
    diverged: list[TreeDivergence] = field(default_factory=list)
    #: Legacy ids already in the tree under the id a ``seeds rename-prefix``
    #: gave them, mapped to that id. Never written: the tree owns them.
    renamed: dict[str, str] = field(default_factory=dict)
    #: Legacy ids the tree lacks, written under the current prefix because
    #: their old prefix was renamed away, mapped to the id they were written as.
    moved_to_current_prefix: dict[str, str] = field(default_factory=dict)
    #: Whether ``.seeds/seeds/`` existed before this run. On a re-run, undoing
    #: the run means removing only what it wrote, never the tree.
    tree_existed: bool = False
    dropped_fixtures: list[str] = field(default_factory=list)
    kept_fixtures: list[str] = field(default_factory=list)
    dropped_legacy_rows: dict[str, int] = field(default_factory=dict)
    #: Vestigial relationship rows dropped rather than translated, by
    #: ``rel_type``. Kept apart from :attr:`dropped_legacy_rows`, which counts
    #: whole tables: these are individual edges inside a table the converter
    #: otherwise reads in full.
    dropped_legacy_edges: dict[str, int] = field(default_factory=dict)
    #: Optional legacy tables the SQLite store did not have, read as empty
    #: rather than refused (:data:`~seeds.legacy.OPTIONAL_TABLES`). Not a drop
    #: — nothing was there to lose — but reported so a tree that came out with
    #: no edges is explained by the store's shape rather than left looking like
    #: something the converter discarded.
    absent_legacy_tables: list[str] = field(default_factory=list)
    #: Legacy titles that spanned more than one line, mapped to the rule that
    #: cut each one. Named per seed rather than counted: the split moves text
    #: out of one field and into another, and two of its three rules have
    #: never fired on real data, so an operator has to be able to see *which*
    #: rule touched *which* of their titles.
    split_titles: dict[str, str] = field(default_factory=dict)
    #: How many distinct ids the two source stores held between them, before
    #: any drop. Printed so "308 converted" can be checked against it by eye
    #: rather than taken on trust.
    source_ids: int = 0
    dropped_edges: list[str] = field(default_factory=list)
    field_divergences: list[FieldDivergence] = field(default_factory=list)
    stale_files: list[str] = field(default_factory=list)
    prefix_written: str | None = None
    verified: int = 0
    #: Files the closing normalize pass rewrote, and the ids whose body it left
    #: unformatted because formatting would have changed what the body means.
    #: Reported rather than counted silently: a converting host is usually one
    #: nobody is watching, and this is the one step that touches body text.
    normalized: int = 0
    mdformat_config_written: bool = False
    left_verbatim: list[str] = field(default_factory=list)
    check_findings: list[Finding] = field(default_factory=list)
    #: Whether ``.seeds/seeds.jsonl``'s removal was staged for the next commit.
    jsonl_deletion_staged: bool = False
    #: Why it was not, when it was not. A sentence naming the condition that
    #: failed, so the operator learns which one rather than that "something"
    #: stopped it.
    jsonl_deletion_blocked: str | None = None
    #: The command that undoes exactly what this run did — which depends on
    #: whether the deletion was staged, so it is not a constant.
    revert_command: str = "rm -rf .seeds/seeds/"

    @property
    def total(self) -> int:
        """Every converted id that has a file in the tree after this run."""
        return (
            len(self.written)
            + len(self.unchanged)
            + len(self.forks_already_resolved)
            + len(self.diverged)
            + len(self.renamed)
        )

    @property
    def clean(self) -> bool:
        """Whether the tree is finished: verified, checked, nothing left open.

        An unresolved fork is not a failure of the conversion — the seed landed
        and nothing was lost — but it *is* an unfinished store, so it keeps the
        exit status non-zero until a human resolves it. A diverged seed is the
        same: the tree's copy was kept, and the legacy side still needs a human
        to say whether it holds anything the tree should.
        """
        return not self.check_findings and not self.forks and not self.diverged


def format_report(report: ConversionReport) -> str:
    """Render a report for a terminal. Every refusal is named, never counted."""
    out: list[str] = []
    sources = []
    if report.db_present:
        sources.append(DB_FILE)
    if report.jsonl_present:
        sources.append(JSONL_FILE)
    out.append(f"Converted {' + '.join(sources)} -> {report.out_dir}")
    kept = ""
    if report.forks_already_resolved:
        kept += f", {len(report.forks_already_resolved)} resolved fork(s) kept"
    if report.diverged:
        kept += f", {len(report.diverged)} diverged and kept"
    if report.renamed:
        kept += f", {len(report.renamed)} already in the tree under a renamed id"
    out.append(
        f"  {report.source_ids} seed(s) in the source stores -> "
        f"{report.total} converted: {len(report.written)} written, "
        f"{len(report.unchanged)} already current{kept}"
    )
    for classification in Classification:
        count = report.counts.get(classification, 0)
        if count:
            out.append(f"  {classification.value}: {count}")
    if report.prefix_written:
        out.append(f"  wrote prefix {report.prefix_written!r} to config.yaml")
    if report.renamed:
        out.append(
            f"  matched {len(report.renamed)} legacy id(s) to the file 'seeds "
            f"rename-prefix' moved each to (same suffix, same created_at); "
            f"left as the tree has them"
        )
    if report.moved_to_current_prefix:
        out.append(
            f"  wrote {len(report.moved_to_current_prefix)} legacy seed(s) under "
            f"the current prefix, because their old prefix was renamed away:"
        )
        out.extend(
            f"    {old} -> {new}"
            for old, new in sorted(report.moved_to_current_prefix.items())
        )
    for table, rows in sorted(report.dropped_legacy_rows.items()):
        out.append(f"  dropped the legacy {table} table ({rows} row(s), untranslated)")
    for rel_type, rows in sorted(report.dropped_legacy_edges.items()):
        out.append(f"  dropped {rows} legacy {rel_type!r} edge(s), untranslated")
    for table in report.absent_legacy_tables:
        out.append(f"  the legacy store has no {table} table; nothing was read from it")
    if report.split_titles:
        out.append(
            f"  split {len(report.split_titles)} multi-line legacy title(s); the "
            f"first part is the title and the rest was prepended to the body:"
        )
        width = max(len(i) for i in report.split_titles)
        out.extend(
            f"    {seed_id.ljust(width)}  ({rule})"
            for seed_id, rule in report.split_titles.items()
        )
    if report.dropped_fixtures:
        out.append(
            f"  dropped {len(report.dropped_fixtures)} ruled test fixture(s): "
            f"{', '.join(report.dropped_fixtures)}"
        )
    if report.kept_fixtures:
        out.append(
            f"  kept {len(report.kept_fixtures)} id(s) on the fixture list that no "
            f"longer match the ruled profile: {', '.join(report.kept_fixtures)}"
        )
    if report.dropped_edges:
        out.append(f"  dropped {len(report.dropped_edges)} edge(s) naming no seed:")
        out.extend(f"    {edge}" for edge in report.dropped_edges)
    if report.field_divergences:
        out.append(
            f"  {len(report.field_divergences)} field(s) disagreed between the "
            f"stores; the database's value was kept:"
        )
        out.extend(
            f"    {d.seed_id} {d.field_name}: db {d.in_db!r} / disk {d.on_disk!r}"
            for d in report.field_divergences
        )
    if report.stale_files:
        out.append(
            f"  {len(report.stale_files)} file(s) in the tree have no record in "
            f"either store; left in place, nothing is deleted:"
        )
        out.extend(f"    {name}" for name in report.stale_files)
    if report.forks_already_resolved:
        out.append(
            f"  {len(report.forks_already_resolved)} fork(s) already resolved in "
            f"the tree; left alone: {', '.join(report.forks_already_resolved)}"
        )
    out.append(f"  round-trip verified {report.verified} record(s)")
    out.extend(_retirement_lines(report))
    if report.forks:
        out.append("")
        out.append(
            f"{len(report.forks)} fork(s) need a human. Each holds both bodies "
            f"with git conflict markers; resolve with ordinary merge tooling:"
        )
        out.extend(f"  {report.out_dir / (i + FILE_SUFFIX)}" for i in report.forks)
    if report.diverged:
        out.extend(_divergence_lines(report))
    if report.check_findings:
        out.append("")
        out.append(f"seeds check: {len(report.check_findings)} violation(s).")
    out.append("")
    if report.revert_command:
        out.append("Revert this conversion with:")
        out.append(f"  {report.revert_command}")
    else:
        out.append("Nothing to revert: this run wrote no file and staged nothing.")
    return "\n".join(out)


def _divergence_lines(report: ConversionReport) -> list[str]:
    """The diverged ids, each with the one fact that decides how to merge it."""
    out = [
        "",
        f"{len(report.diverged)} seed(s) already in the tree differ from the "
        f"legacy store and were NOT written. Once a seed has a file the tree "
        f"is the durable store, so convert only adds seeds the tree lacks. "
        f"Merge each by hand if the legacy side holds something the tree "
        f"should keep:",
    ]
    for d in report.diverged:
        path = report.out_dir / (d.seed_id + FILE_SUFFIX)
        if not d.readable:
            out.append(f"  {path}  (the file does not parse; it was left as it is)")
        elif d.legacy_edited_after_conversion:
            assert d.converted_at is not None
            out.append(
                f"  {path}  (legacy record updated "
                f"{d.legacy_updated_at.isoformat()}, after this file's "
                f"converted_at {d.converted_at.isoformat()}: a pre-0.7 client "
                f"edited this seed after conversion)"
            )
        else:
            out.append(f"  {path}")
    return out


def _retirement_lines(report: ConversionReport) -> list[str]:
    """What happened to the two pre-0.7 files, and why they differ.

    The asymmetry is counterintuitive enough to be worth stating in the output
    every time rather than in a doc nobody is reading at that moment: the JSONL
    is the *safe* one to delete because git holds it, and the database is the
    dangerous one because ``.seeds/.gitignore`` excludes ``*.db`` and git holds
    nothing.
    """
    out: list[str] = []
    if report.jsonl_deletion_staged:
        out.append(
            f"  staged the deletion of {JSONL_FILE} — it is retired, and its "
            f"git history (which 'seeds history' reads for everything before "
            f"converted_at) is untouched and stays. Commit the removal with "
            f"the seed files."
        )
    elif report.jsonl_deletion_blocked:
        out.append(f"  left {JSONL_FILE} in place: {report.jsonl_deletion_blocked}.")
        out.append(
            f"    It is now STALE. Nothing writes it again, so it will keep "
            f"looking authoritative while drifting from the store — do not "
            f"read it. Read "
            f"{_display(report.out_dir, report.seeds_dir.resolve().parent)}/ "
            f"or 'seeds export --json'."
        )
    if report.db_present:
        out.append(
            f"  {DB_FILE} is never deleted: .seeds/.gitignore excludes *.db, "
            f"so git holds no copy of it to restore from. {JSONL_FILE} is the "
            f"safe one for exactly the opposite reason."
        )
    return out


# --- Verification ------------------------------------------------------------


def _assert_complete(
    out_dir: Path,
    unions: Sequence[UnionRecord],
    db_sides: dict[str, _Side],
    jsonl_sides: dict[str, _Side],
    drop_ids: frozenset[str],
) -> None:
    """Every source id has a file, and the declared drops are the ONLY absences.

    This is the assertion that makes every other check in this module worth
    running, and it exists because ``seeds check`` **exits 0 on an empty
    store**. Measured on the merged checker: an empty ``.seeds/seeds/`` reports
    "0 files, no violations" and exits 0, while the same corpus rendered in
    full reports 57 violations and exits 1. So "the converter ran check on its
    output and it passed" is not evidence that the conversion produced
    anything — a run that emitted zero files, or silently skipped most ids,
    passes its own verification cleanly.

    That is exactly the failure class this project keeps hitting: a gate
    measuring something adjacent to the artifact and reporting green while the
    artifact is broken. The cheap set comparison here is what makes the
    expensive one downstream mean something.

    Sets, never counts. Equal counts still hide a swap — one id lost and
    another invented lands on the same total — so every comparison below is a
    set difference and every failure names the ids rather than a number.
    """
    source_ids = set(db_sides) | set(jsonl_sides)
    expected = source_ids - drop_ids
    produced = {u.record.id for u in unions}

    if produced != expected:
        raise ConversionError(
            "completeness verification failed: the union does not cover the "
            "source stores. "
            + _set_detail("in a source store and not in the union", expected - produced)
            + _set_detail("in the union and in no source store", produced - expected)
        )

    present = {
        path.name[: -len(FILE_SUFFIX)] for path in out_dir.glob(f"*{FILE_SUFFIX}")
    }

    if expected and not present & expected:
        raise ConversionError(
            f"completeness verification failed: the source stores hold "
            f"{len(expected)} seed(s) to convert and {out_dir} holds none of "
            f"them. A zero-file conversion passes 'seeds check' — an empty "
            f"store has nothing to violate — so it is caught here instead"
        )

    missing = expected - present
    if missing:
        raise ConversionError(
            f"completeness verification failed: {len(expected)} seed(s) should "
            f"be in {out_dir} and {len(missing)} have no file. "
            + _set_detail("missing from the tree", missing)
        )

    # The deliberate drops are the only ids allowed to be absent. An id in a
    # source store, absent from the tree, and absent from the drop list is a
    # record that vanished, which is the one outcome no report may downgrade to
    # a warning.
    unexplained = source_ids - present - drop_ids
    if unexplained:
        raise ConversionError(
            "completeness verification failed: id(s) absent from the tree that "
            "the converter never said it dropped. "
            + _set_detail("unexplained absence", unexplained)
        )


#: How many ids a failure names before it starts counting instead.
_NAME_LIMIT = 20


def _set_detail(label: str, ids: set[str]) -> str:
    """Name the ids behind a set-comparison failure, not just how many."""
    if not ids:
        return ""
    names = sorted(ids)
    shown = ", ".join(names[:_NAME_LIMIT])
    if len(names) > _NAME_LIMIT:
        shown += f", ... (+{len(names) - _NAME_LIMIT} more)"
    return f"{len(names)} {label}: {shown}. "


def verify(
    out_dir: Path,
    unions: Sequence[UnionRecord],
    db_sides: dict[str, _Side],
    jsonl_sides: dict[str, _Side],
    *,
    drop_ids: frozenset[str] = frozenset(),
    written: Iterable[str] | None = None,
) -> int:
    """Re-read the tree and prove it holds what the sources held.

    ``written`` scopes the round-trip and source passes to the files this run
    wrote; ``None`` means every union record. A file this run found already in
    the tree is the tree's, not the conversion's -- a diverged seed differs
    from the legacy stores by definition, and a normalized one differs from
    them in layout -- so it is not this run's output to verify, and failing a
    re-run because a kept file differs from legacy would turn the additive rule
    back into an overwrite. Completeness still covers every id.

    Three passes, because they catch different failures.

    The **completeness** pass compares id SETS: the sources' ids, the union's
    ids, and the files on disk. It runs first and it is the one that makes the
    other two mean anything — see :func:`_assert_complete`.

    The **round-trip** pass re-reads every emitted file and diffs the rebuilt
    record against the union record field by field. That catches a writer and
    reader that disagree — a value that renders one way and parses back
    another.

    The **source** pass diffs the rebuilt record against the raw stores. That
    catches the failure the round-trip pass cannot see, which is the one that
    matters here: a union step that was itself wrong. A converter verified only
    against its own intermediate would agree with itself.

    Anything outside :data:`NORMALIZATIONS` raises. Returns the number of
    records verified, which is everything this run wrote and not a sample — a
    gate that scores part of the deliverable reports green on a broken one.
    """
    _assert_complete(out_dir, unions, db_sides, jsonl_sides, drop_ids)
    by_id = {u.record.id: u for u in unions}
    scope = None if written is None else set(written)
    rebuilt: dict[str, SeedRecord] = {}
    for union in unions:
        if scope is not None and union.record.id not in scope:
            continue
        path = out_dir / (union.record.id + FILE_SUFFIX)
        try:
            rebuilt[union.record.id] = read_seed_file(path)
        except SeedFileError as exc:
            raise ConversionError(
                f"round-trip verification: the converter wrote a file its own "
                f"reader refuses: {exc}"
            ) from exc
        except OSError as exc:
            # A record that reached the union and has no readable file is the
            # single worst outcome this whole module exists to prevent, so it
            # is caught here rather than surfacing as a bare FileNotFoundError.
            raise ConversionError(
                f"round-trip verification: {union.record.id} is in the source "
                f"store and there is no readable file for it at {path} ({exc})"
            ) from exc

    for seed_id, record in rebuilt.items():
        union = by_id[seed_id]
        _diff_records(union.record, record, seed_id, "the union input", union.is_fork)
        _diff_sources(record, union, db_sides.get(seed_id), jsonl_sides.get(seed_id))

    return len(rebuilt)


def _edge_multiset(edges: Sequence[SeedEdge]) -> list[tuple[str, str, str]]:
    """Edges as an order-insensitive multiset (``sequence-order``)."""
    return sorted(
        (e.target_id, e.rel_type.value, e.created_at.isoformat()) for e in edges
    )


def _diff_records(
    expected: SeedRecord, actual: SeedRecord, seed_id: str, source: str, is_fork: bool
) -> None:
    """Field-by-field equality, with only the declared normalizations forgiven."""
    scalars: tuple[tuple[str, object, object], ...] = (
        ("id", expected.id, actual.id),
        ("title", expected.title, actual.title),
        ("status", expected.status, actual.status),
        ("type", expected.seed_type, actual.seed_type),
        ("parent", expected.parent, actual.parent),
        ("created_at", expected.created_at, actual.created_at),
        ("updated_at", expected.updated_at, actual.updated_at),
        ("resolved_at", expected.resolved_at, actual.resolved_at),
        ("resolution", expected.resolution, actual.resolution),
        ("converted_at", expected.converted_at, actual.converted_at),
    )
    for name, want, got in scalars:
        if want != got:
            raise ConversionError(
                f"round-trip verification failed for {seed_id}: {name} is {got!r} "
                f"in the tree and {want!r} in {source}"
            )
    if expected.tags != actual.tags:
        raise ConversionError(
            f"round-trip verification failed for {seed_id}: tags are "
            f"{actual.tags!r} in the tree and {expected.tags!r} in {source}"
        )
    if _edge_multiset(expected.relationships) != _edge_multiset(actual.relationships):
        raise ConversionError(
            f"round-trip verification failed for {seed_id}: the relationship set "
            f"in the tree is not the one in {source}"
        )
    # `body-trailing-newline`: canonical form on both sides, so the 282 records
    # that differ from it by nothing else do not read as 282 divergences.
    if _canonical_body(expected.body) != _canonical_body(actual.body):
        if is_fork:
            return
        at = first_difference(
            _canonical_body(expected.body), _canonical_body(actual.body)
        )
        raise ConversionError(
            f"round-trip verification failed for {seed_id}: the body in the tree "
            f"and the body in {source} part ways at character {at}"
        )


def _diff_sources(
    actual: SeedRecord,
    union: UnionRecord,
    db_side: _Side | None,
    jsonl_side: _Side | None,
) -> None:
    """Diff the emitted record against the raw stores, not the intermediate."""
    seed_id = actual.id
    sides = [s.seed for s in (db_side, jsonl_side) if s is not None]
    if not sides:
        raise ConversionError(
            f"verification failed for {seed_id}: the tree holds a seed neither "
            f"store does"
        )

    def one_of(name: str, got: object, wanted: list[object]) -> None:
        if got not in wanted:
            raise ConversionError(
                f"verification failed for {seed_id}: {name} is {got!r} in the "
                f"tree, and no source store holds that value (they hold "
                f"{wanted!r})"
            )

    one_of("title", actual.title, [s.title for s in sides])
    one_of("status", actual.status, [s.status for s in sides])
    one_of("type", actual.seed_type, [s.seed_type for s in sides])
    one_of("resolution", actual.resolution, [s.resolution for s in sides])

    if actual.created_at != min(s.created_at for s in sides):
        raise ConversionError(
            f"verification failed for {seed_id}: created_at is "
            f"{actual.created_at.isoformat()}, not the earliest stamp the stores hold"
        )
    if actual.updated_at != max(s.updated_at for s in sides):
        raise ConversionError(
            f"verification failed for {seed_id}: updated_at is "
            f"{actual.updated_at.isoformat()}, not the latest stamp the stores hold"
        )

    for source in sides:
        missing = [tag for tag in source.tags if tag not in actual.tags]
        if missing:
            raise ConversionError(
                f"verification failed for {seed_id}: tag(s) {missing!r} are in a "
                f"source store and not in the tree"
            )

    # `fork-conflict-body`: a fork's body equals neither source, so containment
    # is the assertion. Everything else must carry a source body verbatim.
    bodies = [b for b in (union.db_body, union.jsonl_body) if b is not None]
    if union.kept_resolution:
        # The body in the tree is the operator's resolution of a conflict this
        # converter wrote on an earlier run. It is theirs, it is deliberately
        # neither source body, and re-deriving it is exactly what the fork rule
        # forbids — so nothing about it is asserted here.
        return
    if union.is_fork:
        for body in bodies:
            if body.strip("\n") and body.strip("\n") not in actual.body:
                raise ConversionError(
                    f"verification failed for {seed_id}: the fork's conflict file "
                    f"does not carry one of the two source bodies verbatim"
                )
        return
    body = _canonical_body(actual.body)
    if body not in [_canonical_body(b) for b in bodies]:
        raise ConversionError(
            f"verification failed for {seed_id}: the body in the tree is not the "
            f"body either store holds"
        )
    for other in bodies:
        if not db_extends_disk(body, _canonical_body(other)):
            raise ConversionError(
                f"verification failed for {seed_id}: the body in the tree does "
                f"not extend the body in one of the source stores, so text that "
                f"only ever existed in that store is gone"
            )


def _verify_edges(
    unions: Sequence[UnionRecord], halves: Sequence[_Half], dropped: Sequence[_EdgeKey]
) -> None:
    """`materialized-inverse-edge`: the tree's edges are a checked superset.

    Every source half is present, every emitted half is either a source half or
    the inverse of one, and nothing is missing except the edges the report says
    were dropped for naming a seed that does not exist.
    """
    emitted: set[tuple[str, str, str]] = set()
    for union in unions:
        for edge in union.record.relationships:
            emitted.add((union.record.id, edge.target_id, edge.rel_type.value))

    dropped_keys = set(dropped)
    union_ids = {union.record.id for union in unions}
    source_keys: set[_EdgeKey] = set()
    for half in halves:
        key = _edge_key(half)
        source_keys.add(key)
        if key in dropped_keys:
            continue
        if half.source_id not in union_ids:
            # Its source is a renamed seed the tree already holds under the
            # id it was moved to, which this run does not write.
            continue
        forward = (half.source_id, half.target_id, half.rel_type.value)
        if forward not in emitted:
            raise ConversionError(
                f"verification failed: the {half.rel_type.value} edge "
                f"{half.source_id} -> {half.target_id} is in a source store and "
                f"not in the tree"
            )

    for source_id, target_id, rel_value in emitted:
        key = _edge_key(
            _Half(
                source_id=source_id,
                target_id=target_id,
                rel_type=RelationType(rel_value),
                created_at=datetime.now(UTC),
            )
        )
        if key not in source_keys:
            raise ConversionError(
                f"verification failed: the tree holds a {rel_value} edge "
                f"{source_id} -> {target_id} that no source store implies"
            )


# --- The conversion ----------------------------------------------------------


def convert(
    seeds_dir: Path,
    *,
    keep_fixtures: bool = False,
    now: datetime | None = None,
) -> ConversionReport:
    """Convert the store under ``seeds_dir`` into ``seeds_dir/seeds/``.

    ``seeds.db`` and ``seeds.jsonl`` are read and never rewritten, and a file
    already in the tree that no longer has a record is reported rather than
    removed. The one removal is ``seeds.jsonl`` itself, whose deletion is
    *staged* when git can restore it — see :func:`_retire_jsonl`.
    :attr:`ConversionReport.revert_command` is the command that undoes the
    state this particular run left behind.

    Additive only once a seed has a file (seeds-z46j). A legacy id with no
    file in the tree is written; one whose file is exactly what this run would
    produce — verbatim, or after the normalize pass — is counted as already
    current; and one whose file differs is **never written**. It is reported as
    diverged, by id, and keeps :attr:`ConversionReport.clean` false so the
    operator merges it by hand. After conversion the tree is the durable store
    and the legacy files are stale, so they are authoritative only for ids the
    tree lacks.

    Byte-idempotent: a second run against an unchanged store rewrites nothing,
    because ``converted_at`` — the one field with no source in the old store —
    is read back from the file it was stamped on rather than re-read from the
    clock. A second run against an *edited* store rewrites nothing either; it
    reports the edits as divergences instead.

    Raises :class:`ConversionError` when a source record cannot be read or when
    verification fails. It does *not* raise for an unresolved fork or a
    ``check`` violation: those land in the report, which is what
    :attr:`ConversionReport.clean` is for.
    """
    seeds_dir = Path(seeds_dir)
    stamp = (now or datetime.now(UTC)).astimezone(UTC)
    db_path = seeds_dir / DB_FILE
    jsonl_path = seeds_dir / JSONL_FILE
    out_dir = seed_files_dir(seeds_dir)

    if not db_path.exists() and not jsonl_path.exists():
        raise ConversionError(
            f"{seeds_dir}: neither {DB_FILE} nor {JSONL_FILE} is here, so there "
            "is no pre-0.7 store to convert"
        )

    splits: dict[str, str] = {}
    db_load = _load_db(db_path, splits)
    db_sides, db_halves = db_load.sides, db_load.halves
    jsonl_sides, jsonl_halves, jsonl_vestigial = _load_jsonl(jsonl_path, splits)

    report = ConversionReport(
        seeds_dir=seeds_dir,
        out_dir=out_dir,
        db_present=db_path.exists(),
        jsonl_present=jsonl_path.exists(),
        dropped_legacy_rows=db_load.legacy_rows,
        dropped_legacy_edges=_tally_vestigial([*db_load.vestigial, *jsonl_vestigial]),
        absent_legacy_tables=db_load.absent_tables,
        split_titles=dict(sorted(splits.items())),
    )

    report.tree_existed = out_dir.is_dir()
    report.source_ids = len(set(db_sides) | set(jsonl_sides))
    drop_ids = _fixture_drops(db_sides, jsonl_sides, keep_fixtures, report)
    renames = match_renames(seeds_dir, [db_sides, jsonl_sides], exclude=drop_ids)
    _report_renamed(seeds_dir, renames, [db_sides, jsonl_sides], report)
    halves = _apply_renames(
        renames, [db_sides, jsonl_sides], [*db_halves, *jsonl_halves]
    )
    known = frozenset(
        (set(db_sides) | set(jsonl_sides) | set(renames.twins.values())) - drop_ids
    )
    edges, dangling = _resolve_edges(halves, known)
    report.dropped_edges = [f"{a} -{rel}-> {b}" for rel, a, b in dangling]

    unions, divergences = union_records(db_sides, jsonl_sides, edges, drop_ids=drop_ids)
    report.field_divergences = divergences
    for union in unions:
        report.counts[union.classification] = (
            report.counts.get(union.classification, 0) + 1
        )
        if union.is_fork:
            report.forks.append(union.record.id)

    _write_tree(seeds_dir, unions, stamp, report)
    _verify_edges(unions, halves, dangling)
    report.verified = verify(
        out_dir,
        unions,
        db_sides,
        jsonl_sides,
        drop_ids=drop_ids,
        written=report.written,
    )
    report.stale_files = _stale_files(
        out_dir, {u.record.id for u in unions} | set(renames.twins.values())
    )
    report.prefix_written = _write_config(seeds_dir, db_path, known)
    report.check_findings = _gate(seeds_dir, set(report.forks))
    # Before `_retire_jsonl`, which computes the revert command and therefore
    # has to know whether this run wrote the formatter config.
    _normalize_tree(seeds_dir, report.written, report)
    _retire_jsonl(jsonl_path, report)
    return report


def _normalize_tree(
    seeds_dir: Path, seed_ids: list[str], report: ConversionReport
) -> None:
    """Bring the converted tree to the store's canonical form.

    The write above is deliberately verbatim, because verification compares
    every body against the raw stores byte for byte and that guarantee is worth
    more than tidiness. This runs AFTER it passes, so a host converting for the
    first time gets a canonical store from one command instead of a store that
    the next `mdformat` run would churn.
    """
    config = seeds_dir / MDFORMAT_CONFIG
    report.mdformat_config_written = not config.exists()
    write_mdformat_config(seeds_dir)
    assert config.exists()
    # The ids this conversion wrote, never a glob: a stale file the conversion
    # deliberately left alone is not necessarily a seed file at all, and
    # reading one would fail the whole run. Nor a file it found already in the
    # tree: that one is the tree's, and this run does not touch it.
    for path in [path_for_id(seeds_dir, seed_id) for seed_id in sorted(seed_ids)]:
        before = path.read_text(encoding="utf-8")
        record = read_seed_file(path)
        # Fencing could not save it, so the body stays exactly as the sources
        # held it. `check --smells` reports it as `body-kept-verbatim`.
        if (
            record.body
            and format_body(record.body, seeds_dir) == record.body
            and render_seed_file(record, seeds_dir) != before
        ):
            report.left_verbatim.append(record.id)
        write_seed_file(path, record)
        if path.read_text(encoding="utf-8") != before:
            report.normalized += 1


def _retire_jsonl(jsonl_path: Path, report: ConversionReport) -> None:
    """Stage ``seeds.jsonl``'s deletion, or say which condition stopped it.

    Runs last, after verification: the file is only disposable once the tree
    that replaces it has been read back and checked.

    An unresolved fork blocks it too, and that is a fourth condition on top of
    the three :func:`~seeds.gitstage.plan_tracked_deletion` checks. A fork is
    finished by editing the seed file and **re-running the converter**, which
    :func:`_write_tree` explicitly supports — and a re-run reads the union of
    the two stores. The additive rule means a re-run no longer overwrites the
    fork file, but with the JSONL gone from the working tree the half that
    lived only there would be gone just as the operator needs it. So the
    second source stays until the merge it is a source for is done.
    """
    root: Path | None = report.seeds_dir.resolve().parent
    if jsonl_path.exists():
        if report.forks:
            report.jsonl_deletion_blocked = (
                f"{len(report.forks)} fork(s) are unresolved, and this file is "
                f"one of the two sources a re-run merges"
            )
        else:
            plan = plan_tracked_deletion(jsonl_path)
            if plan.deletable:
                stage_tracked_deletion(plan)
                report.jsonl_deletion_staged = True
                root = plan.root
            else:
                report.jsonl_deletion_blocked = plan.blocker
    report.revert_command = _revert_command(report, root)


def _revert_command(report: ConversionReport, root: Path | None) -> str:
    """The command that undoes exactly this run, in the order it must run.

    Assembled rather than quoted, because a run leaves behind a different state
    depending on which pieces it did: the tree when this run created it -- on a
    re-run, only the files it wrote, because the tree it found is the durable
    store and may hold edits nothing else has a copy of -- ``config.yaml`` only when
    this run was the one that wrote it (§9 — a store that already had one keeps
    it), and a staged deletion only where git could hold the JSONL.
    """
    parts: list[str] = []
    if report.jsonl_deletion_staged:
        parts.append(
            f"git checkout HEAD -- {_display(report.seeds_dir / JSONL_FILE, root)}"
        )
    if not report.tree_existed:
        parts.append(f"rm -rf {_display(report.out_dir, root)}")
    elif report.written:
        # A re-run into a tree that was already there: the tree is the durable
        # store, so undoing this run removes the files it wrote and nothing
        # else -- never the directory.
        parts.append(
            "rm -f "
            + " ".join(
                _display(report.out_dir / (seed_id + FILE_SUFFIX), root)
                for seed_id in sorted(report.written)
            )
        )
    if report.prefix_written:
        parts.append(f"rm -f {_display(report.seeds_dir / 'config.yaml', root)}")
    if report.mdformat_config_written:
        parts.append(f"rm -f {_display(report.seeds_dir / MDFORMAT_CONFIG, root)}")
    # Empty when this run created nothing: there is nothing to undo.
    return " && ".join(parts)


def _display(path: Path, root: Path | None) -> str:
    """``path`` relative to ``root`` when it is under it, else in full.

    The revert command has to be runnable, so a path it names is either
    repo-relative (and the operator runs it from the repo root, where the git
    half of the command has to run anyway) or absolute.
    """
    if root is not None:
        try:
            return path.resolve().relative_to(root).as_posix()
        except ValueError:
            pass
    return str(path)


def _fixture_drops(
    db_sides: dict[str, _Side],
    jsonl_sides: dict[str, _Side],
    keep_fixtures: bool,
    report: ConversionReport,
) -> frozenset[str]:
    """Which of the six ruled fixture ids this store actually drops.

    The ruling was made against verified records — empty body, no relationship
    rows, no non-fixture child. An id is repo-local, so the profile is
    re-checked here rather than trusted: another repo's ``seeds-71`` holding
    real deliberation is converted like anything else, and says so.
    """
    if keep_fixtures:
        return frozenset()
    drops = _ruled_fixture_drops(db_sides, jsonl_sides)
    report.dropped_fixtures.extend(drops)
    report.kept_fixtures.extend(
        seed_id
        for seed_id in sorted(FIXTURE_IDS)
        if (seed_id in db_sides or seed_id in jsonl_sides) and seed_id not in drops
    )
    return frozenset(drops)


def _ruled_fixture_drops(
    db_sides: dict[str, _Side], jsonl_sides: dict[str, _Side]
) -> list[str]:
    """The ruled fixture ids present here that still match the ruled profile."""
    drops: list[str] = []
    for seed_id in sorted(FIXTURE_IDS):
        sides = [s for s in (db_sides.get(seed_id), jsonl_sides.get(seed_id)) if s]
        if sides and all(not side.seed.content.strip() for side in sides):
            drops.append(seed_id)
    return drops


def _write_tree(
    seeds_dir: Path,
    unions: Sequence[UnionRecord],
    stamp: datetime,
    report: ConversionReport,
) -> None:
    """Write every record the tree lacks; never overwrite one it has.

    Additive only (seeds-z46j). After conversion the tree is the durable store,
    so a legacy id is written only when it has no file. A file that is exactly
    what this run would produce -- the verbatim render, or that render after
    the normalize pass -- is already current. Anything else is the tree's own
    content: a seed edited with 0.7 since conversion, a fork resolved by hand,
    or a file that will not parse. It is left exactly as it is, and every case
    but the resolved fork is reported as diverged.

    ``converted_at`` is stamped once and only once: a new file gets this run's
    stamp, and an existing one is compared using the stamp already on it.
    """
    seed_files_dir(seeds_dir).mkdir(parents=True, exist_ok=True)
    for union in unions:
        path = path_for_id(seeds_dir, union.record.id)
        if not path.exists():
            union.record.converted_at = stamp
            # Rendered WITHOUT the store's formatter: the conversion's
            # guarantee is that a body lands verbatim, and it verifies that
            # byte for byte. The normalize pass is what brings a converted
            # store to current canonical form, and it runs after this.
            write_seed_file(path, union.record, formatted=False)
            report.written.append(union.record.id)
            continue

        existing = _existing(path)
        union.record.converted_at = (
            existing.converted_at
            if existing is not None and existing.converted_at is not None
            else stamp
        )
        if union.is_fork and existing is not None and _resolved_fork(existing.body):
            # The operator finished this merge by hand and their resolution
            # lives only here. Re-emitting the conflict would destroy it.
            union.kept_resolution = True
            report.forks_already_resolved.append(union.record.id)
            report.forks.remove(union.record.id)
            continue
        if path.read_text(encoding="utf-8") in _would_write(union.record, seeds_dir):
            report.unchanged.append(union.record.id)
            continue
        report.diverged.append(
            TreeDivergence(
                seed_id=union.record.id,
                legacy_updated_at=union.record.updated_at,
                converted_at=existing.converted_at if existing is not None else None,
                readable=existing is not None,
            )
        )


def _would_write(record: SeedRecord, seeds_dir: Path) -> tuple[str, str]:
    """The bytes this run would leave for ``record``: verbatim, then normalized.

    The second is what :func:`_normalize_tree` turns the first into, derived
    the same way -- read the verbatim render back, write it formatted -- so a
    tree a previous run converted *and* normalized reads as already current
    rather than as hundreds of files to rewrite and re-normalize.
    """
    verbatim = render_seed_file(record, formatted=False)
    path = path_for_id(seeds_dir, record.id)
    normalized = render_seed_file(parse_seed_file(path, verbatim), seeds_dir)
    return verbatim, normalized


def _existing(path: Path) -> SeedRecord | None:
    """The record already at ``path``, or ``None`` if it will not parse.

    A file that will not parse is still never overwritten: under the additive
    rule it is the tree's content -- quite possibly someone's half-finished
    edit -- and it is reported as diverged rather than replaced.
    """
    try:
        return read_seed_file(path)
    except SeedFileError:
        return None


def _resolved_fork(body: str) -> bool:
    """Whether a body that was written as a conflict no longer reads as one."""
    return f"<<<<<<< {_DB_LABEL}" not in body


def _stale_files(out_dir: Path, live: set[str]) -> list[str]:
    """Files in the tree with no record in either store. Reported, never removed."""
    return sorted(
        p.name
        for p in out_dir.glob(f"*{FILE_SUFFIX}")
        if p.name[: -len(FILE_SUFFIX)] not in live
    )


def _write_config(seeds_dir: Path, db_path: Path, known: frozenset[str]) -> str | None:
    """Write ``.seeds/config.yaml`` with the project prefix (§9), if absent.

    The prefix lived in the SQLite ``config`` table, which phase 5 deletes, so
    the converter is the last moment it can be read. It cannot be derived from
    filenames later — a repo with no seeds has no prefix to read — and it is
    not a frontmatter field, because it is a property of the project.
    """
    config_path = seeds_dir / "config.yaml"
    if config_path.exists():
        return None
    prefix: str | None = None
    if db_path.exists():
        db = LegacyDatabase(db_path)
        try:
            if db.has_prefix_configured():
                prefix = db.get_prefix()
        finally:
            db.close()
    if prefix is None:
        prefixes = {seed_id.split("-")[0] for seed_id in known}
        if len(prefixes) != 1:
            return None
        prefix = next(iter(prefixes))
    config_path.write_text(f"prefix: {prefix}\n", encoding="utf-8")
    return prefix


def _gate(seeds_dir: Path, forks: set[str]) -> list[Finding]:
    """Run ``seeds check`` on the output, minus the conflicts we just wrote.

    A fork file carries git conflict markers on purpose, and ``check`` reports
    those as a violation — correctly, because the store is unfinished until a
    human resolves them. Counting them here as well would say the same thing
    twice and bury the findings that are *not* expected, so the marker finding
    on a file this run wrote as a fork is filtered out and the fork itself is
    reported separately. Everything else, including any other finding on the
    same file, is reported.
    """
    findings = check_violations(seeds_dir)
    kept: list[Finding] = []
    for finding in findings:
        stem = finding.path.name[: -len(FILE_SUFFIX)]
        if finding.code == "conflict-markers" and stem in forks:
            continue
        kept.append(finding)
    return kept


# --- Reading the legacy store through a prefix rename -------------------------


@dataclass(frozen=True)
class RenameMatch:
    """How legacy ids line up with a tree that ``seeds rename-prefix`` touched.

    ``seeds rename-prefix`` (``Store.rename_prefix``) moves ``<old>-<suffix>``
    to ``<new>-<suffix>``, children's ``.N`` tails included, and writes
    ``created_at``, ``updated_at`` and ``converted_at`` verbatim. It records the
    old prefix nowhere: ``config.yaml`` carries only the new one. So the pairing
    is recovered from the two things a rename provably keeps -- the suffix and
    ``created_at`` -- rather than from a remembered prefix. Measured 2026-10-06
    on the four fleet stores that renamed after (or, in one, before) converting:
    266 legacy ids absent from their trees, every one with exactly one twin by
    that rule.
    """

    #: Legacy id -> the tree id it was renamed to. Already in the tree.
    twins: dict[str, str] = field(default_factory=dict)
    #: Legacy id the tree lacks -> the id it belongs under now, because its old
    #: prefix is one the tree's seeds were renamed away from.
    moved: dict[str, str] = field(default_factory=dict)

    def tree_id(self, legacy_id: str) -> str:
        return self.twins.get(legacy_id) or self.moved.get(legacy_id) or legacy_id


def _split_id(seed_id: str) -> tuple[str, str]:
    """``(prefix, tail)``: ``seeds-k3n7.2`` -> ``("seeds", "-k3n7.2")``.

    The suffix is base36 and holds no hyphen (§1.1), so the last hyphen of the
    top-level segment is the boundary even for a hyphenated prefix.
    """
    top, dot, rest = seed_id.partition(".")
    prefix, hyphen, suffix = top.rpartition("-")
    return prefix, f"{hyphen}{suffix}{dot}{rest}"


def match_renames(
    seeds_dir: Path,
    side_maps: Sequence[dict[str, _Side]],
    *,
    exclude: Iterable[str] = (),
) -> RenameMatch:
    """Pair each legacy id the tree lacks with the file a prefix rename made of it.

    A twin is a tree file with the same tail under a different prefix AND the
    same ``created_at`` as the legacy record (the earliest either store holds,
    which is what conversion wrote). Exactly one such file, or no pairing. A
    legacy id with no twin, whose prefix is one some other legacy id was renamed
    away from, belongs under the current prefix -- that is a seed a pre-0.7
    client created after the rename -- unless that id is already taken.
    """
    files_dir = seed_files_dir(seeds_dir)
    if not files_dir.is_dir():
        return RenameMatch()
    skip = set(exclude)
    tree = {p.name[: -len(FILE_SUFFIX)]: p for p in files_dir.glob(f"*{FILE_SUFFIX}")}
    legacy: dict[str, datetime] = {}
    for sides in side_maps:
        for seed_id, side in sides.items():
            if seed_id in tree or seed_id in skip:
                continue
            stamp = side.seed.created_at
            legacy[seed_id] = min(stamp, legacy.get(seed_id, stamp))
    if not legacy:
        return RenameMatch()

    by_tail: dict[str, list[str]] = {}
    for tree_id in tree:
        by_tail.setdefault(_split_id(tree_id)[1], []).append(tree_id)
    created: dict[str, datetime | None] = {}

    def created_at(tree_id: str) -> datetime | None:
        if tree_id not in created:
            try:
                created[tree_id] = read_seed_file(tree[tree_id]).created_at
            except SeedFileError:
                created[tree_id] = None
        return created[tree_id]

    twins: dict[str, str] = {}
    for seed_id, stamp in sorted(legacy.items()):
        prefix, tail = _split_id(seed_id)
        candidates = [
            t
            for t in by_tail.get(tail, [])
            if _split_id(t)[0] != prefix and created_at(t) == stamp
        ]
        if len(candidates) == 1:
            twins[seed_id] = candidates[0]

    current = read_config(seeds_dir).get("prefix")
    renamed_away = {_split_id(seed_id)[0] for seed_id in twins} - {current}
    taken = set(tree) | {i for sides in side_maps for i in sides}
    moved: dict[str, str] = {}
    if current:
        for seed_id in sorted(set(legacy) - set(twins)):
            prefix, tail = _split_id(seed_id)
            suffix = tail[1:].partition(".")[0]
            if prefix not in renamed_away:
                continue
            if not (suffix.isdigit() or is_hash_suffix(suffix)):
                continue
            target = f"{current}{tail}"
            if target not in taken:
                moved[seed_id] = target
    return RenameMatch(twins=twins, moved=moved)


def _apply_renames(
    renames: RenameMatch,
    side_maps: Sequence[dict[str, _Side]],
    halves: Sequence[_Half],
) -> list[_Half]:
    """Read the legacy store under the ids the tree uses, in place.

    A twin leaves the source maps -- the tree already holds it under its new
    id and this run never writes it -- but every edge naming it is redirected
    there. A moved seed is re-keyed, and the id references in its own text are
    rewritten the way ``rename-prefix`` rewrites them, so the file it lands in
    reads as if it had been there for the rename.
    """
    if not renames.twins and not renames.moved:
        return list(halves)
    known_by_prefix: dict[str, set[str]] = {}
    for old_id in [*renames.twins, *renames.moved]:
        prefix = _split_id(old_id)[0]
        known_by_prefix.setdefault(prefix, set()).add(old_id.partition(".")[0])
    for sides in side_maps:
        for old_id in renames.twins:
            sides.pop(old_id, None)
        for old_id, new_id in renames.moved.items():
            side = sides.pop(old_id, None)
            if side is None:
                continue
            old_prefix = _split_id(old_id)[0]
            new_prefix = _split_id(new_id)[0]
            known = known_by_prefix[old_prefix]
            seed = side.seed
            seed.id = new_id
            seed.title = rewrite_id_refs(seed.title, old_prefix, new_prefix, known)[0]
            seed.content = rewrite_id_refs(seed.content, old_prefix, new_prefix, known)[
                0
            ]
            seed.resolution = rewrite_id_refs(
                seed.resolution, old_prefix, new_prefix, known
            )[0]
            sides[new_id] = side
    return [
        _Half(
            source_id=renames.tree_id(half.source_id),
            target_id=renames.tree_id(half.target_id),
            rel_type=half.rel_type,
            created_at=half.created_at,
        )
        for half in halves
    ]


def _report_renamed(
    seeds_dir: Path,
    renames: RenameMatch,
    side_maps: Sequence[dict[str, _Side]],
    report: ConversionReport,
) -> None:
    """Count the twins as already in the tree, unless legacy edited them since.

    Called before :func:`_apply_renames` takes the twins out of the source
    maps. Their content is not compared: the rename rewrote id references
    inside their text, so a byte comparison would call every one of them
    diverged. The one thing that is checked is the one that would mean lost
    deliberation -- a legacy record updated after its twin's ``converted_at``
    -- and that is reported as a divergence like any other.
    """
    report.moved_to_current_prefix = dict(sorted(renames.moved.items()))
    files_dir = seed_files_dir(seeds_dir)
    for old_id, tree_id in sorted(renames.twins.items()):
        updated = max(
            sides[old_id].seed.updated_at for sides in side_maps if old_id in sides
        )
        try:
            converted = read_seed_file(files_dir / (tree_id + FILE_SUFFIX)).converted_at
        except SeedFileError:
            converted = None
        if converted is not None and updated > converted:
            report.diverged.append(
                TreeDivergence(
                    seed_id=tree_id,
                    legacy_updated_at=updated,
                    converted_at=converted,
                )
            )
        else:
            report.renamed[old_id] = tree_id


# --- A legacy store still being written beside the tree (seeds-mlc7) ---------

#: What to do about legacy-store activity, in the one wording doctor and check
#: both print. ``seeds convert`` is safe here only because a re-run is additive
#: (seeds-z46j): it writes the seeds the tree lacks and never overwrites one it
#: has.
LEGACY_RECOVERY = (
    "run 'seeds convert' -- it writes only the seeds the tree lacks and never "
    "overwrites one it has -- then remove .seeds/seeds.jsonl (git rm; its git "
    "history stays) and upgrade the pre-0.7 seeds client that wrote to the "
    "legacy store"
)

#: The legacy edits convert will not apply, because the tree owns a seed once
#: it has a file.
LEGACY_EDIT_RECOVERY = (
    "'seeds convert' will not apply these -- the tree owns a seed once it has "
    "a file -- so merge each legacy edit into its seed file by hand ('seeds "
    "convert' lists every one as diverged), then retire the legacy store: git "
    "rm .seeds/seeds.jsonl, move .seeds/seeds.db out of .seeds/ (git holds no "
    "copy of it, so keep it), and upgrade the pre-0.7 seeds client that wrote "
    "them"
)


@dataclass
class LegacyActivity:
    """What the legacy store beside a converted tree holds that the tree does not.

    A pre-0.7 client working in a converted checkout keeps writing to
    ``seeds.db`` and, through ``seeds sync``, recreates ``seeds.jsonl`` --
    and nothing 0.7 reads shows it. Measured 2026-10-06 on a scratch clone of
    observatory: a seed created that way was absent from ``list`` while both
    ``check`` and ``doctor`` passed.
    """

    seeds_dir: Path
    db_present: bool
    jsonl_present: bool
    #: Ids a legacy store holds that have no file in the tree, by store file.
    #: The ruled fixtures convert drops are not counted: their absence is the
    #: conversion's, not a pre-0.7 client's.
    missing: dict[str, list[str]] = field(default_factory=dict)
    #: Ids whose legacy record was updated after its file's ``converted_at``,
    #: by store file: a pre-0.7 client edited them after conversion.
    edited: dict[str, list[str]] = field(default_factory=dict)
    #: Why the legacy store could not be read, when it could not.
    unreadable: str | None = None

    @property
    def missing_ids(self) -> list[str]:
        return sorted({i for ids in self.missing.values() for i in ids})

    @property
    def edited_ids(self) -> list[str]:
        return sorted({i for ids in self.edited.values() for i in ids})

    @property
    def split(self) -> bool:
        """Whether the legacy store holds deliberation the tree lacks."""
        return bool(self.missing or self.edited)


def legacy_activity(seeds_dir: Path) -> LegacyActivity | None:
    """Read the legacy store beside a converted tree and say what it holds.

    ``None`` when there is no tree, or no legacy file beside it. Reads through
    convert's own loaders, so "what the tree lacks" means exactly what a
    conversion would add.
    """
    seeds_dir = Path(seeds_dir)
    files_dir = seed_files_dir(seeds_dir)
    db_path = seeds_dir / DB_FILE
    jsonl_path = seeds_dir / JSONL_FILE
    if not files_dir.is_dir() or not (db_path.exists() or jsonl_path.exists()):
        return None
    activity = LegacyActivity(
        seeds_dir=seeds_dir,
        db_present=db_path.exists(),
        jsonl_present=jsonl_path.exists(),
    )
    try:
        db_sides = _load_db(db_path).sides
        jsonl_sides, _, _ = _load_jsonl(jsonl_path)
    except (ConversionError, sqlite3.DatabaseError) as exc:
        activity.unreadable = str(exc)
        return activity

    drops = set(_ruled_fixture_drops(db_sides, jsonl_sides))
    converted: dict[str, datetime | None] = {}
    for path in files_dir.glob(f"*{FILE_SUFFIX}"):
        try:
            converted[path.name[: -len(FILE_SUFFIX)]] = read_seed_file(
                path
            ).converted_at
        except SeedFileError:
            # Present, and the violations tier's to report. Its stamp is
            # unknown, so it can be neither missing nor edited-after.
            converted[path.name[: -len(FILE_SUFFIX)]] = None
    # A legacy id a `seeds rename-prefix` moved is in the tree under its new
    # id; one created under a renamed-away prefix is reported under the id
    # `seeds convert` would write it as.
    renames = match_renames(seeds_dir, [db_sides, jsonl_sides], exclude=drops)
    for name, sides in ((DB_FILE, db_sides), (JSONL_FILE, jsonl_sides)):
        missing = sorted(
            f"{i} (as {renames.moved[i]})" if i in renames.moved else i
            for i in sides
            if renames.tree_id(i) not in converted and i not in drops
        )
        edited = sorted(
            renames.tree_id(i)
            for i, side in sides.items()
            if (stamp := converted.get(renames.tree_id(i))) is not None
            and side.seed.updated_at > stamp
        )
        if missing:
            activity.missing[name] = missing
        if edited:
            activity.edited[name] = edited
    return activity


def preview_ids(ids: Sequence[str], limit: int = 5) -> str:
    """A few ids, then a count, so one line stays one line."""
    shown = ", ".join(ids[:limit])
    if len(ids) > limit:
        shown += f", ... (+{len(ids) - limit} more)"
    return shown


def legacy_findings(
    activity: LegacyActivity | None,
) -> tuple[list[Finding], list[Finding]]:
    """``seeds check``'s view of :func:`legacy_activity`: (violations, smells).

    Legacy seeds the tree lacks, or legacy edits made after conversion, are
    violations: deliberation exists that every 0.7 command is blind to, and
    the commit gate is what stops it from being committed unnoticed. A
    ``seeds.jsonl`` that holds nothing the tree lacks is a smell -- stale, and
    worth removing, but harmless.
    """
    if activity is None:
        return [], []
    seeds_dir = activity.seeds_dir
    violations: list[Finding] = []
    smells: list[Finding] = []
    if activity.unreadable is not None:
        smells.append(
            Finding(
                path=seeds_dir / (JSONL_FILE if activity.jsonl_present else DB_FILE),
                code="legacy-store-unreadable",
                message=(
                    "the pre-0.7 store beside the tree could not be read, so "
                    f"whether it holds seeds the tree lacks is unknown: "
                    f"{activity.unreadable}"
                ),
                remediation=(
                    "fix or remove the legacy file; if it may hold seeds the "
                    "tree lacks, recover them by hand"
                ),
            )
        )
        return violations, smells
    for name, ids in activity.missing.items():
        violations.append(
            Finding(
                path=seeds_dir / name,
                code="legacy-seed-not-in-tree",
                message=(
                    f"{len(ids)} seed(s) in this pre-0.7 store have no file in "
                    f"the tree, so no 0.7 command sees them: {preview_ids(ids)}"
                ),
                remediation=LEGACY_RECOVERY,
            )
        )
    for name, ids in activity.edited.items():
        violations.append(
            Finding(
                path=seeds_dir / name,
                code="legacy-edited-after-conversion",
                message=(
                    f"{len(ids)} seed(s) were edited in this pre-0.7 store "
                    f"after their file's converted_at: {preview_ids(ids)}"
                ),
                remediation=LEGACY_EDIT_RECOVERY,
            )
        )
    if activity.jsonl_present and not activity.split:
        smells.append(
            Finding(
                path=seeds_dir / JSONL_FILE,
                code="legacy-jsonl-beside-tree",
                message=(
                    "the retired pre-0.7 export is still here beside the "
                    "converted tree; it holds nothing the tree lacks, and "
                    "nothing reads it"
                ),
                remediation=(
                    "remove it with git rm (its git history stays, and 'seeds "
                    "history' still reads it); if a pre-0.7 client recreated "
                    "it, upgrade that client"
                ),
            )
        )
    return violations, smells
