"""Tests for ``seeds migrate`` and the 0.8.0 reading of ``exploring`` (seeds-a8sy).

Ruled in seeds-txeg (2026-12-02): ``exploring`` is retired and remapped to
``captured``, a trellis tag moves to the ``trellis`` mark when the resolution
says the seed is a trellis, and the migration does not change ``updated_at``.

The commit path carries the most weight here. ``seeds check --gate`` runs at
commit in 23 repos, so the migration commit must pass it, and an unmigrated
store must not fail it.

Every git call goes through ``tests.githelpers``.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from seeds import check as seeds_check
from seeds.cli import GATE_CONFIRM_ENV, main
from seeds.migrate import TRELLIS_RESOLUTION_PREFIX
from seeds.models import SeedMark, SeedStatus
from seeds.seedfile import SeedRecord, path_for_id, read_seed_file, write_seed
from seeds.store import Store
from tests.githelpers import git
from tests.test_check_gate import UPDATED, committed_repo, make_store, record

RESOLVED = UPDATED
TRELLIS_RESOLUTION = (
    f"{TRELLIS_RESOLUTION_PREFIX} `CLAUDE.md` on 2026-09-13: A principle."
)


@pytest.fixture(autouse=True)
def _no_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    """A confirmation leaking in from the caller's shell would pass everything."""
    monkeypatch.delenv(GATE_CONFIRM_ENV, raising=False)


def run(monkeypatch: pytest.MonkeyPatch, root: Path, *args: str) -> Result:
    """Run ``seeds <args>`` from ``root``."""
    monkeypatch.chdir(root)
    return CliRunner().invoke(main, list(args))


def exploring(seed_id: str, **overrides: object) -> SeedRecord:
    return record(
        seed_id,
        status=SeedStatus.EXPLORING,
        body=f"Thinking about {seed_id}.\n",
        **overrides,
    )


def trellis(seed_id: str, **overrides: object) -> SeedRecord:
    """A resolved trellis as 0.7 left it: the resolution and a trellis tag."""
    fields: dict[str, object] = {
        "status": SeedStatus.RESOLVED,
        "resolved_at": RESOLVED,
        "resolution": TRELLIS_RESOLUTION,
        "tags": ["guidance", "trellis"],
        "body": f"Principle {seed_id}.\n",
    }
    fields.update(overrides)
    return record(seed_id, **fields)


def tagged_not_trellis(seed_id: str) -> SeedRecord:
    """A trellis tag on a seed that was never trellised (habituate-ylw's shape)."""
    return record(seed_id, tags=["trellis"], body=f"A candidate {seed_id}.\n")


def plain(count: int, start: int = 50) -> list[SeedRecord]:
    return [
        record(f"seeds-a{index:02d}", title=f"Seed {index}", body=f"Body {index}.\n")
        for index in range(start, start + count)
    ]


def read(seeds_dir: Path, seed_id: str) -> SeedRecord:
    return read_seed_file(path_for_id(seeds_dir, seed_id))


# --- The command ---------------------------------------------------------------


class TestMigrate:
    def test_remaps_exploring_and_moves_trellis_tags(self, tmp_path, monkeypatch):
        seeds_dir = make_store(
            tmp_path,
            exploring("seeds-e01"),
            exploring("seeds-e02"),
            trellis("seeds-t01"),
            tagged_not_trellis("seeds-n01"),
            *plain(3),
        )
        result = run(monkeypatch, tmp_path, "migrate")
        assert result.exit_code == 0, result.output
        assert result.output == (
            "seeds migrate: 3 seed(s) changed; updated_at left as it was.\n"
            "  exploring → captured: 2\n"
            "    seeds-e01\n"
            "    seeds-e02\n"
            "  trellis tag → trellis mark: 1\n"
            "    seeds-t01\n"
            "  not a trellis by resolution; left as a tag: 1\n"
            "    seeds-n01\n"
        )
        assert read(seeds_dir, "seeds-e01").status is SeedStatus.CAPTURED
        moved = read(seeds_dir, "seeds-t01")
        assert moved.tags == ["guidance"]
        assert moved.marks == [SeedMark.TRELLIS]
        left = read(seeds_dir, "seeds-n01")
        assert left.tags == ["trellis"]
        assert left.marks == []

    def test_updated_at_does_not_change(self, tmp_path, monkeypatch):
        seeds_dir = make_store(tmp_path, exploring("seeds-e01"), trellis("seeds-t01"))
        run(monkeypatch, tmp_path, "migrate")
        for seed_id in ("seeds-e01", "seeds-t01"):
            assert read(seeds_dir, seed_id).updated_at == UPDATED

    def test_a_second_run_changes_nothing(self, tmp_path, monkeypatch):
        seeds_dir = make_store(
            tmp_path,
            exploring("seeds-e01"),
            trellis("seeds-t01"),
            tagged_not_trellis("seeds-n01"),
        )
        run(monkeypatch, tmp_path, "migrate")
        before = {p.name: p.read_bytes() for p in (seeds_dir / "seeds").iterdir()}
        result = run(monkeypatch, tmp_path, "migrate")
        assert result.exit_code == 0, result.output
        assert result.output.startswith("seeds migrate: 0 seed(s) changed;")
        assert "  exploring → captured: 0\n" in result.output
        assert "  trellis tag → trellis mark: 0\n" in result.output
        assert "left as a tag: 1\n    seeds-n01\n" in result.output
        after = {p.name: p.read_bytes() for p in (seeds_dir / "seeds").iterdir()}
        assert after == before

    def test_a_trellis_resolution_without_the_tag_still_gets_the_mark(
        self, tmp_path, monkeypatch
    ):
        seeds_dir = make_store(tmp_path, trellis("seeds-t01", tags=[]))
        result = run(monkeypatch, tmp_path, "migrate")
        assert "trellis tag → trellis mark: 1" in result.output
        assert read(seeds_dir, "seeds-t01").marks == [SeedMark.TRELLIS]

    def test_a_seed_already_marked_is_left_alone(self, tmp_path, monkeypatch):
        seeds_dir = make_store(
            tmp_path, trellis("seeds-t01", tags=[], marks=[SeedMark.TRELLIS])
        )
        before = path_for_id(seeds_dir, "seeds-t01").read_bytes()
        result = run(monkeypatch, tmp_path, "migrate")
        assert result.output.startswith("seeds migrate: 0 seed(s) changed;")
        assert path_for_id(seeds_dir, "seeds-t01").read_bytes() == before

    def test_the_resolution_must_start_with_the_trellis_text(
        self, tmp_path, monkeypatch
    ):
        """A resolution that only mentions the text is not a trellis."""
        seeds_dir = make_store(
            tmp_path,
            trellis("seeds-t01", resolution=f"Not done. {TRELLIS_RESOLUTION}"),
        )
        result = run(monkeypatch, tmp_path, "migrate")
        assert "left as a tag: 1\n    seeds-t01\n" in result.output
        assert read(seeds_dir, "seeds-t01").tags == ["guidance", "trellis"]


# --- 0.8.0 still reads exploring ------------------------------------------------


class TestUnmigratedStore:
    def test_ready_and_list_treat_exploring_as_captured(self, tmp_path, monkeypatch):
        make_store(tmp_path, exploring("seeds-e01"), record("seeds-c01"))
        ready = run(monkeypatch, tmp_path, "ready")
        assert "seeds-e01" in ready.output
        assert "seeds-c01" in ready.output
        listed = run(monkeypatch, tmp_path, "list", "--status", "captured")
        assert "seeds-e01" in listed.output
        assert "seeds-c01" in listed.output

    def test_an_ordinary_save_keeps_the_status(self, tmp_path, monkeypatch):
        """No remap on read or on write: only `seeds migrate` remaps (Fix 4)."""
        seeds_dir = make_store(tmp_path, exploring("seeds-e01"))
        result = run(monkeypatch, tmp_path, "update", "seeds-e01", "--add-tag", "x")
        assert result.exit_code == 0, result.output
        saved = read(seeds_dir, "seeds-e01")
        assert saved.status is SeedStatus.EXPLORING
        assert saved.tags == ["x"]

    def test_check_names_exploring_seeds_and_passes(self, tmp_path, monkeypatch):
        make_store(tmp_path, exploring("seeds-e02"), exploring("seeds-e01"))
        result = run(monkeypatch, tmp_path, "check")
        assert result.exit_code == 0, result.output
        assert (
            "seeds check: notice: 2 seed(s) still have the retired status "
            "`exploring` (seeds-e01, seeds-e02). Run `seeds migrate`"
        ) in result.output

    def test_the_gate_names_exploring_seeds_and_passes(self, tmp_path, monkeypatch):
        committed_repo(tmp_path, exploring("seeds-e01"), *plain(3))
        result = run(monkeypatch, tmp_path, "check", "--gate")
        assert result.exit_code == 0, result.output
        assert "`exploring` (seeds-e01)" in result.output

    def test_no_notice_once_migrated(self, tmp_path, monkeypatch):
        make_store(tmp_path, exploring("seeds-e01"))
        run(monkeypatch, tmp_path, "migrate")
        result = run(monkeypatch, tmp_path, "check")
        assert result.exit_code == 0, result.output
        assert "notice" not in result.output


# --- The migration commit passes the gate ---------------------------------------


def migratable_repo(root: Path) -> Path:
    """A committed 20-seed store where the migration changes 12 seeds (60%).

    Both halves of the mass rule are cleared on purpose: 12 seeds is over the
    10-seed floor, and 60% is over 20%. Without the migration reading, the
    status field alone is a mass rewrite.
    """
    return committed_repo(
        root,
        *[exploring(f"seeds-e{index:02d}") for index in range(10)],
        trellis("seeds-t01"),
        trellis("seeds-t02"),
        tagged_not_trellis("seeds-n01"),
        *plain(7),
    )


class TestTheMigrationCommit:
    def test_a_migration_passes_the_gate(self, tmp_path, monkeypatch):
        migratable_repo(tmp_path)
        assert run(monkeypatch, tmp_path, "migrate").exit_code == 0
        result = run(monkeypatch, tmp_path, "check", "--gate")
        assert result.exit_code == 0, result.output
        assert "finding" not in result.output

    def test_without_the_migration_reading_the_gate_refuses(
        self, tmp_path, monkeypatch
    ):
        """The exemption is what lets the commit through, not a lucky count."""
        monkeypatch.setattr(seeds_check, "_as_migrated", lambda before, _after: before)
        migratable_repo(tmp_path)
        run(monkeypatch, tmp_path, "migrate")
        result = run(monkeypatch, tmp_path, "check", "--gate")
        assert result.exit_code == 1
        assert "mass-field-rewrite" in result.output

    def test_a_committed_migration_passes_the_history_audit(
        self, tmp_path, monkeypatch
    ):
        """Plain --against-git audits HEAD~1 against HEAD after the commit."""
        migratable_repo(tmp_path)
        run(monkeypatch, tmp_path, "migrate")
        git(tmp_path, "add", "-A")
        git(tmp_path, "commit", "-q", "-m", "chore(seeds): migrate")
        result = run(monkeypatch, tmp_path, "check", "--against-git")
        assert result.exit_code == 0, result.output
        assert "at HEAD~1" in result.output

    def test_a_sweep_riding_along_with_a_migration_is_refused(
        self, tmp_path, monkeypatch
    ):
        """Exploring seeds resolved in bulk are not the migration's remap."""
        seeds_dir = migratable_repo(tmp_path)
        run(monkeypatch, tmp_path, "migrate")
        store = Store(seeds_dir)
        for index in range(10):
            sweep = store.get(f"seeds-e{index:02d}")
            assert sweep is not None
            sweep.status = SeedStatus.ABANDONED
            sweep.resolved_at = RESOLVED
            write_seed(seeds_dir, sweep)
        result = run(monkeypatch, tmp_path, "check", "--gate")
        assert result.exit_code == 1
        assert "mass-field-rewrite" in result.output

    def test_an_unmigrated_store_reads_as_unchanged(self, tmp_path, monkeypatch):
        """The migration reading must never invent a change on its own."""
        seeds_dir = migratable_repo(tmp_path)
        write_seed(seeds_dir, record("seeds-z01", body="A new seed.\n"))
        result = run(monkeypatch, tmp_path, "check", "--gate")
        assert result.exit_code == 0, result.output
        assert "finding" not in result.output
