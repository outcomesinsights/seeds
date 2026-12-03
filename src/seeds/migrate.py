"""``seeds migrate``: bring a store's records to the 0.8.0 vocabulary.

Two remaps, both ruled in seeds-txeg (2026-12-02):

* ``status: exploring`` becomes ``captured``. ``exploring`` is retired as an
  assigned status. 0.8.0 still reads it, so an unmigrated store keeps working.
* A seed whose ``resolution`` starts with the text ``seeds trellis`` writes
  gets ``trellis`` in ``marks`` and loses a ``trellis`` tag. The resolution is
  the key, not the tag: 4 of 16 ``trellis``-tagged seeds on titan are not
  trellises (Khan review, Fix 6). A ``trellis`` tag on any other seed is left
  as it is and reported.

Every write keeps ``updated_at`` as it was (``save(touch=False)``), as
``rename_prefix`` does. The migration is not an edit to the deliberation, and a
bumped stamp would hide stale seeds from winnow (Khan review, Fix 4). The
remap happens only here, never on read.

``seeds check --against-git`` replays these two rules through
:func:`migrated_copy`, so a migration commit is not scored as a mass rewrite.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from seeds.models import SeedMark, SeedStatus

if TYPE_CHECKING:
    from seeds.seedfile import SeedRecord
    from seeds.store import Store

#: The start of the resolution ``seeds trellis`` writes. The migration keys on
#: it, so the two must not drift apart.
TRELLIS_RESOLUTION_PREFIX = "Recorded as a trellis in"

#: The tag that 0.7 stores used for a trellis before ``marks`` existed.
TRELLIS_TAG = "trellis"


def is_trellis_by_resolution(record: SeedRecord) -> bool:
    """Whether ``seeds trellis`` wrote this seed's resolution."""
    return record.resolution.startswith(TRELLIS_RESOLUTION_PREFIX)


def migrate_status(record: SeedRecord) -> bool:
    """Remap ``exploring`` to ``captured`` in place. Returns whether it changed."""
    if record.status is not SeedStatus.EXPLORING:
        return False
    record.status = SeedStatus.CAPTURED
    return True


def migrate_trellis(record: SeedRecord) -> bool:
    """Move a trellis seed's tag to its marks in place. Returns whether it changed.

    Only a seed that is a trellis by its resolution changes. It gets the mark
    even when it never had the tag.
    """
    if not is_trellis_by_resolution(record):
        return False
    changed = False
    if TRELLIS_TAG in record.tags:
        record.tags = [tag for tag in record.tags if tag != TRELLIS_TAG]
        changed = True
    if SeedMark.TRELLIS not in record.marks:
        record.marks = [*record.marks, SeedMark.TRELLIS]
        changed = True
    return changed


def migrated_copy(record: SeedRecord) -> SeedRecord:
    """A copy of ``record`` as ``seeds migrate`` would write it."""
    copy = replace(record, tags=list(record.tags), marks=list(record.marks))
    migrate_status(copy)
    migrate_trellis(copy)
    return copy


@dataclass
class MigrationReport:
    """What one ``seeds migrate`` run changed, by rule, as sorted id lists."""

    statuses: list[str] = field(default_factory=list)
    trellises: list[str] = field(default_factory=list)
    tags_left: list[str] = field(default_factory=list)

    @property
    def seeds_changed(self) -> list[str]:
        """Every seed that either rule wrote, once each."""
        return sorted(set(self.statuses) | set(self.trellises))


def migrate_store(store: Store) -> MigrationReport:
    """Apply both remaps to every seed in ``store``. Idempotent.

    A second run finds nothing to change, so it writes nothing. ``tags_left``
    lists the seeds that keep a ``trellis`` tag because their resolution is
    not a trellis resolution. It is the same on every run.
    """
    report = MigrationReport()
    for seed_id, record in sorted(store.records().items()):
        status_changed = migrate_status(record)
        trellis_changed = migrate_trellis(record)
        if status_changed:
            report.statuses.append(seed_id)
        if trellis_changed:
            report.trellises.append(seed_id)
        if TRELLIS_TAG in record.tags:
            report.tags_left.append(seed_id)
        if status_changed or trellis_changed:
            store.save(record, touch=False)
    return report
