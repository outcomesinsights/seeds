"""Tests for seeds CLI commands."""

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from seeds.cli import _seeds_flag_names, main
from seeds.idgen import is_hash_suffix
from seeds.models import (
    RelationType,
    SeedMark,
    SeedStatus,
    SeedType,
    now_utc,
)
from seeds.seedfile import SeedFileError, SeedRecord
from seeds.store import SEEDS_DIR, Store, has_been_edited, new_record
from tests.beadshelpers import (
    call_lines,
    hide_bd,
    install_fake_bd,
    make_beads_workspace,
)
from tests.githelpers import git_init


def _extract_created_id(output: str) -> str:
    """Pull the seed ID out of a 'create' command's 'Created seed: <id>' line.

    Needed since seeds-mlj: next_id() mints hash IDs, so tests can no longer
    assume a fresh 'create'/'jot' produces a predictable sequential ID.
    """
    match = re.search(r"Created seed: (\S+)", output)
    assert match, f"no 'Created seed:' line in output: {output!r}"
    return match.group(1)


def _swap_prefix(seed_id: str, new_prefix: str, old_prefix: str = "seeds") -> str:
    """Return `seed_id` with its prefix replaced: 'seeds-k3n7' -> 'demo-k3n7'.

    Lets a test name the post-rename ID of a seed whose suffix was minted by
    next_id() and is therefore unpredictable.
    """
    assert seed_id.startswith(f"{old_prefix}-"), seed_id
    return f"{new_prefix}{seed_id[len(old_prefix) :]}"


def _extract_jot_id(output: str) -> str:
    """Pull the seed ID out of a 'jot' command's leading '<id>: <thought>' line."""
    match = re.match(r"(\S+):", output)
    assert match, f"no leading '<id>:' in output: {output!r}"
    return match.group(1)


def _store() -> Store:
    """The store for the project the test has chdir'd into."""
    return Store(Path.cwd() / SEEDS_DIR)


def _record(
    id: str,
    title: str,
    content: str = "",
    status: SeedStatus = SeedStatus.CAPTURED,
    seed_type: str = SeedType.IDEA.value,
    tags: list[str] | None = None,
) -> SeedRecord:
    """A seed record, built with the field names these tests were written with.

    ``content``/``id`` rather than ``body``/``seed_id`` so a test that predates
    the seed-file store still reads the way its author wrote it. The record it
    returns is the real thing -- there is no adapter under this, and
    ``store.create`` writes it as a file like any other.
    """
    record = new_record(
        id,
        title,
        body=content,
        status=status,
        seed_type=str(seed_type),
        tags=tags,
    )
    if status in (SeedStatus.RESOLVED, SeedStatus.ABANDONED):
        # resolved_at is required iff the status is terminal, and the writer
        # refuses a record that breaks that -- so a terminal fixture has to
        # carry one (docs/storage-format.md §3).
        record.resolved_at = record.updated_at
    return record


@pytest.fixture
def cli_runner():
    """Create a CLI runner for testing commands."""
    return CliRunner()


@pytest.fixture
def initialized_env():
    """Create a temp directory with an initialized seed-file store.

    The prefix is set explicitly so tests asserting on 'seeds-...' IDs stay
    deterministic regardless of the random tmpdir name.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        original_cwd = os.getcwd()
        os.chdir(tmpdir)
        try:
            store = Store(Path(tmpdir) / SEEDS_DIR)
            store.files_dir.mkdir(parents=True, exist_ok=True)
            store.set_prefix("seeds")
            yield Path(tmpdir)
        finally:
            os.chdir(original_cwd)


@pytest.fixture
def env_with_seeds(initialized_env):
    """Create env with some test seeds."""
    store = Store(initialized_env / SEEDS_DIR)
    for seed_id, title, status in [
        ("seed-test1", "Test Seed 1", SeedStatus.CAPTURED),
        ("seed-test2", "Test Seed 2", SeedStatus.EXPLORING),
        ("seed-test3", "Test Seed 3", SeedStatus.DEFERRED),
        ("seed-test1.1", "Child Seed", SeedStatus.CAPTURED),
    ]:
        store.create(new_record(seed_id, title, status=status))
    yield initialized_env


class TestInitCommand:
    """Tests for 'seeds init' command."""

    def _unconverted(self, tmpdir):
        """A .seeds/ holding only the pre-0.7 JSONL: an unconverted project."""
        seeds_dir = Path(tmpdir) / SEEDS_DIR
        seeds_dir.mkdir(parents=True, exist_ok=True)
        (seeds_dir / "seeds.jsonl").write_text(
            json.dumps(
                {
                    "format_version": 2,
                    "id": "seeds-a1",
                    "title": "From the old store",
                    "content": "",
                    "status": "captured",
                    "seed_type": "idea",
                    "tags": [],
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "updated_at": "2026-01-01T00:00:00+00:00",
                    "resolved_at": None,
                    "resolution": "",
                    "relationships": [],
                }
            )
            + "\n"
        )
        return seeds_dir

    def test_init_points_at_convert_when_only_the_legacy_jsonl_is_present(
        self, cli_runner
    ):
        """The unconverted-repo state: tracked JSONL, no seed files.

        This is bead seeds-1j3's closed loop in its new shape. init used to
        report "already initialized" over a .seeds/ it could not actually use,
        while every other command sent the user to init. The recovery that
        works here is `seeds convert`, and both ends have to name it.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            original_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                self._unconverted(tmpdir)

                result = cli_runner.invoke(main, ["init"])

                assert result.exit_code == 0
                assert "already initialized" not in result.output
                assert "seeds convert" in result.output
            finally:
                os.chdir(original_cwd)

    def test_commands_point_at_convert_when_only_the_legacy_jsonl_is_present(
        self, cli_runner
    ):
        """Other commands name the recovery that actually works."""
        with tempfile.TemporaryDirectory() as tmpdir:
            original_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                self._unconverted(tmpdir)

                result = cli_runner.invoke(main, ["list"])

                assert result.exit_code == 1
                assert "seeds convert" in result.output
                assert "seeds init" not in result.output
            finally:
                os.chdir(original_cwd)

    def test_convert_actually_recovers_that_state(self, cli_runner):
        """The advice has to work, so exercise it rather than trusting it."""
        with tempfile.TemporaryDirectory() as tmpdir:
            original_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                self._unconverted(tmpdir)

                assert cli_runner.invoke(main, ["convert"]).exit_code == 0
                list_result = cli_runner.invoke(main, ["list"])
                assert list_result.exit_code == 0
                assert "seeds-a1" in list_result.output
            finally:
                os.chdir(original_cwd)

    def test_uninitialized_project_still_says_init(self, cli_runner):
        """No .seeds at all is the case where 'seeds init' IS the answer."""
        with tempfile.TemporaryDirectory() as tmpdir:
            original_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                result = cli_runner.invoke(main, ["list"])
                assert result.exit_code == 1
                assert "seeds init" in result.output
            finally:
                os.chdir(original_cwd)

    def test_init_proceeds_on_empty_seeds_dir(self, cli_runner):
        """A bare .seeds with nothing to rehydrate from initializes normally."""
        with tempfile.TemporaryDirectory() as tmpdir:
            original_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                (Path(tmpdir) / SEEDS_DIR).mkdir()
                result = cli_runner.invoke(main, ["init"])
                assert result.exit_code == 0
                assert "Initialized seeds" in result.output
            finally:
                os.chdir(original_cwd)

    def test_init_creates_seeds_directory(self, cli_runner):
        """Verify init creates .seeds directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            original_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                result = cli_runner.invoke(main, ["init"])
                assert result.exit_code == 0
                assert "Initialized seeds" in result.output
                assert (Path(tmpdir) / SEEDS_DIR).exists()
            finally:
                os.chdir(original_cwd)

    def test_init_writes_the_store_s_formatter_config(self, cli_runner):
        """The store carries the options the writer formats bodies with, so a
        plain `mdformat .` over the repo is a no-op on it."""
        with tempfile.TemporaryDirectory() as tmpdir:
            original_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                assert cli_runner.invoke(main, ["init"]).exit_code == 0
                config = Path(tmpdir) / SEEDS_DIR / ".mdformat.toml"
                assert config.exists()
                text = config.read_text()
                assert 'extensions = ["frontmatter", "gfm"]' in text
                assert "number = true" in text
            finally:
                os.chdir(original_cwd)

    def test_init_already_initialized(self, cli_runner, initialized_env):
        """Verify init handles already initialized directory."""
        result = cli_runner.invoke(main, ["init"])
        assert result.exit_code == 0
        assert "already initialized" in result.output

    def test_init_derives_prefix_from_directory(self, cli_runner):
        """Init without --prefix derives prefix from current dir name."""
        with tempfile.TemporaryDirectory() as parent:
            project = Path(parent) / "My_Cool Project"
            project.mkdir()
            original_cwd = os.getcwd()
            os.chdir(project)
            try:
                result = cli_runner.invoke(main, ["init"])
                assert result.exit_code == 0
                assert "Project prefix: my-cool-project" in result.output
                store = _store()
                assert store.get_prefix() == "my-cool-project"
            finally:
                os.chdir(original_cwd)

    def test_init_with_explicit_prefix(self, cli_runner):
        """Init with --prefix overrides the directory-derived default."""
        with tempfile.TemporaryDirectory() as tmpdir:
            original_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                result = cli_runner.invoke(main, ["init", "--prefix", "myproj"])
                assert result.exit_code == 0
                assert "Project prefix: myproj" in result.output
                store = _store()
                assert store.get_prefix() == "myproj"
            finally:
                os.chdir(original_cwd)

    def test_init_with_invalid_prefix_errors(self, cli_runner):
        """Init rejects prefixes that can't be sanitized into validity."""
        with tempfile.TemporaryDirectory() as tmpdir:
            original_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                result = cli_runner.invoke(main, ["init", "--prefix", "!!!"])
                assert result.exit_code != 0
                assert "invalid prefix" in result.output.lower()
            finally:
                os.chdir(original_cwd)


class TestRenamePrefixCommand:
    """Tests for 'seeds rename-prefix' command.

    Database.rename_prefix() only rewrites IDs whose suffix is purely
    numeric (its guard against renaming something like 'seeds-experiment')
    — since seeds-mlj, fresh 'jot'/'create' output is a base36 hash suffix,
    which never matches. So rename-prefix is now only meaningful for
    legacy sequential IDs; tests that need renamable IDs seed the DB
    directly with 'seeds-N' rows to simulate that legacy data instead of
    minting them via the CLI.
    """

    def test_rename_prefix_rewrites_ids(self, cli_runner, initialized_env):
        """rename-prefix rewrites all seed IDs and updates config."""
        store = _store()
        store.create(_record(id="seeds-1", title="first"))
        store.create(_record(id="seeds-2", title="second"))

        result = cli_runner.invoke(main, ["rename-prefix", "myproj"])
        assert result.exit_code == 0
        assert "Renamed 2 IDs" in result.output
        assert "seeds-1 → myproj-1" in result.output

        store = _store()
        assert store.get_prefix() == "myproj"
        assert store.get("myproj-1") is not None
        assert store.get("seeds-1") is None

    def test_rename_prefix_sanitizes(self, cli_runner, initialized_env):
        """rename-prefix sanitizes input before applying."""
        cli_runner.invoke(main, ["jot", "first"])

        result = cli_runner.invoke(main, ["rename-prefix", "My Project"])
        assert result.exit_code == 0
        assert "sanitized prefix to 'my-project'" in result.output

        store = _store()
        assert store.get_prefix() == "my-project"

    def test_rename_prefix_rejects_invalid(self, cli_runner, initialized_env):
        """rename-prefix exits non-zero on irrecoverable input."""
        result = cli_runner.invoke(main, ["rename-prefix", "!!!"])
        assert result.exit_code != 0
        assert "invalid prefix" in result.output.lower()

    def test_rename_prefix_noop_when_same(self, cli_runner, initialized_env):
        """rename-prefix to the current prefix is a no-op."""
        result = cli_runner.invoke(main, ["rename-prefix", "seeds"])
        assert result.exit_code == 0
        assert "already set" in result.output

    def test_prefix_command_shows_current(self, cli_runner, initialized_env):
        """seeds prefix prints the configured prefix."""
        result = cli_runner.invoke(main, ["prefix"])
        assert result.exit_code == 0
        assert result.output.strip() == "seeds"

    def test_rename_prefix_rewrites_children(self, cli_runner, initialized_env):
        """rename-prefix rewrites child IDs and updates parent references."""
        store = _store()
        store.create(_record(id="seeds-1", title="parent"))
        store.create(_record(id="seeds-1.1", title="child"))

        result = cli_runner.invoke(main, ["rename-prefix", "demo"])
        assert result.exit_code == 0
        assert "seeds-1 → demo-1" in result.output
        assert "seeds-1.1 → demo-1.1" in result.output

        # The child should still be a child of the renamed parent.
        result = cli_runner.invoke(main, ["show", "demo-1.1"])
        assert result.exit_code == 0
        assert "child" in result.output.lower()

    def test_rename_prefix_renames_the_files_themselves(
        self, cli_runner, initialized_env
    ):
        """The filename IS the id (docs/storage-format.md §1.1).

        This replaces a check that the JSONL was re-exported with the new ids.
        There is no export to re-run now, and the equivalent -- the only place
        the new id can land -- is the file's own name. A rename that rewrote
        frontmatter and left the old filenames would leave every `seeds show`
        computing a path that is not there.
        """
        store = _store()
        store.create(_record(id="seeds-1", title="alpha"))
        store.create(_record(id="seeds-2", title="beta"))

        result = cli_runner.invoke(main, ["rename-prefix", "demo"])
        assert result.exit_code == 0

        names = sorted(p.name for p in _store().files_dir.glob("*.md"))
        assert names == ["demo-1.md", "demo-2.md"]
        assert _store().get("demo-1").id == "demo-1"

    def test_rename_prefix_rewrites_body_refs(self, cli_runner, initialized_env):
        """rename-prefix rewrites ID refs inside seed content by default."""
        store = _store()
        store.create(_record(id="seeds-1", title="target"))
        create_result = cli_runner.invoke(
            main, ["create", "--title", "hub", "--content", "see seeds-1"]
        )
        hub_id = _extract_created_id(create_result.output)

        result = cli_runner.invoke(main, ["rename-prefix", "demo"])
        assert result.exit_code == 0
        assert "Rewrote 1 ID reference" in result.output

        # The hub's own hash ID is renamed along with everything else under
        # the old prefix, and the "seeds-1" reference inside its content is
        # rewritten too.
        new_hub_id = _swap_prefix(hub_id, "demo")
        result = cli_runner.invoke(main, ["show", new_hub_id])
        assert result.exit_code == 0
        assert "see demo-1" in result.output

    def test_rename_prefix_no_rewrite_bodies(self, cli_runner, initialized_env):
        """--no-rewrite-bodies leaves seed content alone."""
        store = _store()
        store.create(_record(id="seeds-1", title="target"))
        create_result = cli_runner.invoke(
            main, ["create", "--title", "hub", "--content", "see seeds-1"]
        )
        hub_id = _extract_created_id(create_result.output)

        result = cli_runner.invoke(
            main, ["rename-prefix", "demo", "--no-rewrite-bodies"]
        )
        assert result.exit_code == 0
        assert "body" not in result.output.lower()

        # The hub itself is renamed (its ID carries the prefix); only its
        # body text is left alone.
        new_hub_id = _swap_prefix(hub_id, "demo")
        result = cli_runner.invoke(main, ["show", new_hub_id])
        assert result.exit_code == 0
        # Reference is now stale — the seeds-1 in body wasn't rewritten.
        assert "see seeds-1" in result.output

    def test_rename_prefix_dry_run(self, cli_runner, initialized_env):
        """--dry-run reports what would change without writing."""
        store = _store()
        store.create(_record(id="seeds-1", title="target"))
        create_result = cli_runner.invoke(
            main, ["create", "--title", "hub", "--content", "see seeds-1"]
        )
        hub_id = _extract_created_id(create_result.output)

        result = cli_runner.invoke(main, ["rename-prefix", "demo", "--dry-run"])
        assert result.exit_code == 0
        assert "DRY RUN" in result.output
        # Both the planted sequential ID and the hub's hash ID are reported.
        assert "Would rename 2 IDs" in result.output
        assert "Would rewrite 1 ID reference" in result.output
        assert "seeds-1 → demo-1" in result.output
        assert f"{hub_id} → {_swap_prefix(hub_id, 'demo')}" in result.output
        assert "see seeds-1" in result.output  # old snippet
        assert "see demo-1" in result.output  # new snippet
        assert "Run without --dry-run" in result.output

        # Nothing was actually written.
        store = _store()
        assert store.get_prefix() == "seeds"
        assert store.get("seeds-1") is not None
        assert store.get("demo-1") is None

    def test_rename_prefix_then_show_covers_both_id_shapes(
        self, cli_runner, initialized_env
    ):
        """rename-prefix + show work identically for every ID shape (seeds-skc).

        The three suffixes below are planted rather than minted so the case is
        deterministic. Before seeds-skc, rename-prefix classified IDs with
        ``int(suffix)``: 'seeds-060' (an all-digit base36 hash) was renamed
        while 'seeds-k3n7' was not, so whether the suite passed depended on
        which hash next_id() happened to emit.
        """
        store = _store()
        store.create(_record(id="seeds-112", title="grandfathered sequential"))
        store.create(_record(id="seeds-060", title="all-digit base36 hash"))
        store.create(_record(id="seeds-k3n7", title="alphanumeric base36 hash"))
        store.create(_record(id="seeds-k3n7.1", title="child of a hash ID"))

        result = cli_runner.invoke(main, ["rename-prefix", "demo"])
        assert result.exit_code == 0
        for old_id in ("seeds-112", "seeds-060", "seeds-k3n7", "seeds-k3n7.1"):
            assert f"{old_id} → {_swap_prefix(old_id, 'demo')}" in result.output
        assert "Renamed 4 IDs" in result.output

        # Every new ID resolves through show; no old ID survives.
        for old_id in ("seeds-112", "seeds-060", "seeds-k3n7", "seeds-k3n7.1"):
            new_id = _swap_prefix(old_id, "demo")
            found = cli_runner.invoke(main, ["show", new_id])
            assert found.exit_code == 0, f"show {new_id} failed: {found.output}"
            gone = cli_runner.invoke(main, ["show", old_id])
            assert gone.exit_code == 1
            assert "not found" in gone.output

    def test_rename_prefix_rewrites_body_refs_for_both_id_shapes(
        self, cli_runner, initialized_env
    ):
        """Body refs to hash IDs are rewritten too, so they don't go stale.

        Renaming a hash ID without rewriting references to it would strand
        every mention of it in another seed's text.
        """
        store = _store()
        store.create(_record(id="seeds-112", title="sequential target"))
        store.create(_record(id="seeds-k3n7", title="hash target"))
        store.create(
            _record(
                id="seeds-abc1",
                title="hub",
                content="see seeds-112 and seeds-k3n7 (seeds-related work)",
            )
        )

        result = cli_runner.invoke(main, ["rename-prefix", "demo"])
        assert result.exit_code == 0
        assert "Rewrote 2 ID reference" in result.output

        result = cli_runner.invoke(main, ["show", "demo-abc1"])
        assert result.exit_code == 0
        assert "see demo-112 and demo-k3n7" in result.output
        # 'seeds-related' is base36-shaped but isn't a seed, so it's prose.
        assert "seeds-related work" in result.output


class TestJotCommand:
    """Tests for 'seeds jot' command."""

    def test_jot_creates_seed(self, cli_runner, initialized_env):
        """Verify jot creates a captured seed."""
        result = cli_runner.invoke(main, ["jot", "My quick thought"])
        assert result.exit_code == 0
        assert "seeds-" in result.output
        assert "My quick thought" in result.output

        # Verify seed was created
        store = _store()
        seeds = store.list_seeds()
        assert len(seeds) == 1
        assert seeds[0].title == "My quick thought"
        assert seeds[0].status == SeedStatus.CAPTURED

    def test_jot_requires_init(self, cli_runner):
        """Verify jot fails if not initialized."""
        with tempfile.TemporaryDirectory() as tmpdir:
            original_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                result = cli_runner.invoke(main, ["jot", "Test"])
                assert result.exit_code != 0
                assert "not initialized" in result.output
            finally:
                os.chdir(original_cwd)


class TestCreateCommand:
    """Tests for 'seeds create' command."""

    def test_create_with_title_only(self, cli_runner, initialized_env):
        """Verify create with just title works."""
        result = cli_runner.invoke(main, ["create", "--title", "New Idea"])
        assert result.exit_code == 0
        assert "Created seed" in result.output
        assert "New Idea" in result.output

    def test_create_with_type_and_tags(self, cli_runner, initialized_env):
        """Verify create with type and tags works."""
        result = cli_runner.invoke(
            main,
            [
                "create",
                "--title",
                "Decision",
                "--type",
                "decision",
                "--tags",
                "important,urgent",
            ],
        )
        assert result.exit_code == 0

        store = _store()
        seeds = store.list_seeds()
        assert len(seeds) == 1
        assert seeds[0].seed_type == SeedType.DECISION
        assert seeds[0].tags == ["important", "urgent"]

    def test_create_with_parent(self, cli_runner, env_with_seeds):
        """Verify create with parent creates child seed."""
        result = cli_runner.invoke(
            main,
            ["create", "--title", "New Child", "--parent", "seed-test1"],
        )
        assert result.exit_code == 0
        assert "seed-test1." in result.output
        assert "Parent: seed-test1" in result.output

    def test_create_with_invalid_parent(self, cli_runner, initialized_env):
        """Verify create with invalid parent fails."""
        result = cli_runner.invoke(
            main,
            ["create", "--title", "Child", "--parent", "nonexistent"],
        )
        assert result.exit_code != 0
        assert "not found" in result.output


class TestListCommand:
    """Tests for 'seeds list' command."""

    def test_list_empty(self, cli_runner, initialized_env):
        """Verify list shows no seeds message when empty."""
        result = cli_runner.invoke(main, ["list"])
        assert result.exit_code == 0
        assert "No seeds found" in result.output

    def test_list_shows_seeds(self, cli_runner, env_with_seeds):
        """Verify list shows all non-terminal seeds."""
        result = cli_runner.invoke(main, ["list"])
        assert result.exit_code == 0
        assert "seed-test1" in result.output
        assert "seed-test2" in result.output
        assert "seed-test3" in result.output

    def test_list_filter_by_status(self, cli_runner, env_with_seeds):
        """Verify list can filter by status.

        `--status captured` includes the retired `exploring` (seed-test2), and
        `--status exploring` still finds only the unmigrated seed (seeds-a8sy).
        """
        result = cli_runner.invoke(main, ["list", "--status", "captured"])
        assert result.exit_code == 0
        assert "seed-test1" in result.output
        assert "seed-test2" in result.output
        assert "seed-test3" not in result.output
        result = cli_runner.invoke(main, ["list", "--status", "exploring"])
        assert result.exit_code == 0
        assert "seed-test2" in result.output
        assert "seed-test1:" not in result.output

    def test_list_since_includes_recent(self, cli_runner, env_with_seeds):
        """--since=1d should include seeds just created in the fixture."""
        result = cli_runner.invoke(main, ["list", "--since", "1d"])
        assert result.exit_code == 0
        assert "seed-test1" in result.output

    def test_list_since_excludes_old(self, cli_runner, env_with_seeds):
        """--since=2026-12-01 (far future) should exclude all fixture seeds."""
        result = cli_runner.invoke(main, ["list", "--since", "2099-01-01"])
        assert result.exit_code == 0
        assert "No seeds found" in result.output

    def test_list_since_iso_date(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(main, ["list", "--since", "2020-01-01"])
        assert result.exit_code == 0
        assert "seed-test1" in result.output

    def test_list_since_invalid_value(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(main, ["list", "--since", "not-a-date"])
        assert result.exit_code != 0
        assert "Unrecognized" in result.output

    def test_list_sort_updated(self, cli_runner, env_with_seeds):
        """--sort=updated should succeed and produce all open seeds."""
        result = cli_runner.invoke(main, ["list", "--sort", "updated"])
        assert result.exit_code == 0
        assert "seed-test1" in result.output
        assert "seed-test2" in result.output

    def test_list_sort_default_is_created(self, cli_runner, env_with_seeds):
        """Default sort behavior unchanged when no --sort given."""
        result = cli_runner.invoke(main, ["list"])
        assert result.exit_code == 0
        # All 4 fixture seeds present
        for sid in ["seed-test1", "seed-test2", "seed-test3", "seed-test1.1"]:
            assert sid in result.output


class TestRecentCommand:
    """Tests for 'seeds recent' alias."""

    def test_recent_default_window(self, cli_runner, env_with_seeds):
        """Default 7d window includes fixture seeds created moments ago."""
        result = cli_runner.invoke(main, ["recent"])
        assert result.exit_code == 0
        assert "seed-test1" in result.output

    def test_recent_explicit_since(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(main, ["recent", "--since", "today"])
        assert result.exit_code == 0
        assert "seed-test1" in result.output

    def test_recent_empty_window(self, cli_runner, env_with_seeds):
        """Far-future --since produces 'no seeds' message."""
        result = cli_runner.invoke(main, ["recent", "--since", "2099-01-01"])
        assert result.exit_code == 0
        assert "No seeds updated since" in result.output

    def test_recent_invalid_since(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(main, ["recent", "--since", "not-a-date"])
        assert result.exit_code != 0
        assert "Unrecognized" in result.output


class TestShowCommand:
    """Tests for 'seeds show' command."""

    def test_show_displays_seed(self, cli_runner, env_with_seeds):
        """Verify show displays seed details."""
        result = cli_runner.invoke(main, ["show", "seed-test1"])
        assert result.exit_code == 0
        assert "seed-test1" in result.output
        assert "Test Seed 1" in result.output
        assert "Status: captured" in result.output

    def test_show_not_found(self, cli_runner, initialized_env):
        """Verify show handles nonexistent seed."""
        result = cli_runner.invoke(main, ["show", "nonexistent"])
        assert result.exit_code != 0
        assert "not found" in result.output

    def test_show_displays_resolution(self, cli_runner, env_with_seeds):
        """Verify show displays resolution for resolved seeds."""
        # Resolve with resolution text
        cli_runner.invoke(
            main,
            ["resolve", "seed-test2", "--resolution", "Decided to use approach B"],
        )

        result = cli_runner.invoke(main, ["show", "seed-test2"])
        assert result.exit_code == 0
        assert "Resolution: Decided to use approach B" in result.output

    def test_show_with_children(self, cli_runner, env_with_seeds):
        """Verify show displays children."""
        result = cli_runner.invoke(main, ["show", "seed-test1"])
        assert result.exit_code == 0
        assert "Children:" in result.output
        assert "seed-test1.1" in result.output

    def test_show_prints_marks_when_present(self, cli_runner, env_with_seeds):
        store = _store()
        record = store.get("seed-test1")
        record.marks = [SeedMark.TRELLIS, SeedMark.ASKS_FOR_WORK]
        store.save(record)

        result = cli_runner.invoke(main, ["show", "seed-test1"])
        assert result.exit_code == 0, result.output
        assert "  Marks: trellis, asks-for-work\n" in result.output

    def test_show_renders_both_ends_of_a_supersede_link(
        self, cli_runner, env_with_seeds
    ):
        """Written through the store, as no CLI verb writes this type in 0.7.4."""
        store = _store()
        store.link("seed-test2", "seed-test1", RelationType.SUPERSEDES)

        newer = cli_runner.invoke(main, ["show", "seed-test2"])
        assert newer.exit_code == 0, newer.output
        assert "  Supersedes: seed-test1\n" in newer.output
        assert "Superseded by:" not in newer.output

        older = cli_runner.invoke(main, ["show", "seed-test1"])
        assert older.exit_code == 0, older.output
        assert "  Superseded by: seed-test2\n" in older.output
        assert "Supersedes:" not in older.output

    def test_show_prints_no_marks_line_without_marks(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(main, ["show", "seed-test1"])
        assert result.exit_code == 0, result.output
        assert "Marks:" not in result.output


class TestStatusCommands:
    """Tests for status change commands (reopen, defer, resolve, abandon)."""

    def test_reopen_returns_a_deferred_seed_to_captured(
        self, cli_runner, env_with_seeds
    ):
        """reopen sets captured. It replaces explore's status-change test."""
        result = cli_runner.invoke(main, ["reopen", "seed-test3"])
        assert result.exit_code == 0, result.output
        assert "Reopened" in result.output

        seed = _store().get("seed-test3")
        assert seed.status == SeedStatus.CAPTURED
        assert seed.resolved_at is None

    def test_defer_changes_status(self, cli_runner, env_with_seeds):
        """Verify defer changes status to deferred."""
        result = cli_runner.invoke(
            main, ["defer", "seed-test1", "-r", "revisit when it matters"]
        )
        assert result.exit_code == 0
        assert "Deferred" in result.output

        store = _store()
        seed = store.get("seed-test1")
        assert seed.status == SeedStatus.DEFERRED

    def test_resolve_changes_status(self, cli_runner, env_with_seeds):
        """Verify resolve changes status to resolved."""
        result = cli_runner.invoke(main, ["resolve", "seed-test2"])
        assert result.exit_code == 0
        assert "Resolved" in result.output

        store = _store()
        seed = store.get("seed-test2")
        assert seed.status == SeedStatus.RESOLVED
        assert seed.resolved_at is not None
        assert seed.resolution == ""

    def test_resolve_with_resolution(self, cli_runner, env_with_seeds):
        """Verify resolve captures resolution text."""
        result = cli_runner.invoke(
            main,
            ["resolve", "seed-test2", "--resolution", "Shipped in PR #42"],
        )
        assert result.exit_code == 0
        assert "Resolved" in result.output
        assert "Shipped in PR #42" in result.output

        store = _store()
        seed = store.get("seed-test2")
        assert seed.status == SeedStatus.RESOLVED
        assert seed.resolution == "Shipped in PR #42"

    def test_abandon_changes_status(self, cli_runner, env_with_seeds):
        """Verify abandon changes status to abandoned."""
        result = cli_runner.invoke(main, ["abandon", "seed-test2"])
        assert result.exit_code == 0
        assert "Abandoned" in result.output

        store = _store()
        seed = store.get("seed-test2")
        assert seed.status == SeedStatus.ABANDONED

    def test_abandon_with_reason(self, cli_runner, env_with_seeds):
        """Verify abandon captures reason in resolution field."""
        result = cli_runner.invoke(
            main,
            ["abandon", "seed-test2", "--reason", "Not feasible"],
        )
        assert result.exit_code == 0
        assert "Not feasible" in result.output

        store = _store()
        seed = store.get("seed-test2")
        assert seed.resolution == "Not feasible"


class TestTrellisCommand:
    """Tests for 'seeds trellis' command (trellis output mode)."""

    def test_trellis_creates_section_in_fresh_file(self, cli_runner, env_with_seeds):
        """Writing to a fresh file creates the section and the principle."""
        target = env_with_seeds / "TRELLISES.md"
        result = cli_runner.invoke(
            main,
            [
                "trellis",
                "seed-test2",
                "--to",
                str(target),
                "--as",
                "Prefer boring technology",
            ],
        )
        assert result.exit_code == 0
        assert target.exists()
        text = target.read_text(encoding="utf-8")
        assert "## Principles" in text
        assert "Prefer boring technology" in text

    def test_trellis_does_not_duplicate_existing_heading(
        self, cli_runner, env_with_seeds
    ):
        """Appending to a file that already has the section keeps one heading."""
        target = env_with_seeds / "CONTEXT.md"
        target.write_text(
            "# Project Context\n\n"
            "## Principles\n\n"
            "- Existing principle — seed-test1, 2020-01-01\n\n"
            "## Other Notes\n\n"
            "Some trailing prose.\n",
            encoding="utf-8",
        )
        result = cli_runner.invoke(
            main,
            [
                "trellis",
                "seed-test2",
                "--to",
                str(target),
                "--as",
                "New principle here",
            ],
        )
        assert result.exit_code == 0
        text = target.read_text(encoding="utf-8")
        assert text.count("## Principles") == 1
        # The new bullet lands inside the section, before the following heading.
        assert text.index("New principle here") < text.index("## Other Notes")

    def test_trellis_bullet_has_id_and_date(self, cli_runner, env_with_seeds):
        """The appended bullet cites the seed ID and an ISO (YYYY-MM-DD) date."""
        target = env_with_seeds / "TRELLISES.md"
        result = cli_runner.invoke(
            main,
            ["trellis", "seed-test2", "--to", str(target), "--as", "A principle"],
        )
        assert result.exit_code == 0
        text = target.read_text(encoding="utf-8")
        bullets = [ln for ln in text.splitlines() if ln.startswith("- ")]
        assert len(bullets) == 1
        assert "seed-test2" in bullets[0]
        assert re.search(r"\d{4}-\d{2}-\d{2}", bullets[0])

    def test_trellis_resolution_names_target_file(self, cli_runner, env_with_seeds):
        """The resolved seed's resolution names the target file path."""
        target = env_with_seeds / "TRELLISES.md"
        result = cli_runner.invoke(
            main,
            ["trellis", "seed-test2", "--to", str(target), "--as", "A principle"],
        )
        assert result.exit_code == 0
        store = _store()
        seed = store.get("seed-test2")
        assert str(target) in seed.resolution

    def test_trellis_mark_idempotent(self, cli_runner, env_with_seeds):
        """Marks the seed 'trellis', without duplicating on repeat, and no tag."""
        target = env_with_seeds / "TRELLISES.md"
        args = ["trellis", "seed-test2", "--to", str(target), "--as", "A principle"]
        assert cli_runner.invoke(main, args).exit_code == 0
        # Run it a second time — the mark must not be duplicated.
        assert cli_runner.invoke(main, args).exit_code == 0
        store = _store()
        seed = store.get("seed-test2")
        assert seed.marks == [SeedMark.TRELLIS]
        assert "trellis" not in seed.tags
        text = (env_with_seeds / ".seeds/seeds/seed-test2.md").read_text()
        assert "marks:\n  - trellis\n" in text

    def test_trellis_keeps_an_existing_trellis_tag(self, cli_runner, env_with_seeds):
        """A pre-0.8 trellis tag stays: the migration moves those, not trellis."""
        store = _store()
        record = store.get("seed-test2")
        record.tags = ["design", "trellis"]
        store.save(record)
        target = env_with_seeds / "TRELLISES.md"
        result = cli_runner.invoke(
            main,
            ["trellis", "seed-test2", "--to", str(target), "--as", "A principle"],
        )
        assert result.exit_code == 0, result.output
        seed = _store().get("seed-test2")
        assert seed.tags == ["design", "trellis"]
        assert seed.marks == [SeedMark.TRELLIS]

    def test_trellis_resolves_by_default(self, cli_runner, env_with_seeds):
        """Making a trellis resolves the seed by default."""
        target = env_with_seeds / "TRELLISES.md"
        result = cli_runner.invoke(
            main,
            ["trellis", "seed-test2", "--to", str(target), "--as", "A principle"],
        )
        assert result.exit_code == 0
        store = _store()
        seed = store.get("seed-test2")
        assert seed.status == SeedStatus.RESOLVED
        assert seed.resolved_at is not None

    def test_trellis_no_resolve_keeps_status(self, cli_runner, env_with_seeds):
        """With --no-resolve the status is unchanged and the seed stays queryable."""
        target = env_with_seeds / "TRELLISES.md"
        result = cli_runner.invoke(
            main,
            [
                "trellis",
                "seed-test2",
                "--to",
                str(target),
                "--as",
                "A principle",
                "--no-resolve",
            ],
        )
        assert result.exit_code == 0
        store = _store()
        seed = store.get("seed-test2")
        assert seed.status == SeedStatus.EXPLORING
        # --no-resolve still sets the marker: the principle is in the file.
        assert seed.marks == [SeedMark.TRELLIS]
        listed = cli_runner.invoke(main, ["list", "--mark", "trellis"])
        assert listed.exit_code == 0
        assert "seed-test2" in listed.output

    def test_trellis_nonexistent_exits_nonzero(self, cli_runner, env_with_seeds):
        """Running trellis on an unknown seed id exits non-zero."""
        target = env_with_seeds / "TRELLISES.md"
        result = cli_runner.invoke(
            main,
            ["trellis", "does-not-exist", "--to", str(target), "--as", "X"],
        )
        assert result.exit_code != 0
        assert "not found" in result.output


class TestMarks:
    """Markers (seeds-txeg): set by a command at resolution, never removed."""

    def test_resolve_asks_for_work_sets_the_mark(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(
            main, ["resolve", "seed-test2", "-r", "Build it", "--asks-for-work"]
        )
        assert result.exit_code == 0, result.output
        assert "Marks: asks-for-work" in result.output
        seed = _store().get("seed-test2")
        assert seed.status == SeedStatus.RESOLVED
        assert seed.resolution == "Build it"
        assert seed.marks == [SeedMark.ASKS_FOR_WORK]
        assert seed.tags == []

    def test_resolve_without_the_flag_sets_no_mark(self, cli_runner, env_with_seeds):
        assert cli_runner.invoke(main, ["resolve", "seed-test2"]).exit_code == 0
        assert _store().get("seed-test2").marks == []

    def test_asks_for_work_is_gated_and_writes_nothing(
        self, cli_runner, env_with_seeds
    ):
        """The resolve gate runs first: a refused resolve sets no mark."""
        path = env_with_seeds / ".seeds/seeds/seed-test1.md"
        before = path.read_bytes()
        result = cli_runner.invoke(main, ["resolve", "seed-test1", "--asks-for-work"])
        assert result.exit_code == 1
        assert "seed-test1 cannot be resolved" in result.output
        assert path.read_bytes() == before

    def test_asks_for_work_after_trellis_keeps_both(self, cli_runner, env_with_seeds):
        target = env_with_seeds / "TRELLISES.md"
        args = ["trellis", "seed-test2", "--to", str(target), "--as", "P"]
        assert cli_runner.invoke(main, [*args, "--no-resolve"]).exit_code == 0
        result = cli_runner.invoke(main, ["resolve", "seed-test2", "--asks-for-work"])
        assert result.exit_code == 0, result.output
        assert _store().get("seed-test2").marks == [
            SeedMark.TRELLIS,
            SeedMark.ASKS_FOR_WORK,
        ]

    def test_reopen_leaves_marks_alone(self, cli_runner, env_with_seeds):
        assert (
            cli_runner.invoke(
                main, ["resolve", "seed-test2", "--asks-for-work"]
            ).exit_code
            == 0
        )
        result = cli_runner.invoke(main, ["reopen", "seed-test2", "-r", "Not yet"])
        assert result.exit_code == 0, result.output
        seed = _store().get("seed-test2")
        assert seed.status == SeedStatus.CAPTURED
        assert seed.marks == [SeedMark.ASKS_FOR_WORK]

    def _mark(self, seed_id, *marks, status=None):
        store = _store()
        record = store.get(seed_id)
        record.marks = list(marks)
        if status is not None:
            record.status = status
            record.resolved_at = record.updated_at
        store.save(record)

    def test_list_mark_filter_includes_terminal_seeds(self, cli_runner, env_with_seeds):
        self._mark("seed-test1.1", SeedMark.TRELLIS)
        self._mark("seed-test2", SeedMark.TRELLIS, status=SeedStatus.RESOLVED)
        self._mark("seed-test3", SeedMark.ASKS_FOR_WORK, status=SeedStatus.ABANDONED)

        result = cli_runner.invoke(main, ["list", "--mark", "trellis"])
        assert result.exit_code == 0, result.output
        lines = result.output.splitlines()
        assert len(lines) == 2
        assert any("seed-test2" in line for line in lines)
        assert any("seed-test1.1" in line for line in lines)

        result = cli_runner.invoke(main, ["list", "--mark", "asks-for-work"])
        assert result.exit_code == 0, result.output
        assert "seed-test3" in result.output
        assert "seed-test2" not in result.output

    def test_list_mark_is_narrowed_by_status(self, cli_runner, env_with_seeds):
        self._mark("seed-test1.1", SeedMark.TRELLIS)
        self._mark("seed-test2", SeedMark.TRELLIS, status=SeedStatus.RESOLVED)
        result = cli_runner.invoke(
            main, ["list", "--mark", "trellis", "--status", "captured"]
        )
        assert result.exit_code == 0, result.output
        assert "seed-test1.1" in result.output
        assert "seed-test2" not in result.output

    def test_list_mark_refuses_an_unknown_marker(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(main, ["list", "--mark", "lodestone"])
        assert result.exit_code == 2
        assert "'trellis'" in result.output
        assert "'asks-for-work'" in result.output

    def test_list_and_ready_show_marks_before_tags(self, cli_runner, env_with_seeds):
        store = _store()
        record = store.get("seed-test1.1")
        record.marks = [SeedMark.TRELLIS, SeedMark.ASKS_FOR_WORK]
        record.tags = ["design"]
        store.save(record)
        line = "○ seed-test1.1: Child Seed [trellis, asks-for-work] [design]"
        for command in (["list"], ["ready"]):
            result = cli_runner.invoke(main, command)
            assert result.exit_code == 0, result.output
            assert line in result.output.splitlines(), result.output


class TestResolveGate:
    """The resolve gate (bead seeds-29ml): refuse before any write, on every path.

    env_with_seeds gives seed-test1 a captured child, seed-test1.1.
    """

    def test_resolve_refuses_an_open_child_and_writes_nothing(
        self, cli_runner, env_with_seeds
    ):
        before = (env_with_seeds / ".seeds/seeds/seed-test1.md").read_bytes()
        result = cli_runner.invoke(main, ["resolve", "seed-test1", "-r", "done"])

        assert result.exit_code == 1
        assert "seed-test1 cannot be resolved" in result.output
        assert "seed-test1.1 (child, captured): Child Seed" in result.output
        assert "--allow-open" in result.output
        assert 'seeds defer <id> -r "revisit when' in result.output
        assert "seeds abandon <id>" in result.output
        after = (env_with_seeds / ".seeds/seeds/seed-test1.md").read_bytes()
        assert after == before

    def test_resolve_allow_open_overrides(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(main, ["resolve", "seed-test1", "--allow-open"])
        assert result.exit_code == 0
        assert _store().get("seed-test1").status == SeedStatus.RESOLVED

    def test_a_deferred_child_does_not_block_resolve(self, cli_runner, env_with_seeds):
        assert (
            cli_runner.invoke(
                main, ["defer", "seed-test1.1", "-r", "revisit when it matters"]
            ).exit_code
            == 0
        )
        result = cli_runner.invoke(main, ["resolve", "seed-test1"])
        assert result.exit_code == 0
        assert _store().get("seed-test1").status == SeedStatus.RESOLVED

    def test_resolve_refuses_an_open_question_seed(self, cli_runner, env_with_seeds):
        asked = cli_runner.invoke(main, ["ask", "Which one?", "--seed", "seed-test2"])
        assert asked.exit_code == 0
        result = cli_runner.invoke(main, ["resolve", "seed-test2"])
        assert result.exit_code == 1
        assert "(question, captured): Which one?" in result.output
        assert "seeds answer <question-id>" in result.output

    def test_resolve_refuses_an_unanswered_body_question_list(
        self, cli_runner, env_with_seeds
    ):
        _store().create(
            _record("seed-body", "Body", content="## Open questions\n\n- Which?\n")
        )
        result = cli_runner.invoke(main, ["resolve", "seed-body"])
        assert result.exit_code == 1
        assert "body line 1: ## Open questions" in result.output
        assert "RULED YYYY-MM-DD" in result.output

    def test_abandon_is_not_gated(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(main, ["abandon", "seed-test1"])
        assert result.exit_code == 0
        assert _store().get("seed-test1").status == SeedStatus.ABANDONED

    def test_trellis_refuses_before_it_writes_the_target_file(
        self, cli_runner, env_with_seeds
    ):
        target = env_with_seeds / "TRELLISES.md"
        result = cli_runner.invoke(
            main, ["trellis", "seed-test1", "--to", str(target), "--as", "P"]
        )
        assert result.exit_code == 1
        assert "seed-test1 cannot be resolved" in result.output
        assert not target.exists()
        seed = _store().get("seed-test1")
        assert seed.status == SeedStatus.CAPTURED
        assert "trellis" not in seed.tags
        assert seed.marks == []

    def test_trellis_allow_open_overrides(self, cli_runner, env_with_seeds):
        target = env_with_seeds / "TRELLISES.md"
        result = cli_runner.invoke(
            main,
            ["trellis", "seed-test1", "--to", str(target), "--as", "P", "--allow-open"],
        )
        assert result.exit_code == 0
        assert target.exists()
        assert _store().get("seed-test1").status == SeedStatus.RESOLVED

    def test_trellis_no_resolve_is_not_gated(self, cli_runner, env_with_seeds):
        """The seed stays open, so nothing ends the discussion."""
        target = env_with_seeds / "TRELLISES.md"
        result = cli_runner.invoke(
            main,
            ["trellis", "seed-test1", "--to", str(target), "--as", "P", "--no-resolve"],
        )
        assert result.exit_code == 0
        assert target.exists()
        assert _store().get("seed-test1").status == SeedStatus.CAPTURED

    def _question_with_child(self, cli_runner) -> str:
        asked = cli_runner.invoke(main, ["ask", "Which one?", "--seed", "seed-test2"])
        assert asked.exit_code == 0
        q_id = asked.output.split(":")[0].split()[-1]
        _store().create(_record(f"{q_id}.1", "Sub-question"))
        return q_id

    def test_answer_refuses_a_question_seed_with_an_open_child(
        self, cli_runner, env_with_seeds
    ):
        q_id = self._question_with_child(cli_runner)
        result = cli_runner.invoke(main, ["answer", q_id, "42"])
        assert result.exit_code == 1
        assert f"{q_id} cannot be answered" in result.output
        assert f"{q_id}.1 (child, captured): Sub-question" in result.output
        question = _store().get(q_id)
        assert question.status == SeedStatus.CAPTURED
        assert question.body.strip() == ""

    def test_answer_allow_open_overrides(self, cli_runner, env_with_seeds):
        q_id = self._question_with_child(cli_runner)
        result = cli_runner.invoke(main, ["answer", q_id, "42", "--allow-open"])
        assert result.exit_code == 0
        assert _store().get(q_id).status == SeedStatus.RESOLVED

    def test_answer_checks_the_body_it_will_write(self, cli_runner, env_with_seeds):
        """--append keeps the body's open list, so only a ruling after it passes."""
        store = _store()
        store.create(
            _record(
                "seed-q",
                "Which one?",
                content="## Open questions\n\n- Which flag?\n",
                seed_type=SeedType.QUESTION.value,
            )
        )
        store.link("seed-q", "seed-test2", RelationType.QUESTIONS)

        refused = cli_runner.invoke(main, ["answer", "seed-q", "Maybe.", "--append"])
        assert refused.exit_code == 1
        assert "body line 1: ## Open questions" in refused.output
        assert _store().get("seed-q").status == SeedStatus.CAPTURED

        ruled = cli_runner.invoke(
            main, ["answer", "seed-q", "RULED 2026-12-02: --allow-open.", "--append"]
        )
        assert ruled.exit_code == 0
        assert _store().get("seed-q").status == SeedStatus.RESOLVED

    def test_blocked_lists_the_same_blockers_the_gate_refuses(
        self, cli_runner, env_with_seeds
    ):
        _store().create(
            _record("seed-body", "Body", content="## Open questions\n\n- Which?\n")
        )
        result = cli_runner.invoke(main, ["blocked"])
        assert result.exit_code == 0
        assert "seed-test1.1 (child, captured): Child Seed" in result.output
        assert "seed-body: Body" in result.output
        assert "body line 1: ## Open questions" in result.output

    def test_blocked_omits_a_parent_whose_only_child_is_deferred(
        self, cli_runner, env_with_seeds
    ):
        assert (
            cli_runner.invoke(
                main, ["defer", "seed-test1.1", "-r", "revisit when it matters"]
            ).exit_code
            == 0
        )
        result = cli_runner.invoke(main, ["blocked"])
        assert "seed-test1" not in result.output


class TestRetypeCommand:
    """Tests for 'seeds retype' (bulk type remap, bead seeds-scq)."""

    def _seed(self, store, seed_id, seed_type):
        store.create(_record(id=seed_id, title=f"Seed {seed_id}", seed_type=seed_type))

    def test_retype_changes_every_matching_seed(self, cli_runner, env_with_seeds):
        store = _store()
        self._seed(store, "seed-a", "ideea")
        self._seed(store, "seed-b", "ideea")
        self._seed(store, "seed-c", "idea")

        result = cli_runner.invoke(main, ["retype", "--from", "ideea", "--to", "idea"])
        assert result.exit_code == 0
        assert "seed-a" in result.output and "seed-b" in result.output

        store = _store()
        assert store.get("seed-a").seed_type == "idea"
        assert store.get("seed-b").seed_type == "idea"

    def test_dry_run_writes_nothing(self, cli_runner, env_with_seeds):
        store = _store()
        self._seed(store, "seed-a", "ideea")

        result = cli_runner.invoke(
            main, ["retype", "--from", "ideea", "--to", "idea", "--dry-run"]
        )
        assert result.exit_code == 0
        assert "DRY RUN" in result.output

        store = _store()
        assert store.get("seed-a").seed_type == "ideea"

    def test_no_sidecar_backup_is_written(self, cli_runner, env_with_seeds):
        """The backup step went with the database it copied.

        `retype` used to `cp` the gitignored .db beside itself before a bulk
        edit. The seed files are tracked, so `git diff` shows what changed and
        `git checkout` undoes it -- a strictly better backup than a sidecar
        nobody would have found. Nothing untracked is left behind.
        """
        store = _store()
        self._seed(store, "seed-a", "ideea")

        result = cli_runner.invoke(main, ["retype", "--from", "ideea", "--to", "idea"])

        assert result.exit_code == 0
        assert "Backed up" not in result.output
        assert list((env_with_seeds / SEEDS_DIR).glob("*.bak")) == []

    def test_no_match_touches_nothing(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(
            main, ["retype", "--from", "nonexistent", "--to", "idea"]
        )
        assert result.exit_code == 0
        assert "nothing to do" in result.output

    def test_same_from_and_to_is_refused_as_a_noop(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(main, ["retype", "--from", "idea", "--to", "idea"])
        assert result.exit_code == 0
        assert "nothing to do" in result.output

    def test_arbitrary_types_accepted_both_sides(self, cli_runner, env_with_seeds):
        """The vocabulary is open, so neither --from nor --to is constrained."""
        store = _store()
        self._seed(store, "seed-a", "context")

        result = cli_runner.invoke(
            main, ["retype", "--from", "context", "--to", "background"]
        )
        assert result.exit_code == 0

        store = _store()
        assert store.get("seed-a").seed_type == "background"


class TestUpdateCommand:
    """Tests for 'seeds update' command."""

    def test_update_title(self, cli_runner, env_with_seeds):
        """Verify update can change title."""
        result = cli_runner.invoke(
            main,
            ["update", "seed-test1", "--title", "New Title"],
        )
        assert result.exit_code == 0
        assert "Updated" in result.output

        store = _store()
        seed = store.get("seed-test1")
        assert seed.title == "New Title"

    def test_update_type(self, cli_runner, env_with_seeds):
        """Verify update can change a seed's type.

        Regression: type was write-once. `seeds update` had no --type at all,
        so the only way to fix a wrong one was hand-editing the JSONL -- the
        same door the malformed records in seed seeds-1x6b came through.
        """
        result = cli_runner.invoke(
            main,
            ["update", "seed-test1", "--type", "decision"],
        )
        assert result.exit_code == 0

        store = _store()
        assert store.get("seed-test1").seed_type == "decision"

    def test_update_type_accepts_arbitrary_value(self, cli_runner, env_with_seeds):
        """The vocabulary is open here too, matching `seeds create`."""
        result = cli_runner.invoke(
            main,
            ["update", "seed-test1", "--type", "context"],
        )
        assert result.exit_code == 0

        store = _store()
        assert store.get("seed-test1").seed_type == "context"

    def test_update_type_composes_with_other_fields(self, cli_runner, env_with_seeds):
        """--type is an ordinary field edit, usable alongside the rest."""
        result = cli_runner.invoke(
            main,
            ["update", "seed-test1", "--type", "concern", "--title", "Renamed"],
        )
        assert result.exit_code == 0

        store = _store()
        seed = store.get("seed-test1")
        assert seed.seed_type == "concern"
        assert seed.title == "Renamed"

    def test_update_append_content(self, cli_runner, env_with_seeds):
        """Verify update --append adds to content."""
        result = cli_runner.invoke(
            main,
            ["update", "seed-test1", "--append", "Additional thoughts"],
        )
        assert result.exit_code == 0

        store = _store()
        seed = store.get("seed-test1")
        assert "Additional thoughts" in seed.body

    def test_update_no_changes(self, cli_runner, env_with_seeds):
        """Verify update without changes shows message."""
        result = cli_runner.invoke(main, ["update", "seed-test1"])
        assert result.exit_code == 0
        assert "No changes specified" in result.output


class TestUpdateContentGuard:
    """Tests for the --content guard against discarding deliberation.

    The gate is whether a non-empty body exists -- never how much content it
    holds, and never whether it was edited after `create` (seeds-atw, ruled in
    seeds-3iqb). See the docstring on ``_guard_content_replacement``.
    """

    def _create(self, cli_runner, content="Original capture"):
        """Create a seed via the CLI and return its minted ID.

        Through stdin rather than argv: a body that spans lines is refused on
        `--content`, because a shell eats backticks in a shell word before
        seeds sees them. This helper predates that guard and one of its
        fixtures is multi-line.
        """
        result = cli_runner.invoke(
            main,
            ["create", "--title", "Guarded seed", "--content", "-"],
            input=content,
        )
        assert result.exit_code == 0, result.output
        return _extract_created_id(result.output)

    def _content_of(self, seed_id):
        """The seed's body, minus the file's own terminating newline.

        A seed file ends with exactly one newline and the reader hands the body
        back verbatim, so ``body`` always carries it. That newline is the
        file's, not the deliberation's, and no assertion below is about it.
        """
        return _store().get(seed_id).body.rstrip("\n")

    def _bytes_of(self, seed_id):
        return _store().path_for(seed_id).read_bytes()

    @pytest.mark.parametrize("route", ["argv", "content-file", "stdin"])
    def test_never_edited_body_is_refused_byte_identical(
        self, cli_runner, initialized_env, route
    ):
        """A body written at `create` is deliberation too (seeds-atw).

        This case replaces the old "virgin seed is replaced silently" test: the
        never-edited carve-out is exactly how the conceptql-a5f body was lost.
        """
        seed_id = self._create(cli_runner)
        assert not has_been_edited(_store().get(seed_id))
        before = self._bytes_of(seed_id)

        if route == "argv":
            args, stdin = ["-c", "wiped"], None
        elif route == "content-file":
            body = initialized_env / "body.md"
            body.write_text("wiped\n")
            args, stdin = ["--content-file", str(body)], None
        else:
            args, stdin = ["-c", "-"], "wiped\n"

        result = cli_runner.invoke(main, ["update", seed_id, *args], input=stdin)
        assert result.exit_code != 0
        assert self._bytes_of(seed_id) == before
        assert "already has a body" in result.stderr
        assert f'seeds update {seed_id} --append "..."' in result.stderr
        assert f'seeds update {seed_id} --content "..." --replace' in result.stderr

    def test_never_edited_body_yields_to_replace(self, cli_runner, initialized_env):
        """--replace is the one way to discard a create-time body."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(
            main, ["update", seed_id, "-c", "replaced", "--replace"]
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == "replaced"

    def test_swallowed_replace_flag_is_no_longer_written_as_the_body(
        self, cli_runner, initialized_env
    ):
        """`-c --replace` takes "--replace" as the TEXT, so no override is set.

        Before seeds-atw a never-edited body was silently set to the literal
        "--replace". The guard now refuses it like any other replacement.
        """
        seed_id = self._create(cli_runner)
        before = self._bytes_of(seed_id)

        result = cli_runner.invoke(main, ["update", seed_id, "-c", "--replace"])
        assert result.exit_code != 0
        assert self._bytes_of(seed_id) == before

    def test_edited_seed_content_refused(self, cli_runner, initialized_env):
        """Once appended to, -c exits non-zero and changes nothing."""
        seed_id = self._create(cli_runner)
        assert cli_runner.invoke(main, ["update", seed_id, "-a", "more"]).exit_code == 0
        before = self._content_of(seed_id)

        result = cli_runner.invoke(main, ["update", seed_id, "-c", "wiped"])
        assert result.exit_code != 0
        assert self._content_of(seed_id) == before

        shown = cli_runner.invoke(main, ["show", seed_id])
        assert "wiped" not in shown.output
        assert "Original capture" in shown.output

    def test_refusal_names_append_and_replace(self, cli_runner, initialized_env):
        """The refusal points at both the safe verb and the override."""
        seed_id = self._create(cli_runner)
        cli_runner.invoke(main, ["update", seed_id, "-a", "more"])

        result = cli_runner.invoke(main, ["update", seed_id, "-c", "wiped"])
        assert "--append" in result.stderr
        assert "--replace" in result.stderr

    def test_refusal_reports_character_count_and_first_line(
        self, cli_runner, initialized_env
    ):
        """The refusal quantifies the loss and shows what it would discard."""
        seed_id = self._create(cli_runner, content="First line here\nSecond line")
        cli_runner.invoke(main, ["update", seed_id, "-a", "more"])

        result = cli_runner.invoke(main, ["update", seed_id, "-c", "x"])
        assert re.search(r"[0-9]+ char", result.stderr), result.stderr
        assert "First line here" in result.stderr
        assert "Second line" not in result.stderr

    def test_refusal_warns_that_replace_leaves_git_history(
        self, cli_runner, initialized_env
    ):
        """--replace stops the bleeding; it does not scrub git history."""
        seed_id = self._create(cli_runner)
        cli_runner.invoke(main, ["update", seed_id, "-a", "more"])

        result = cli_runner.invoke(main, ["update", seed_id, "-c", "wiped"])
        assert "git history" in result.stderr

    def test_replace_flag_overrides_the_guard(self, cli_runner, initialized_env):
        """--replace performs the discard the bare -c refused."""
        seed_id = self._create(cli_runner)
        cli_runner.invoke(main, ["update", seed_id, "-a", "more"])

        result = cli_runner.invoke(
            main, ["update", seed_id, "-c", "wiped", "--replace"]
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == "wiped"

    def test_guard_still_fires_after_a_status_change(self, cli_runner, initialized_env):
        """A status change leaves the body exactly as protected as before."""
        seed_id = self._create(cli_runner)
        deferred = cli_runner.invoke(main, ["defer", seed_id, "-r", "revisit later"])
        assert deferred.exit_code == 0
        before = self._content_of(seed_id)
        assert before.startswith("Original capture")

        result = cli_runner.invoke(main, ["update", seed_id, "-c", "wiped"])
        assert result.exit_code != 0
        assert self._content_of(seed_id) == before

    def test_empty_content_seed_can_be_filled_without_replace(
        self, cli_runner, initialized_env
    ):
        """Nothing accumulated means nothing to protect: -c just works."""
        result = cli_runner.invoke(main, ["create", "--title", "Bodyless seed"])
        assert result.exit_code == 0, result.output
        seed_id = _extract_created_id(result.output)

        result = cli_runner.invoke(main, ["update", seed_id, "-c", "the body"])
        assert result.exit_code == 0, result.output
        assert result.stderr == ""
        assert self._content_of(seed_id) == "the body"

    def test_empty_content_seed_can_be_filled_after_an_edit(
        self, cli_runner, initialized_env
    ):
        """An edit to an empty seed does not arm the guard either.

        resolve, not defer: defer appends its reason to the body.
        """
        jotted = cli_runner.invoke(main, ["jot", "A bodyless thought"])
        seed_id = _extract_jot_id(jotted.output)
        assert cli_runner.invoke(main, ["resolve", seed_id]).exit_code == 0

        result = cli_runner.invoke(main, ["update", seed_id, "-c", "the body"])
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == "the body"

    def test_append_unaffected_on_edited_seed(self, cli_runner, initialized_env):
        """--append keeps working after the seed has deliberation in it."""
        seed_id = self._create(cli_runner)
        first = cli_runner.invoke(main, ["update", seed_id, "-a", "first"])
        assert first.exit_code == 0, first.output

        result = cli_runner.invoke(main, ["update", seed_id, "-a", "second"])
        assert result.exit_code == 0, result.output
        content = self._content_of(seed_id)
        assert content == "Original capture\n\nfirst\n\nsecond"

    def test_title_has_no_guard(self, cli_runner, initialized_env):
        """--title stays freely replaceable on an edited seed."""
        seed_id = self._create(cli_runner)
        cli_runner.invoke(main, ["update", seed_id, "-a", "more"])

        result = cli_runner.invoke(main, ["update", seed_id, "--title", "Renamed"])
        assert result.exit_code == 0, result.output

        store = _store()
        assert store.get(seed_id).title == "Renamed"

    def test_tags_have_no_guard(self, cli_runner, initialized_env):
        """--tags replacement stays unguarded: tags are working state."""
        seed_id = self._create(cli_runner)
        cli_runner.invoke(main, ["update", seed_id, "-a", "more"])

        result = cli_runner.invoke(main, ["update", seed_id, "--tags", "a,b"])
        assert result.exit_code == 0, result.output

        store = _store()
        assert store.get(seed_id).tags == ["a", "b"]


class TestUpdateContentInput:
    """Tests for 'update --content-file' / '--content -' (see bead seeds-lf5).

    These are three spellings of one replacement, so what is asserted is that
    they land the same body, clear the same guard the same way, and refuse to
    be combined instead of picking a winner.
    """

    def _create(self, cli_runner, content="Original capture"):
        result = cli_runner.invoke(
            main, ["create", "--title", "Filed seed", "--content", content]
        )
        assert result.exit_code == 0, result.output
        return _extract_created_id(result.output)

    def _create_bodyless(self, cli_runner):
        """A seed with no body, so a replacement needs no --replace (seeds-atw).

        The route tests below are about how the body arrives, not about the
        guard; a create-time body would now be refused without --replace.
        """
        result = cli_runner.invoke(main, ["create", "--title", "Empty seed"])
        assert result.exit_code == 0, result.output
        return _extract_created_id(result.output)

    def _content_of(self, seed_id):
        """The seed's body, minus the file's own terminating newline.

        A seed file ends with exactly one newline and the reader hands the body
        back verbatim, so ``body`` always carries it. That newline is the
        file's, not the deliberation's, and no assertion below is about it.
        """
        return _store().get(seed_id).body.rstrip("\n")

    def test_content_file_replaces_the_body(self, cli_runner, initialized_env):
        seed_id = self._create_bodyless(cli_runner)
        body = initialized_env / "body.md"
        body.write_text("line one\n\nline two\n")

        result = cli_runner.invoke(
            main, ["update", seed_id, "--content-file", str(body)]
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == "line one\n\nline two"

    def test_content_file_keeps_quotes_and_newlines_intact(
        self, cli_runner, initialized_env
    ):
        """The whole point: text argv would mangle survives the file route."""
        seed_id = self._create_bodyless(cli_runner)
        awkward = 'it\'s "quoted" $HOME `backticks`\nand a second line'
        body = initialized_env / "body.md"
        body.write_text(awkward)

        result = cli_runner.invoke(
            main, ["update", seed_id, "--content-file", str(body)]
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == awkward

    def test_content_dash_reads_stdin(self, cli_runner, initialized_env):
        seed_id = self._create_bodyless(cli_runner)

        result = cli_runner.invoke(
            main, ["update", seed_id, "-c", "-"], input="piped body\n"
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == "piped body"

    def test_missing_content_file_is_refused(self, cli_runner, initialized_env):
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(
            main, ["update", seed_id, "--content-file", "no-such-file.md"]
        )
        assert result.exit_code != 0
        assert "--content-file" in result.stderr
        assert self._content_of(seed_id) == "Original capture"

    def test_content_file_dash_points_at_the_one_stdin_spelling(
        self, cli_runner, initialized_env
    ):
        """Stdin has exactly one spelling; the other is redirected, not aliased."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(
            main, ["update", seed_id, "--content-file", "-"], input="piped body\n"
        )
        assert result.exit_code != 0
        assert "--content -" in result.stderr
        assert self._content_of(seed_id) == "Original capture"

    def test_content_and_content_file_together_are_refused(
        self, cli_runner, initialized_env
    ):
        """Refused, not resolved by precedence -- a silent winner is the bug."""
        seed_id = self._create(cli_runner)
        body = initialized_env / "body.md"
        body.write_text("from the file")

        result = cli_runner.invoke(
            main,
            ["update", seed_id, "-c", "from argv", "--content-file", str(body)],
        )
        assert result.exit_code != 0
        assert "ambiguous" in result.stderr
        assert self._content_of(seed_id) == "Original capture"

    def test_content_file_respects_the_body_guard(self, cli_runner, initialized_env):
        seed_id = self._create(cli_runner)
        assert cli_runner.invoke(main, ["update", seed_id, "-a", "more"]).exit_code == 0
        body = initialized_env / "body.md"
        body.write_text("wiped")

        result = cli_runner.invoke(
            main, ["update", seed_id, "--content-file", str(body)]
        )
        assert result.exit_code != 0
        assert "--replace" in result.stderr
        assert "wiped" not in self._content_of(seed_id)

    def test_stdin_respects_the_body_guard(self, cli_runner, initialized_env):
        seed_id = self._create(cli_runner)
        assert cli_runner.invoke(main, ["update", seed_id, "-a", "more"]).exit_code == 0

        result = cli_runner.invoke(
            main, ["update", seed_id, "-c", "-"], input="wiped\n"
        )
        assert result.exit_code != 0
        assert "--replace" in result.stderr
        assert "wiped" not in self._content_of(seed_id)

    def test_replace_overrides_the_guard_for_the_file_route(
        self, cli_runner, initialized_env
    ):
        seed_id = self._create(cli_runner)
        cli_runner.invoke(main, ["update", seed_id, "-a", "more"])
        body = initialized_env / "body.md"
        body.write_text("deliberately rebuilt")

        result = cli_runner.invoke(
            main, ["update", seed_id, "--content-file", str(body), "--replace"]
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == "deliberately rebuilt"

    def test_replace_overrides_the_guard_for_the_stdin_route(
        self, cli_runner, initialized_env
    ):
        seed_id = self._create(cli_runner)
        cli_runner.invoke(main, ["update", seed_id, "-a", "more"])

        result = cli_runner.invoke(
            main,
            ["update", seed_id, "-c", "-", "--replace"],
            input="deliberately rebuilt\n",
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == "deliberately rebuilt"

    def test_both_routes_are_documented_in_help(self, cli_runner):
        result = cli_runner.invoke(main, ["update", "--help"])
        assert result.exit_code == 0
        assert "--content-file" in result.output


class TestUpdateAppendRefusals:
    """``--append`` next to a replacement, and ``--append`` eating a flag (seeds-4s8).

    ``seeds update <id> --append --allow-unknown-refs --content-file F`` exited
    0 and replaced a real seed's deliberation: Click handed the flag to
    ``--append`` as its text, nothing refused append-plus-replace, and the two
    were applied in sequence. Every refusal here is asserted against the seed
    FILE's bytes, because "nothing was changed" is the whole claim.
    """

    def _create(self, cli_runner, content="ORIGINAL BODY line"):
        result = cli_runner.invoke(
            main, ["create", "--title", "Append target", "--content", content]
        )
        assert result.exit_code == 0, result.output
        return _extract_created_id(result.output)

    def _bytes_of(self, seed_id):
        return _store().path_for(seed_id).read_bytes()

    def _content_of(self, seed_id):
        return _store().get(seed_id).body.rstrip("\n")

    def _file(self, initialized_env, text="new line one\nnew line two\n"):
        path = initialized_env / "F.md"
        path.write_text(text)
        return path

    def test_the_reported_command_is_refused_and_changes_nothing(
        self, cli_runner, initialized_env
    ):
        seed_id = self._create(cli_runner)
        path = self._file(initialized_env)
        before = self._bytes_of(seed_id)

        result = cli_runner.invoke(
            main,
            [
                "update",
                seed_id,
                "--append",
                "--allow-unknown-refs",
                "--content-file",
                str(path),
            ],
        )
        assert result.exit_code != 0
        assert self._bytes_of(seed_id) == before
        # The corrected command keeps the flag that was swallowed.
        assert f"--append - --allow-unknown-refs < {path}" in result.stderr

    def test_the_suggested_append_command_works(self, cli_runner, initialized_env):
        """The refusal's own 'add to the body' line, run as printed."""
        seed_id = self._create(cli_runner)
        path = self._file(initialized_env)

        result = cli_runner.invoke(
            main,
            ["update", seed_id, "--append", "-", "--allow-unknown-refs"],
            input=path.read_text(),
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == (
            "ORIGINAL BODY line\n\nnew line one\nnew line two"
        )

    @pytest.mark.parametrize(
        ("replacement", "named"),
        [
            (["-c", "replaced"], "--content"),
            (["--content-file", "FILE"], "--content-file"),
            (["--content", "-"], "--content -"),
        ],
    )
    def test_append_with_any_replacement_is_refused(
        self, cli_runner, initialized_env, replacement, named
    ):
        """Refused, not applied in sequence -- the sequence is what lost the body."""
        seed_id = self._create(cli_runner)
        path = self._file(initialized_env)
        argv = [str(path) if arg == "FILE" else arg for arg in replacement]
        before = self._bytes_of(seed_id)

        result = cli_runner.invoke(
            main,
            ["update", seed_id, "--append", "more", *argv],
            input="from stdin\n",
        )
        assert result.exit_code != 0
        assert "--append" in result.stderr
        assert named in result.stderr
        assert "contradictory" in result.stderr
        assert self._bytes_of(seed_id) == before

    def test_append_with_replacement_is_refused_even_with_replace(
        self, cli_runner, initialized_env
    ):
        """--replace licenses discarding the body, not appending to its replacement."""
        seed_id = self._create(cli_runner)
        before = self._bytes_of(seed_id)

        result = cli_runner.invoke(
            main, ["update", seed_id, "-a", "more", "-c", "new", "--replace"]
        )
        assert result.exit_code != 0
        assert self._bytes_of(seed_id) == before

    @pytest.mark.parametrize("value", ["--allow-unknown-refs", "--replace", "--x y"])
    def test_a_flag_shaped_append_value_is_refused(
        self, cli_runner, initialized_env, value
    ):
        seed_id = self._create(cli_runner)
        before = self._bytes_of(seed_id)

        result = cli_runner.invoke(main, ["update", seed_id, "--append", value])
        assert result.exit_code != 0
        assert "swallowed" in result.stderr
        assert "--append -" in result.stderr
        assert self._bytes_of(seed_id) == before

    def test_dash_text_can_still_be_appended_through_stdin(
        self, cli_runner, initialized_env
    ):
        """The way the refusal gives for appending such text on purpose."""
        seed_id = self._create(cli_runner)

        refused = cli_runner.invoke(main, ["update", seed_id, "--append", "--foo bar"])
        assert "| seeds update" in refused.stderr

        result = cli_runner.invoke(
            main, ["update", seed_id, "--append", "-"], input="--foo bar\n"
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == "ORIGINAL BODY line\n\n--foo bar"

    def test_a_single_dash_value_is_still_text(self, cli_runner, initialized_env):
        """Only '--' is refused; '- item' and '-1' are ordinary appendices."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(main, ["update", seed_id, "--append", "-1 vote"])
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id).endswith("-1 vote")

    def test_append_text_still_works(self, cli_runner, initialized_env):
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(main, ["update", seed_id, "--append", "more"])
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == "ORIGINAL BODY line\n\nmore"

    def test_append_from_a_file_on_stdin_still_works(self, cli_runner, initialized_env):
        seed_id = self._create(cli_runner)
        path = self._file(initialized_env)

        result = cli_runner.invoke(
            main, ["update", seed_id, "--append", "-"], input=path.read_text()
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == (
            "ORIGINAL BODY line\n\nnew line one\nnew line two"
        )

    def test_content_file_alone_still_replaces(self, cli_runner, initialized_env):
        """Without --append, --content-file still replaces an empty body.

        Bodyless since seeds-atw: a create-time body is now guarded, and this
        test is about the append refusal staying out of the way.
        """
        result = cli_runner.invoke(main, ["create", "--title", "Append target"])
        assert result.exit_code == 0, result.output
        seed_id = _extract_created_id(result.output)
        path = self._file(initialized_env)

        result = cli_runner.invoke(
            main, ["update", seed_id, "--content-file", str(path)]
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == "new line one\nnew line two"

    def test_content_file_with_replace_still_works_on_an_edited_seed(
        self, cli_runner, initialized_env
    ):
        seed_id = self._create(cli_runner)
        assert cli_runner.invoke(main, ["update", seed_id, "-a", "more"]).exit_code == 0
        path = self._file(initialized_env)

        result = cli_runner.invoke(
            main, ["update", seed_id, "--content-file", str(path), "--replace"]
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(seed_id) == "new line one\nnew line two"

    def test_the_refusals_are_documented_in_help(self, cli_runner):
        result = cli_runner.invoke(main, ["update", "--help"])
        assert result.exit_code == 0
        assert "contradict" in result.output
        assert "swallowed" in result.output


class TestUpdateEdit:
    """``update --edit OLD NEW``: correct one exact span in place (seeds-5i1).

    The sanctioned route for a fact that turned out false (seeds-zxq8, option
    C): without it the only way to fix one sentence was a whole-body rewrite
    plus ``--replace``, so corrections got appended below the false text
    instead. Every refusal is asserted against the seed FILE's bytes.
    """

    BODY = (
        "## Findings\n\n"
        "The cache holds 4 GB. It is rebuilt nightly.\n\n"
        "The cache holds 4 GB according to the dashboard."
    )

    def _create(self, cli_runner, content=BODY):
        result = cli_runner.invoke(
            main, ["create", "--title", "Edit target", "--content", "-"], input=content
        )
        assert result.exit_code == 0, result.output
        return _extract_created_id(result.output)

    def _bytes_of(self, seed_id):
        return _store().path_for(seed_id).read_bytes()

    def test_one_occurrence_is_replaced_at_exactly_that_span(
        self, cli_runner, initialized_env
    ):
        seed_id = self._create(cli_runner)
        before = _store().get(seed_id)

        result = cli_runner.invoke(
            main,
            ["update", seed_id, "--edit", "rebuilt nightly", "rebuilt hourly"],
        )
        assert result.exit_code == 0, result.output

        after = _store().get(seed_id)
        assert after.body == before.body.replace("rebuilt nightly", "rebuilt hourly")
        assert after.updated_at > before.updated_at
        assert after.title == before.title
        assert after.tags == before.tags
        assert after.created_at == before.created_at

    def test_needs_no_replace_on_a_body_the_guard_protects(
        self, cli_runner, initialized_env
    ):
        """An edit, not a discard: the seeds-atw guard does not apply."""
        seed_id = self._create(cli_runner)
        result = cli_runner.invoke(
            main, ["update", seed_id, "--edit", "It is rebuilt nightly.", ""]
        )
        assert result.exit_code == 0, result.output
        assert "nightly" not in _store().get(seed_id).body

    @pytest.mark.parametrize(
        ("old", "count"),
        [("not in the body", 0), ("The cache holds 4 GB", 2)],
    )
    def test_zero_or_several_matches_are_refused_and_name_the_count(
        self, cli_runner, initialized_env, old, count
    ):
        seed_id = self._create(cli_runner)
        before = self._bytes_of(seed_id)

        result = cli_runner.invoke(main, ["update", seed_id, "--edit", old, "X"])
        assert result.exit_code != 0
        assert f"occurs {count} times" in result.stderr
        assert "Nothing was changed" in result.stderr
        assert self._bytes_of(seed_id) == before

    def test_an_empty_old_is_refused(self, cli_runner, initialized_env):
        seed_id = self._create(cli_runner)
        before = self._bytes_of(seed_id)

        result = cli_runner.invoke(main, ["update", seed_id, "--edit", "", "X"])
        assert result.exit_code != 0
        assert "empty" in result.stderr
        assert self._bytes_of(seed_id) == before

    def test_old_copied_from_show_matches_the_stored_body(
        self, cli_runner, initialized_env
    ):
        """OLD is matched against the stored body, which is what show prints.

        The formatter escapes a stray asterisk on write, so the text an agent
        typed and the text it reads back differ; the read-back one is the one
        that matches.
        """
        seed_id = self._create(cli_runner, content="Use *foo for the count.")
        shown = cli_runner.invoke(main, ["show", seed_id]).output
        assert "Use \\*foo for the count." in shown

        result = cli_runner.invoke(
            main, ["update", seed_id, "--edit", "Use \\*foo", "Use bar"]
        )
        assert result.exit_code == 0, result.output
        assert _store().get(seed_id).body.strip() == "Use bar for the count."

    def test_the_result_goes_through_the_formatter(self, cli_runner, initialized_env):
        seed_id = self._create(cli_runner, content="Use bar for the count.")
        result = cli_runner.invoke(
            main, ["update", seed_id, "--edit", "Use bar", "Use *foo"]
        )
        assert result.exit_code == 0, result.output
        assert _store().get(seed_id).body.strip() == "Use \\*foo for the count."

    @pytest.mark.parametrize(
        "extra",
        [
            ["--content", "new body"],
            ["--content", "-"],
            ["--content-file", "F.md"],
            ["--append", "more"],
            ["--append", "-"],
        ],
    )
    def test_combined_with_another_body_route_is_refused(
        self, cli_runner, initialized_env, extra
    ):
        seed_id = self._create(cli_runner)
        (initialized_env / "F.md").write_text("file body\n")
        before = self._bytes_of(seed_id)

        result = cli_runner.invoke(
            main,
            ["update", seed_id, "--edit", "nightly", "hourly", *extra],
            input="stdin body\n",
        )
        assert result.exit_code != 0
        assert "contradictory" in result.stderr
        assert self._bytes_of(seed_id) == before

    @pytest.mark.parametrize("position", [0, 1])
    def test_a_value_that_is_exactly_a_flag_name_is_refused_as_swallowed(
        self, cli_runner, initialized_env, position
    ):
        seed_id = self._create(cli_runner)
        before = self._bytes_of(seed_id)
        values = ["nightly", "hourly"]
        values[position] = "--allow-unknown-refs"

        result = cli_runner.invoke(main, ["update", seed_id, "--edit", *values])
        assert result.exit_code != 0
        assert "--edit took --allow-unknown-refs" in result.stderr
        assert '--edit "..." "..." --allow-unknown-refs' in result.stderr
        assert self._bytes_of(seed_id) == before

    def test_other_text_starting_with_dashes_is_taken_as_written(
        self, cli_runner, initialized_env
    ):
        seed_id = self._create(cli_runner, content="The flag is --verbose here.")
        result = cli_runner.invoke(
            main, ["update", seed_id, "--edit", "--verbose here", "--quiet here"]
        )
        assert result.exit_code == 0, result.output
        assert "--quiet here" in _store().get(seed_id).body

    def test_new_is_checked_for_unknown_seed_refs(self, cli_runner, initialized_env):
        seed_id = self._create(cli_runner)
        before = self._bytes_of(seed_id)

        result = cli_runner.invoke(
            main, ["update", seed_id, "--edit", "nightly", "per seeds-zzzz"]
        )
        assert result.exit_code != 0
        assert self._bytes_of(seed_id) == before

    def test_documented_in_help(self, cli_runner):
        result = cli_runner.invoke(main, ["update", "--help"])
        assert result.exit_code == 0
        assert "--edit OLD NEW" in result.output


class TestSwallowedFlagRefusals:
    """Free-text options eating the next flag as their value (seeds-7ib).

    ``create -t swallow -c --allow-unknown-refs`` wrote the body
    "--allow-unknown-refs" and ``resolve ID --resolution --force`` recorded the
    resolution "--force", both exit 0. Two rules, one helper:

    * ``-c/--content`` has a stdin and a file route, so any argv value starting
      with "--" is refused, as ``--append``'s is (seeds-4s8).
    * ``--title``, ``--resolution``, ``--reason``, ``--as`` and ``--section``
      have no other route, so only a value exactly equal to a seeds flag name
      is refused; other "--" text is taken as written.

    "Nothing was changed" is asserted against every file in the store.
    """

    def _snapshot(self):
        root = Path.cwd() / SEEDS_DIR
        return {
            p.relative_to(root): p.read_bytes()
            for p in sorted(root.rglob("*"))
            if p.is_file()
        }

    def _create(self, cli_runner, *extra):
        result = cli_runner.invoke(main, ["create", "--title", "Target", *extra])
        assert result.exit_code == 0, result.output
        return _extract_created_id(result.output)

    # -- the two demonstrated cases ---------------------------------------

    def test_create_content_swallowing_a_flag_creates_nothing(
        self, cli_runner, initialized_env
    ):
        before = self._snapshot()

        result = cli_runner.invoke(
            main, ["create", "-t", "swallow", "-c", "--allow-unknown-refs"]
        )
        assert result.exit_code != 0
        assert "swallowed" in result.stderr
        assert "Nothing was created." in result.stderr
        assert "--content -" in result.stderr
        assert "--content-file PATH" in result.stderr
        assert self._snapshot() == before

    def test_resolve_resolution_swallowing_a_flag_changes_nothing(
        self, cli_runner, initialized_env
    ):
        seed_id = self._create(cli_runner)
        before = self._snapshot()

        result = cli_runner.invoke(
            main, ["resolve", seed_id, "--resolution", "--force"]
        )
        assert result.exit_code != 0
        assert "--resolution took --force" in result.stderr
        assert "Nothing was changed." in result.stderr
        assert "no way" in result.stderr
        assert self._snapshot() == before

    # -- -c/--content: any "--" value, with the stdin and file routes -----

    @pytest.mark.parametrize("value", ["--replace", "--verbose is broken"])
    def test_update_content_starting_with_dashes_is_refused(
        self, cli_runner, initialized_env, value
    ):
        seed_id = self._create(cli_runner)
        before = self._snapshot()

        result = cli_runner.invoke(main, ["update", seed_id, "-c", value])
        assert result.exit_code != 0
        assert "swallowed" in result.stderr
        assert f"| seeds update {seed_id} --content -" in result.stderr
        assert f"seeds update {seed_id} --content-file PATH" in result.stderr
        assert self._snapshot() == before

    def test_create_content_text_starting_with_dashes_is_refused_too(
        self, cli_runner, initialized_env
    ):
        before = self._snapshot()
        result = cli_runner.invoke(main, ["create", "-t", "t", "-c", "--x y"])
        assert result.exit_code != 0
        assert self._snapshot() == before

    def test_create_body_starting_with_dashes_arrives_on_stdin(
        self, cli_runner, initialized_env
    ):
        # The route the refusal names, run as printed (printf adds the newline).
        result = cli_runner.invoke(
            main,
            ["create", "--title", "swallow", "--content", "-"],
            input="--allow-unknown-refs\n",
        )
        assert result.exit_code == 0, result.output
        seed_id = _extract_created_id(result.output)
        assert _store().get(seed_id).body.rstrip("\n") == "--allow-unknown-refs"

    def test_create_body_starting_with_dashes_arrives_from_a_file(
        self, cli_runner, initialized_env
    ):
        path = initialized_env / "body.md"
        path.write_text("--verbose is broken\n")
        seed_id = self._create(cli_runner, "--content-file", str(path))
        assert _store().get(seed_id).body.rstrip("\n") == "--verbose is broken"

    def test_update_body_starting_with_dashes_arrives_on_stdin(
        self, cli_runner, initialized_env
    ):
        seed_id = self._create(cli_runner)
        result = cli_runner.invoke(
            main, ["update", seed_id, "--content", "-"], input="--replace\n"
        )
        assert result.exit_code == 0, result.output
        assert _store().get(seed_id).body.rstrip("\n") == "--replace"

    def test_update_body_starting_with_dashes_arrives_from_a_file(
        self, cli_runner, initialized_env
    ):
        seed_id = self._create(cli_runner)
        path = initialized_env / "body.md"
        path.write_text("--replace\n")
        result = cli_runner.invoke(
            main, ["update", seed_id, "--content-file", str(path)]
        )
        assert result.exit_code == 0, result.output
        assert _store().get(seed_id).body.rstrip("\n") == "--replace"

    def test_a_single_dash_content_is_still_text(self, cli_runner, initialized_env):
        seed_id = self._create(cli_runner, "-c", "-1 vote")
        assert _store().get(seed_id).body.rstrip("\n") == "-1 vote"

    # -- no-route options: only an exact seeds flag name ------------------

    def _no_route_argv(self, command, seed_id, initialized_env, value):
        target = str(initialized_env / "TARGET.md")
        return {
            "create --title": ["create", "--title", value],
            "update --title": ["update", seed_id, "--title", value],
            "resolve --resolution": ["resolve", seed_id, "--resolution", value],
            "abandon --reason": ["abandon", seed_id, "--reason", value],
            "trellis --as": ["trellis", seed_id, "--to", target, "--as", value],
            "trellis --section": [
                "trellis",
                seed_id,
                "--to",
                target,
                "--as",
                "a principle",
                "--section",
                value,
            ],
        }[command]

    NO_ROUTE = (
        "create --title",
        "update --title",
        "resolve --resolution",
        "abandon --reason",
        "trellis --as",
        "trellis --section",
    )

    @pytest.mark.parametrize("command", NO_ROUTE)
    @pytest.mark.parametrize(
        "flag",
        # The command's own flags, and another command's (--force is glean's,
        # --no-rewrite-bodies a secondary name on rename-prefix).
        ["--allow-unknown-refs", "--no-resolve", "--force", "--no-rewrite-bodies"],
    )
    def test_a_seeds_flag_name_is_refused(
        self, cli_runner, initialized_env, command, flag
    ):
        seed_id = self._create(cli_runner)
        before = self._snapshot()

        result = cli_runner.invoke(
            main, self._no_route_argv(command, seed_id, initialized_env, flag)
        )
        assert result.exit_code != 0
        option = command.split()[1]
        assert f"{option} took {flag}" in result.stderr
        assert "swallowed" in result.stderr
        assert "there is no way" in result.stderr
        assert self._snapshot() == before
        assert not (initialized_env / "TARGET.md").exists()

    @pytest.mark.parametrize("command", NO_ROUTE)
    def test_other_text_starting_with_dashes_is_taken_as_written(
        self, cli_runner, initialized_env, command
    ):
        """The working route the refusal names: anything but a bare flag name."""
        seed_id = self._create(cli_runner)
        value = "--force is broken"

        result = cli_runner.invoke(
            main, self._no_route_argv(command, seed_id, initialized_env, value)
        )
        assert result.exit_code == 0, result.output
        if command == "create --title":
            record = _store().get(_extract_created_id(result.output))
            assert record.title == value
        elif command == "update --title":
            assert _store().get(seed_id).title == value
        elif command in ("resolve --resolution", "abandon --reason"):
            assert _store().get(seed_id).resolution == value
        else:
            assert value in (initialized_env / "TARGET.md").read_text()

    def test_flag_names_are_read_off_every_command(self):
        """Derived from the Click tree, so a new flag is covered when it lands."""
        names = _seeds_flag_names()
        for flag in [
            "--help",
            "--version",
            "--allow-unknown-refs",
            "--force",
            "--no-resolve",
            "--rewrite-bodies",
            "--no-rewrite-bodies",
            "--relates-to",
        ]:
            assert flag in names, flag
        assert all(name.startswith("--") for name in names)
        assert "-c" not in names
        assert "--force is broken" not in names

    def test_the_refusals_are_documented_in_help(self, cli_runner):
        for command in (["create"], ["update"]):
            result = cli_runner.invoke(main, [*command, "--help"])
            assert result.exit_code == 0
            assert "swallowed flag" in result.output


class TestCreateContentInput:
    """Tests for 'create --content-file' / '--content -' (see bead seeds-3mt).

    ``create`` reaches the same ``_resolve_content`` helper as ``update``, so
    these assert the symmetry rather than re-deriving the file/stdin semantics:
    the same three spellings, the same refusal to combine two of them, and the
    same one spelling for stdin. The asymmetry they replace was measurable --
    two sub-agents assumed the flag existed on ``create``, found it did not,
    and each documented a create-then-update workaround.
    """

    def _content_of(self, seed_id):
        """The seed's body, minus the file's own terminating newline."""
        return _store().get(seed_id).body.rstrip("\n")

    def test_content_file_becomes_the_body(self, cli_runner, initialized_env):
        body = initialized_env / "body.md"
        body.write_text("line one\n\nline two\n")

        result = cli_runner.invoke(
            main, ["create", "-t", "Filed seed", "--content-file", str(body)]
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(_extract_created_id(result.output)) == (
            "line one\n\nline two"
        )

    def test_content_file_keeps_quotes_and_newlines_intact(
        self, cli_runner, initialized_env
    ):
        """The whole point: a cutting's body never has to survive argv."""
        awkward = 'it\'s "quoted" $HOME `backticks`\nand a second line'
        body = initialized_env / "body.md"
        body.write_text(awkward)

        result = cli_runner.invoke(
            main, ["create", "-t", "Filed seed", "--content-file", str(body)]
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(_extract_created_id(result.output)) == awkward

    def test_stdin_sentinel_becomes_the_body(self, cli_runner, initialized_env):
        result = cli_runner.invoke(
            main,
            ["create", "-t", "Filed seed", "-c", "-"],
            input="piped body\n\nsecond paragraph\n",
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(_extract_created_id(result.output)) == (
            "piped body\n\nsecond paragraph"
        )

    def test_missing_content_file_is_refused(self, cli_runner, initialized_env):
        result = cli_runner.invoke(
            main, ["create", "-t", "Filed seed", "--content-file", "no-such-file.md"]
        )
        assert result.exit_code == 1
        assert "--content-file" in result.stderr
        assert _store().list_seeds() == []

    def test_content_file_dash_points_at_the_one_stdin_spelling(
        self, cli_runner, initialized_env
    ):
        result = cli_runner.invoke(
            main,
            ["create", "-t", "Filed seed", "--content-file", "-"],
            input="piped body\n",
        )
        assert result.exit_code == 1
        assert "--content -" in result.stderr

    def test_content_and_content_file_together_are_refused(
        self, cli_runner, initialized_env
    ):
        body = initialized_env / "body.md"
        body.write_text("from the file\n")

        result = cli_runner.invoke(
            main,
            [
                "create",
                "-t",
                "Filed seed",
                "-c",
                "from argv",
                "--content-file",
                str(body),
            ],
        )
        assert result.exit_code == 1
        assert "ambiguous" in result.stderr
        assert _store().list_seeds() == []

    def test_neither_option_still_creates_an_empty_body(
        self, cli_runner, initialized_env
    ):
        """Existing behaviour: no --content at all is an empty body, not None."""
        result = cli_runner.invoke(main, ["create", "-t", "Filed seed"])
        assert result.exit_code == 0, result.output
        assert _store().get(_extract_created_id(result.output)).body.strip() == ""

    def test_both_routes_are_documented_in_help(self, cli_runner):
        result = cli_runner.invoke(main, ["create", "--help"])
        assert result.exit_code == 0
        assert "--content-file" in result.output


class TestUpdateTagEdits:
    """Tests for 'update --add-tag/--remove-tag' (see bead seeds-3ps).

    The point of these flags is that changing one tag stops being a
    read-modify-write whose write nobody checks -- so most of what is asserted
    here is that the tags nobody named came through untouched and in order.
    """

    def _create(self, cli_runner, tags="alpha,beta,gamma"):
        """Create a tagged seed via the CLI and return its minted ID."""
        result = cli_runner.invoke(
            main, ["create", "--title", "Tagged seed", "--tags", tags]
        )
        assert result.exit_code == 0, result.output
        return _extract_created_id(result.output)

    def _tags_of(self, seed_id):
        store = _store()
        return store.get(seed_id).tags

    def test_add_tag_keeps_every_existing_tag(self, cli_runner, initialized_env):
        """--add-tag appends without disturbing what was already there."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(main, ["update", seed_id, "--add-tag", "delta"])
        assert result.exit_code == 0, result.output
        assert self._tags_of(seed_id) == ["alpha", "beta", "gamma", "delta"]

        shown = cli_runner.invoke(main, ["show", seed_id])
        assert "Tags: alpha, beta, gamma, delta" in shown.output

    def test_add_tag_is_repeatable(self, cli_runner, initialized_env):
        """Two --add-tag flags in one call add both, in the order given."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(
            main, ["update", seed_id, "--add-tag", "delta", "--add-tag", "epsilon"]
        )
        assert result.exit_code == 0, result.output
        assert self._tags_of(seed_id) == [
            "alpha",
            "beta",
            "gamma",
            "delta",
            "epsilon",
        ]

    def test_add_tag_already_present_does_not_duplicate(
        self, cli_runner, initialized_env
    ):
        """Adding a tag the seed carries is a no-op, not a second copy."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(main, ["update", seed_id, "--add-tag", "beta"])
        assert result.exit_code == 0, result.output
        assert self._tags_of(seed_id) == ["alpha", "beta", "gamma"]
        assert "0 added" in result.output

    def test_remove_tag_removes_only_that_tag(self, cli_runner, initialized_env):
        """--remove-tag takes out one tag and leaves the others in place."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(main, ["update", seed_id, "--remove-tag", "beta"])
        assert result.exit_code == 0, result.output
        assert self._tags_of(seed_id) == ["alpha", "gamma"]

    def test_remove_tag_is_repeatable(self, cli_runner, initialized_env):
        """Two --remove-tag flags in one call remove both."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(
            main, ["update", seed_id, "--remove-tag", "alpha", "--remove-tag", "gamma"]
        )
        assert result.exit_code == 0, result.output
        assert self._tags_of(seed_id) == ["beta"]

    def test_remove_absent_tag_is_a_silent_no_op(self, cli_runner, initialized_env):
        """A typo'd tag exits 0, changes nothing, and reports 0 removed.

        Locked decision: erroring would abort an agent's batch mid-loop, so the
        count is the signal instead.
        """
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(main, ["update", seed_id, "--remove-tag", "nope"])
        assert result.exit_code == 0, result.output
        assert result.stderr == ""
        assert "0 removed" in result.output
        assert self._tags_of(seed_id) == ["alpha", "beta", "gamma"]

    def test_no_op_removal_does_not_touch_updated_at(self, cli_runner, initialized_env):
        """A request that matched nothing must not count as an edit.

        Otherwise a typo would make a seed nobody actually changed read as
        edited (``updated_at == created_at`` is the "never edited" test, §3).
        """
        seed_id = self._create(cli_runner)
        store = _store()
        before = store.get(seed_id).updated_at

        assert (
            cli_runner.invoke(
                main, ["update", seed_id, "--remove-tag", "nope"]
            ).exit_code
            == 0
        )

        store = _store()
        assert store.get(seed_id).updated_at == before

    def test_add_and_remove_compose_in_one_invocation(
        self, cli_runner, initialized_env
    ):
        """The two flags work together: swap one tag for another in one call."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(
            main,
            ["update", seed_id, "--remove-tag", "beta", "--add-tag", "delta"],
        )
        assert result.exit_code == 0, result.output
        assert self._tags_of(seed_id) == ["alpha", "gamma", "delta"]
        assert "1 added, 1 removed" in result.output

    def test_untouched_tags_keep_their_authored_order(
        self, cli_runner, initialized_env
    ):
        """Surviving tags are not re-sorted -- that would churn the JSONL diff."""
        seed_id = self._create(cli_runner, tags="zebra,apple,mango")

        result = cli_runner.invoke(
            main,
            ["update", seed_id, "--remove-tag", "apple", "--add-tag", "banana"],
        )
        assert result.exit_code == 0, result.output
        assert self._tags_of(seed_id) == ["zebra", "mango", "banana"]

    def test_tag_edits_work_on_an_edited_seed(self, cli_runner, initialized_env):
        """Tag edits are not content replacement, so the -c guard stays out.

        Landed alongside the guard from bead seeds-884; this is the case that
        matters, since every seed worth re-tagging has been edited.
        """
        seed_id = self._create(cli_runner)
        assert cli_runner.invoke(main, ["update", seed_id, "-a", "more"]).exit_code == 0

        result = cli_runner.invoke(
            main,
            ["update", seed_id, "--add-tag", "delta", "--remove-tag", "alpha"],
        )
        assert result.exit_code == 0, result.output
        assert result.stderr == ""
        assert self._tags_of(seed_id) == ["beta", "gamma", "delta"]

    def test_tags_with_add_tag_is_refused(self, cli_runner, initialized_env):
        """Mixing wholesale replacement with an edit is ambiguous: reject it."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(
            main, ["update", seed_id, "--tags", "x,y", "--add-tag", "delta"]
        )
        assert result.exit_code != 0
        assert "--add-tag" in result.stderr
        assert self._tags_of(seed_id) == ["alpha", "beta", "gamma"]

    def test_tags_with_remove_tag_is_refused(self, cli_runner, initialized_env):
        """Same rejection for the removal side of the pair."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(
            main, ["update", seed_id, "--tags", "x,y", "--remove-tag", "alpha"]
        )
        assert result.exit_code != 0
        assert "--remove-tag" in result.stderr
        assert self._tags_of(seed_id) == ["alpha", "beta", "gamma"]

    def test_same_tag_added_and_removed_is_refused(self, cli_runner, initialized_env):
        """No precedence rule for add-vs-remove of one tag: name the conflict."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(
            main, ["update", seed_id, "--add-tag", "beta", "--remove-tag", "beta"]
        )
        assert result.exit_code != 0
        assert "beta" in result.stderr
        assert self._tags_of(seed_id) == ["alpha", "beta", "gamma"]

    def test_help_documents_the_tags_combination_rule(self, cli_runner):
        """The chosen behavior is discoverable from --help, not just the code."""
        result = cli_runner.invoke(main, ["update", "--help"])
        assert result.exit_code == 0
        # Collapse click's line wrapping so the assertion is about the wording,
        # not about where the terminal width happened to break it.
        unwrapped = " ".join(result.output.split())
        assert "--add-tag" in unwrapped
        assert "--remove-tag" in unwrapped
        assert "cannot be combined with --tags" in unwrapped
        assert "cannot be mixed in one command" in unwrapped

    def test_wholesale_tags_still_replaces(self, cli_runner, initialized_env):
        """--tags is untouched by this bead: it still resets the whole set."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(main, ["update", seed_id, "--tags", "only,these"])
        assert result.exit_code == 0, result.output
        assert self._tags_of(seed_id) == ["only", "these"]

    def test_tags_are_stripped_and_blanks_ignored(self, cli_runner, initialized_env):
        """Whitespace is trimmed like --tags does; an empty tag adds nothing."""
        seed_id = self._create(cli_runner)

        result = cli_runner.invoke(
            main, ["update", seed_id, "--add-tag", "  delta  ", "--add-tag", "   "]
        )
        assert result.exit_code == 0, result.output
        assert self._tags_of(seed_id) == ["alpha", "beta", "gamma", "delta"]
        assert "1 added" in result.output

    @pytest.mark.parametrize(
        "flags",
        [
            ["--tags", "only,these"],
            ["--add-tag", "delta"],
            ["--remove-tag", "alpha"],
            ["--add-tag", "trellis"],
        ],
    )
    def test_tag_edits_never_touch_marks(self, cli_runner, initialized_env, flags):
        """marks are kept apart from tags (seeds-txeg): no tag edit changes one."""
        seed_id = self._create(cli_runner)
        store = _store()
        record = store.get(seed_id)
        record.marks = [SeedMark.TRELLIS, SeedMark.ASKS_FOR_WORK]
        store.save(record)

        result = cli_runner.invoke(main, ["update", seed_id, *flags])
        assert result.exit_code == 0, result.output
        assert _store().get(seed_id).marks == [
            SeedMark.TRELLIS,
            SeedMark.ASKS_FOR_WORK,
        ]


class TestIdRefValidation:
    """Tests for seed-ID cross-reference validation on create/update.

    Guards against the common failure where an agent drafts a body like
    'see seeds-117' with a hallucinated ID. See bead seeds-0vs.
    """

    def test_create_rejects_unknown_ref_in_content(self, cli_runner, initialized_env):
        result = cli_runner.invoke(
            main,
            ["create", "-t", "Test", "-c", "see seeds-99999 for context"],
        )
        assert result.exit_code != 0
        assert "unknown IDs" in result.output
        assert "seeds-99999" in result.output

    def test_create_rejects_unknown_ref_in_title(self, cli_runner, initialized_env):
        result = cli_runner.invoke(main, ["create", "-t", "Follow-up to seeds-99999"])
        assert result.exit_code != 0
        assert "seeds-99999" in result.output

    def test_create_allow_unknown_refs_overrides(self, cli_runner, initialized_env):
        result = cli_runner.invoke(
            main,
            [
                "create",
                "-t",
                "Test",
                "-c",
                "see seeds-99999",
                "--allow-unknown-refs",
            ],
        )
        assert result.exit_code == 0
        assert "Created seed" in result.output

    def test_create_accepts_existing_ref(self, cli_runner, initialized_env):
        first = cli_runner.invoke(main, ["jot", "First seed"])
        assert first.exit_code == 0
        first_id = _extract_jot_id(first.output)
        result = cli_runner.invoke(
            main, ["create", "-t", "Second", "-c", f"follow-up to {first_id}"]
        )
        assert result.exit_code == 0

    def test_create_accepts_existing_child_ref(self, cli_runner, initialized_env):
        parent = cli_runner.invoke(main, ["jot", "Parent"])
        parent_id = _extract_jot_id(parent.output)
        cli_runner.invoke(main, ["create", "-t", "Child", "--parent", parent_id])
        result = cli_runner.invoke(
            main, ["create", "-t", "Third", "-c", f"see {parent_id}.1"]
        )
        assert result.exit_code == 0

    def test_create_rejects_unknown_child_ref(self, cli_runner, initialized_env):
        cli_runner.invoke(main, ["jot", "Parent"])
        result = cli_runner.invoke(
            main, ["create", "-t", "Third", "-c", "see seeds-1.99"]
        )
        assert result.exit_code != 0
        assert "seeds-1.99" in result.output

    def test_create_accepts_text_without_refs(self, cli_runner, initialized_env):
        result = cli_runner.invoke(
            main, ["create", "-t", "Plain", "-c", "no IDs here, just words"]
        )
        assert result.exit_code == 0

    def test_update_append_rejects_unknown_ref(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(
            main, ["update", "seed-test1", "--append", "see seeds-99999"]
        )
        assert result.exit_code != 0
        assert "seeds-99999" in result.output

    def test_update_append_allow_unknown_refs_overrides(
        self, cli_runner, env_with_seeds
    ):
        result = cli_runner.invoke(
            main,
            [
                "update",
                "seed-test1",
                "--append",
                "see seeds-99999",
                "--allow-unknown-refs",
            ],
        )
        assert result.exit_code == 0

    def test_update_content_rejects_unknown_ref(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(
            main,
            ["update", "seed-test1", "-c", "rewritten body referencing seeds-99999"],
        )
        assert result.exit_code != 0
        assert "seeds-99999" in result.output

    def test_update_title_rejects_unknown_ref(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(
            main, ["update", "seed-test1", "-t", "Renamed: see seeds-99999"]
        )
        assert result.exit_code != 0
        assert "seeds-99999" in result.output


def _write_beads_export(project_root: Path, text: str) -> Path:
    """Plant a stray, frozen .beads/issues.jsonl -- which nothing may read.

    The export was retired with JSONL on 2026-09-13 (bead seeds-dlq). Tests
    write one only to prove it is ignored.
    """
    path = project_root / ".beads" / "issues.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class TestBeadRefValidation:
    """Bead IDs count as known references. See bead seeds-90o.

    seeds and beads share a project prefix, so citing a real bead in a seed
    body used to read as a hallucinated seed ID and hard-fail creation. ``bd``
    is the only source of bead IDs (bead seeds-dlq).
    """

    def test_create_accepts_bead_ref(
        self, cli_runner, initialized_env, tmp_path, monkeypatch
    ):
        make_beads_workspace(initialized_env / SEEDS_DIR)
        install_fake_bd(tmp_path, monkeypatch, stdout=json.dumps([{"id": "seeds-230"}]))
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", "promoted from seeds-230"]
        )
        assert result.exit_code == 0, result.output
        assert "Created seed" in result.output

    def test_update_accepts_bead_ref(
        self, cli_runner, env_with_seeds, tmp_path, monkeypatch
    ):
        make_beads_workspace(env_with_seeds / SEEDS_DIR)
        install_fake_bd(tmp_path, monkeypatch, stdout=json.dumps([{"id": "seeds-230"}]))
        result = cli_runner.invoke(
            main, ["update", "seed-test1", "--append", "tracked as seeds-230"]
        )
        assert result.exit_code == 0, result.output

    def test_create_still_rejects_id_in_neither(self, cli_runner, initialized_env):
        """The check is narrowed, not disabled."""
        _write_beads_export(initialized_env, '{"_type":"issue","id":"seeds-230"}\n')
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", "see seeds-99999"]
        )
        assert result.exit_code != 0
        assert "seeds-99999" in result.output

    def test_create_works_with_no_beads_dir(self, cli_runner, initialized_env):
        """Beads is optional: a project with no .beads/ is the normal case."""
        assert not (initialized_env / ".beads").exists()
        result = cli_runner.invoke(main, ["create", "-t", "Test", "-c", "plain body"])
        assert result.exit_code == 0, result.output
        assert "Error" not in result.output
        assert "Warning" not in result.output

    def test_update_works_with_no_beads_dir(self, cli_runner, env_with_seeds):
        assert not (env_with_seeds / ".beads").exists()
        result = cli_runner.invoke(
            main, ["update", "seed-test1", "--append", "see seed-test2"]
        )
        assert result.exit_code == 0, result.output
        assert "Error" not in result.output
        assert "Warning" not in result.output

    def test_a_stray_export_never_whitelists_a_ref(
        self, cli_runner, initialized_env, tmp_path, monkeypatch
    ):
        """The regression bead seeds-dlq exists for.

        A frozen export listing a bead that ``bd`` no longer has used to vouch
        for it, so the reference never reached ``bd`` to be denied.
        """
        make_beads_workspace(initialized_env / SEEDS_DIR)
        _write_beads_export(initialized_env, '{"_type":"issue","id":"seeds-gone"}\n')
        install_fake_bd(
            tmp_path,
            monkeypatch,
            stdout=json.dumps({"error": "no issues found matching the provided IDs"}),
        )
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", "built on seeds-gone"]
        )
        assert result.exit_code != 0
        assert "seeds-gone" in result.output

    def test_a_stray_export_is_not_even_opened(self, cli_runner, initialized_env):
        """Garbage in a surviving export cannot matter, because it is never read."""
        _write_beads_export(initialized_env, "not json\n")
        result = cli_runner.invoke(main, ["create", "-t", "Test", "-c", "plain body"])
        assert result.exit_code == 0, result.output
        assert "Created seed" in result.output

    def test_bd_runs_in_the_project_root_not_the_cwd(
        self, cli_runner, tmp_path, monkeypatch
    ):
        """With SEEDS_DIR pointing elsewhere, bd is asked about THAT project.

        cwd is a different directory; the lookup must follow the seeds dir.
        """
        project = tmp_path / "project"
        (project / ".seeds").mkdir(parents=True)
        make_beads_workspace(project / ".seeds")
        log = install_fake_bd(
            tmp_path, monkeypatch, stdout=json.dumps([{"id": "seeds-230"}])
        )

        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        original_cwd = os.getcwd()
        os.chdir(elsewhere)
        try:
            with patch("seeds.store.SEEDS_DIR", str(project / ".seeds")):
                store = Store(project / ".seeds")
                store.files_dir.mkdir(parents=True, exist_ok=True)
                store.set_prefix("seeds")
                good = cli_runner.invoke(
                    main, ["create", "-t", "Test", "-c", "see seeds-230"]
                )
        finally:
            os.chdir(original_cwd)

        assert good.exit_code == 0, good.output
        (line,) = call_lines(log)
        assert line.split("\t", 1)[0] == project.as_posix()


class TestLiveBeadRefValidation:
    """``bd`` is asked, and only about what it could possibly answer.

    Bead seeds-4co.23 made seeds ask ``bd`` about references a throttled
    export had missed. Bead seeds-dlq removed the export entirely: it was
    retired with JSONL and frozen, so it vouched for deleted beads. What
    remains is ``bd``, asked only about the references the store left unknown.
    """

    def _bd_knows(self, *ids):
        return json.dumps([{"id": bead_id, "title": "A real bead"} for bead_id in ids])

    def _bd_knows_nothing(self):
        return json.dumps({"error": "no issues found matching the provided IDs"})

    def test_create_accepts_bead_missing_from_the_export(
        self, cli_runner, initialized_env, tmp_path, monkeypatch
    ):
        """The regression: no export at all, and the bead was made seconds ago."""
        make_beads_workspace(initialized_env / SEEDS_DIR)
        assert not (initialized_env / ".beads" / "issues.jsonl").exists()
        install_fake_bd(tmp_path, monkeypatch, stdout=self._bd_knows("seeds-230"))
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", "promoted from seeds-230"]
        )
        assert result.exit_code == 0, result.output
        assert "Created seed" in result.output

    def test_update_accepts_bead_missing_from_the_export(
        self, cli_runner, env_with_seeds, tmp_path, monkeypatch
    ):
        make_beads_workspace(env_with_seeds / SEEDS_DIR)
        _write_beads_export(env_with_seeds, '{"_type":"issue","id":"seeds-1"}\n')
        install_fake_bd(tmp_path, monkeypatch, stdout=self._bd_knows("seeds-230"))
        result = cli_runner.invoke(
            main, ["update", "seed-test1", "--append", "tracked as seeds-230"]
        )
        assert result.exit_code == 0, result.output

    def test_hallucinated_id_is_still_rejected(
        self, cli_runner, initialized_env, tmp_path, monkeypatch
    ):
        """The hole this check exists to plug stays plugged."""
        make_beads_workspace(initialized_env / SEEDS_DIR)
        install_fake_bd(
            tmp_path, monkeypatch, stdout=self._bd_knows_nothing(), exit_code=1
        )
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", "see seeds-99999"]
        )
        assert result.exit_code != 0
        assert "seeds-99999" in result.output
        assert "may be stale" not in result.output

    def test_a_known_seed_never_reaches_bd(
        self, cli_runner, initialized_env, tmp_path, monkeypatch
    ):
        """Refs the store resolves are never asked about; bd sees only leftovers."""
        make_beads_workspace(initialized_env / SEEDS_DIR)
        store = Store(initialized_env / SEEDS_DIR)
        store.create(new_record("seeds-k3n7", "A real seed"))
        log = install_fake_bd(tmp_path, monkeypatch, stdout=self._bd_knows("seeds-777"))
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", "seeds-k3n7 and seeds-777"]
        )
        assert result.exit_code == 0, result.output
        (line,) = call_lines(log)
        _, args = line.split("\t", 1)
        assert args.split() == ["show", "seeds-777", "--json"]

    def test_no_bd_call_when_every_ref_is_a_known_seed(
        self, cli_runner, initialized_env, tmp_path, monkeypatch
    ):
        make_beads_workspace(initialized_env / SEEDS_DIR)
        store = Store(initialized_env / SEEDS_DIR)
        store.create(new_record("seeds-k3n7", "A real seed"))
        log = install_fake_bd(tmp_path, monkeypatch)
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", "follows seeds-k3n7"]
        )
        assert result.exit_code == 0, result.output
        assert call_lines(log) == []

    def test_no_bd_call_without_a_beads_workspace(
        self, cli_runner, initialized_env, tmp_path, monkeypatch
    ):
        """No beads in the project means no subprocess, ever."""
        log = install_fake_bd(tmp_path, monkeypatch, stdout=self._bd_knows("seeds-999"))
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", "see seeds-99999"]
        )
        assert result.exit_code != 0
        assert call_lines(log) == []
        assert "may be stale" not in result.output

    def test_says_bd_could_not_be_consulted_when_it_is_missing(
        self, cli_runner, initialized_env, tmp_path, monkeypatch
    ):
        """Beads in use but unreachable: say the check could not run, and do
        not point at a retired export as if it were a source.
        """
        make_beads_workspace(initialized_env / SEEDS_DIR)
        hide_bd(monkeypatch, tmp_path)
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", "see seeds-99999"]
        )
        assert result.exit_code != 0
        assert "seeds-99999" in result.output
        assert "could not be consulted" in result.output
        assert "issues.jsonl" not in result.output

    def test_allow_unknown_refs_still_skips_bd_entirely(
        self, cli_runner, initialized_env, tmp_path, monkeypatch
    ):
        make_beads_workspace(initialized_env / SEEDS_DIR)
        log = install_fake_bd(tmp_path, monkeypatch)
        result = cli_runner.invoke(
            main,
            ["create", "-t", "Test", "-c", "see seeds-99999", "--allow-unknown-refs"],
        )
        assert result.exit_code == 0, result.output
        assert call_lines(log) == []


class TestBase36RefValidation:
    """Hash-shaped references are checked too. See bead seeds-819.

    Before this, ``find_id_refs`` discarded every non-numeric token before it
    was looked up, so a body citing a base36 ID that never existed sailed
    through — the exact failure the check was built to catch, against the
    scheme every new ID now uses.
    """

    ALLOWLISTED_BODY = (
        "the seeds-marketplace plugin, seeds-cli on PyPI, a seeds-native "
        "workflow, the seeds-tool itself, seeds-generated output, "
        "seeds-level concerns, seeds-like tools, and the seeds-side of it"
    )

    # A fixed hash-shaped ID for the reference under test. The letters in the
    # suffix are load-bearing: they put the ref on the base36 path rather than
    # the numeric one, and pinning them here (instead of minting an ID and
    # hoping) is what keeps that deterministic. See bead seeds-oaw.
    HASH_ID = "seeds-k3n7"

    def test_create_rejects_hallucinated_hash_ref(self, cli_runner, initialized_env):
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", "see seeds-zq4x"]
        )
        assert result.exit_code != 0, result.output
        assert "unknown IDs" in result.output
        assert "seeds-zq4x" in result.output

    def test_create_rejects_hallucinated_hash_ref_in_title(
        self, cli_runner, initialized_env
    ):
        result = cli_runner.invoke(main, ["create", "-t", "Follow-up to seeds-zq4x"])
        assert result.exit_code != 0, result.output
        assert "seeds-zq4x" in result.output

    def test_update_rejects_hallucinated_hash_ref(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(
            main, ["update", "seed-test1", "--append", "see seeds-zq4x"]
        )
        assert result.exit_code != 0, result.output
        assert "seeds-zq4x" in result.output

    def test_allow_unknown_refs_still_overrides(self, cli_runner, initialized_env):
        result = cli_runner.invoke(
            main,
            ["create", "-t", "Test", "-c", "see seeds-zq4x", "--allow-unknown-refs"],
        )
        assert result.exit_code == 0, result.output
        assert "Created seed" in result.output

    def test_allowlisted_prose_terms_accepted(self, cli_runner, initialized_env):
        """All eight measured domain terms pass without an override."""
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", self.ALLOWLISTED_BODY]
        )
        assert result.exit_code == 0, result.output
        assert "Created seed" in result.output

    def test_real_hash_seed_ref_accepted(self, cli_runner, initialized_env):
        """A base36 ID that does exist is a reference, not a hallucination.

        The referenced seed is inserted with a known ID rather than minted by
        ``jot``. next_id() draws a random base36 suffix and base36 includes
        0-9, so ~3% of minted IDs are all digits — which used to fail the
        guard assertion here about one run in 33 (seeds-oaw), the same fact
        behind seeds-skc. The subject of the test must not be random.
        """
        suffix = self.HASH_ID.split("-", 1)[1]
        assert is_hash_suffix(suffix), self.HASH_ID
        assert not suffix.isdigit(), self.HASH_ID

        store = _store()
        store.create(_record(id=self.HASH_ID, title="First seed"))

        result = cli_runner.invoke(
            main, ["create", "-t", "Second", "-c", f"follow-up to {self.HASH_ID}"]
        )
        assert result.exit_code == 0, result.output

    def test_real_bead_ref_accepted(
        self, cli_runner, initialized_env, tmp_path, monkeypatch
    ):
        """Bead lookup (seeds-90o) still short-circuits the stricter check."""
        make_beads_workspace(initialized_env / SEEDS_DIR)
        install_fake_bd(tmp_path, monkeypatch, stdout=json.dumps([{"id": "seeds-230"}]))
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", "promoted from seeds-230"]
        )
        assert result.exit_code == 0, result.output

    def test_hash_shaped_bead_ref_accepted(
        self, cli_runner, initialized_env, tmp_path, monkeypatch
    ):
        """Beads mint base36 IDs too; those were invisible before seeds-819."""
        make_beads_workspace(initialized_env / SEEDS_DIR)
        install_fake_bd(tmp_path, monkeypatch, stdout=json.dumps([{"id": "seeds-90o"}]))
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", "tracked as seeds-90o"]
        )
        assert result.exit_code == 0, result.output

    def test_error_names_the_allowlist(self, cli_runner, initialized_env):
        """The failure has to say exactly what to add. See bead seeds-819."""
        result = cli_runner.invoke(
            main, ["create", "-t", "Test", "-c", "a seeds-idiosyncratic phrase"]
        )
        assert result.exit_code != 0, result.output
        assert "PROSE_REF_ALLOWLIST" in result.output


class TestQuestionCommands:
    """Tests for question-related commands (question-seeds + relationships)."""

    def test_ask_creates_question_seed(self, cli_runner, env_with_seeds):
        """Verify ask creates a question-type seed with relationship."""
        result = cli_runner.invoke(
            main,
            ["ask", "What is the answer?", "--seed", "seed-test1"],
        )
        assert result.exit_code == 0
        assert "seeds-" in result.output
        assert "What is the answer?" in result.output
        assert "Attached to: seed-test1" in result.output

        store = _store()
        question_seeds = store.questions_for("seed-test1")
        assert len(question_seeds) == 1
        assert question_seeds[0].title == "What is the answer?"
        assert question_seeds[0].seed_type == SeedType.QUESTION

    def test_ask_invalid_seed(self, cli_runner, initialized_env):
        """Verify ask fails with invalid seed."""
        result = cli_runner.invoke(
            main,
            ["ask", "Question?", "--seed", "nonexistent"],
        )
        assert result.exit_code != 0
        assert "not found" in result.output

    def test_answer_resolves_question_seed(self, cli_runner, env_with_seeds):
        """Verify answer sets content and resolves question-seed."""
        # Create a question-seed via ask
        result = cli_runner.invoke(
            main,
            ["ask", "What is the answer?", "--seed", "seed-test1"],
        )
        assert result.exit_code == 0
        # Extract question-seed ID from output
        q_id = result.output.split(":")[0].split()[-1]

        result = cli_runner.invoke(main, ["answer", q_id, "42"])
        assert result.exit_code == 0
        assert "42" in result.output

        store = _store()
        q_seed = store.get(q_id)
        assert q_seed.body.rstrip("\n") == "42"
        assert q_seed.status == SeedStatus.RESOLVED

    def test_questions_lists_open(self, cli_runner, env_with_seeds):
        """Verify questions shows open question-seeds."""
        # Create a question via ask
        result = cli_runner.invoke(
            main,
            ["ask", "Open question?", "--seed", "seed-test1"],
        )
        assert result.exit_code == 0

        result = cli_runner.invoke(main, ["questions"])
        assert result.exit_code == 0
        assert "Open question?" in result.output


class TestGuardCopyIsPerCaller:
    """Every command's guard must print remediation that works for THAT command.

    seeds-ijk: `_guard_content_replacement` hardcoded `update`'s prose, so once
    `answer` reused it a guarded re-answer was told to pass a `--content` flag
    that `answer` does not have. That is the same defect class as seeds-pfe,
    where the divergence refusal advised an append its own prefix check could
    never accept -- guidance describing a command other than the one it belongs
    to. These tests pin the property both bugs lacked.
    """

    def _edited_seed(self, cli_runner):
        """A seed that has been appended to, so the guard will fire on it."""
        result = cli_runner.invoke(
            main, ["create", "--title", "Guarded seed", "--content", "Original"]
        )
        assert result.exit_code == 0, result.output
        seed_id = _extract_created_id(result.output)
        assert cli_runner.invoke(main, ["update", seed_id, "-a", "more"]).exit_code == 0
        return seed_id

    def _answered_question(self, cli_runner, seed_id="seed-test1"):
        """A question-seed that already carries an answer."""
        asked = cli_runner.invoke(main, ["ask", "What is it?", "--seed", seed_id])
        assert asked.exit_code == 0, asked.output
        q_id = asked.output.split(":")[0].split()[-1]
        assert cli_runner.invoke(main, ["answer", q_id, "first"]).exit_code == 0
        return q_id

    def test_update_guard_advises_update(self, cli_runner, initialized_env):
        """`update`'s refusal names update, and its own --content/--append flags."""
        seed_id = self._edited_seed(cli_runner)

        result = cli_runner.invoke(main, ["update", seed_id, "-c", "wiped"])
        assert result.exit_code != 0
        assert f"seeds update {seed_id} --append" in result.stderr
        assert f"seeds update {seed_id} --content" in result.stderr
        assert "--replace" in result.stderr

    def test_answer_guard_advises_answer_and_never_mentions_content(
        self, cli_runner, env_with_seeds
    ):
        """`answer`'s refusal names answer -- and never a flag answer lacks.

        The negative assertion is the regression this test exists for: the
        shipped bug was the word `--content` appearing in advice to a command
        that has no such flag.
        """
        q_id = self._answered_question(cli_runner)

        result = cli_runner.invoke(main, ["answer", q_id, "second"])
        assert result.exit_code != 0
        assert f"seeds answer {q_id} " in result.stderr
        assert "--append" in result.stderr
        assert "--replace" in result.stderr
        assert "--content" not in result.stderr
        assert "seeds update" not in result.stderr

    def test_answer_guard_reason_reads_as_an_answer_not_an_edit(
        self, cli_runner, env_with_seeds
    ):
        """The refusal's opening clause describes answering, not editing."""
        q_id = self._answered_question(cli_runner)

        result = cli_runner.invoke(main, ["answer", q_id, "second"])
        assert result.exit_code != 0
        assert "has already been answered" in result.stderr
        assert "answering again would discard" in result.stderr


class TestAnswerContentGuard:
    """Tests for the guard against silently destroying a prior answer.

    seeds-btr: `answer` assigned the body unconditionally, so re-answering an
    already-answered question destroyed the previous answer with no warning.
    Mirrors TestUpdateContentGuard: reuses `_guard_content_replacement`, so a
    question that has never been answered (`ask` leaves the body empty) is
    unaffected -- only a re-answer is guarded, whether or not the answer body
    was ever edited (seeds-atw).
    """

    def _ask(self, cli_runner, seed_id="seed-test1"):
        """Create a question-seed via `ask` and return its minted ID."""
        result = cli_runner.invoke(
            main, ["ask", "What is the answer?", "--seed", seed_id]
        )
        assert result.exit_code == 0, result.output
        return result.output.split(":")[0].split()[-1]

    def _content_of(self, seed_id):
        """The seed's body, minus the file's own terminating newline.

        A seed file ends with exactly one newline and the reader hands the body
        back verbatim, so ``body`` always carries it. That newline is the
        file's, not the deliberation's, and no assertion below is about it.
        """
        return _store().get(seed_id).body.rstrip("\n")

    def test_first_answer_to_open_question_succeeds_unchanged(
        self, cli_runner, env_with_seeds
    ):
        """The new guard must not touch the ordinary, unanswered-question case."""
        q_id = self._ask(cli_runner)

        result = cli_runner.invoke(main, ["answer", q_id, "42"])
        assert result.exit_code == 0, result.output
        assert result.stderr == ""
        assert self._content_of(q_id) == "42"

        store = _store()
        q_seed = store.get(q_id)
        assert q_seed.status == SeedStatus.RESOLVED
        assert q_seed.resolved_at is not None

    def test_bare_re_answer_is_refused_and_leaves_content_untouched(
        self, cli_runner, env_with_seeds
    ):
        """The defect itself: a second bare `answer` must not destroy the first."""
        q_id = self._ask(cli_runner)
        first = cli_runner.invoke(main, ["answer", q_id, "the original answer"])
        assert first.exit_code == 0, first.output

        result = cli_runner.invoke(main, ["answer", q_id, "an overwriting answer"])
        assert result.exit_code != 0
        assert self._content_of(q_id) == "the original answer"

    def test_re_answer_is_refused_even_when_the_answer_was_never_edited(
        self, cli_runner, env_with_seeds
    ):
        """A never-edited answer body (e.g. converted from pre-0.7) is guarded.

        Before seeds-atw the guard skipped any body whose updated_at still
        equalled created_at, so this answer would have been overwritten.
        """
        record = new_record(
            "seed-qconv",
            "What was decided?",
            body="the converted answer",
            seed_type="question",
            status=SeedStatus.RESOLVED,
        )
        record.resolved_at = record.created_at
        _store().create(record)
        assert not has_been_edited(_store().get("seed-qconv"))
        path = _store().path_for("seed-qconv")
        before = path.read_bytes()

        result = cli_runner.invoke(main, ["answer", "seed-qconv", "overwritten"])
        assert result.exit_code != 0
        assert "has already been answered" in result.stderr
        assert 'seeds answer seed-qconv "..." --append' in result.stderr
        assert 'seeds answer seed-qconv "..." --replace' in result.stderr
        assert path.read_bytes() == before

    def test_replace_flag_overwrites_the_prior_answer(self, cli_runner, env_with_seeds):
        """--replace performs the discard the bare re-answer refused."""
        q_id = self._ask(cli_runner)
        cli_runner.invoke(main, ["answer", q_id, "the original answer"])

        result = cli_runner.invoke(
            main, ["answer", q_id, "the corrected answer", "--replace"]
        )
        assert result.exit_code == 0, result.output
        assert self._content_of(q_id) == "the corrected answer"

    def test_append_flag_records_a_revision_alongside_the_original(
        self, cli_runner, env_with_seeds
    ):
        """--append is the verb for a reversal: keep the original, add the revision."""
        q_id = self._ask(cli_runner)
        cli_runner.invoke(main, ["answer", q_id, "the original answer"])

        result = cli_runner.invoke(
            main, ["answer", q_id, "actually, it reversed", "--append"]
        )
        assert result.exit_code == 0, result.output
        content = self._content_of(q_id)
        assert "the original answer" in content
        assert "actually, it reversed" in content

    def test_append_and_replace_together_are_refused(self, cli_runner, env_with_seeds):
        """The two flags are contradictory; neither should silently win."""
        q_id = self._ask(cli_runner)
        cli_runner.invoke(main, ["answer", q_id, "the original answer"])

        result = cli_runner.invoke(
            main, ["answer", q_id, "which one wins?", "--append", "--replace"]
        )
        assert result.exit_code != 0
        assert self._content_of(q_id) == "the original answer"

    def test_append_re_stamps_resolved_at(self, cli_runner, env_with_seeds):
        """Design pick: every successful answer re-stamps resolved_at to now."""
        q_id = self._ask(cli_runner)
        cli_runner.invoke(main, ["answer", q_id, "the original answer"])
        store = _store()
        first_resolved_at = store.get(q_id).resolved_at

        result = cli_runner.invoke(
            main, ["answer", q_id, "a later revision", "--append"]
        )
        assert result.exit_code == 0, result.output

        store = _store()
        second_resolved_at = store.get(q_id).resolved_at
        assert second_resolved_at > first_resolved_at

    def test_answer_help_documents_both_flags(self, cli_runner):
        result = cli_runner.invoke(main, ["answer", "--help"])
        assert result.exit_code == 0
        assert "--append" in result.output
        assert "--replace" in result.output


class TestLinkCommand:
    """Tests for 'seeds link' command."""

    def test_link_creates_bidirectional_relationship(self, cli_runner, env_with_seeds):
        """Verify link creates bidirectional relates-to relationship."""
        result = cli_runner.invoke(
            main,
            ["link", "seed-test1", "--relates-to", "seed-test2"],
        )
        assert result.exit_code == 0
        assert "Linked" in result.output

        # relates-to is symmetric, so it is stored as itself in BOTH files
        # (docs/storage-format.md §5.1/§5.2) -- there is no second table to
        # ask, and a one-sided edge is a `seeds check` violation.
        store = _store()
        near = store.get("seed-test1").relationships
        far = store.get("seed-test2").relationships
        assert [(e.target_id, e.rel_type) for e in near] == [
            ("seed-test2", RelationType.RELATES_TO)
        ]
        assert [(e.target_id, e.rel_type) for e in far] == [
            ("seed-test1", RelationType.RELATES_TO)
        ]
        assert near[0].created_at == far[0].created_at

    def test_link_already_linked(self, cli_runner, env_with_seeds):
        """Verify link handles already linked seeds."""
        # Link first
        cli_runner.invoke(
            main,
            ["link", "seed-test1", "--relates-to", "seed-test2"],
        )

        # Try to link again
        result = cli_runner.invoke(
            main,
            ["link", "seed-test1", "--relates-to", "seed-test2"],
        )
        assert result.exit_code == 0
        assert "Already linked" in result.output

    @pytest.mark.parametrize("rel_type", ["supersedes", "superseded-by"])
    def test_link_does_not_offer_the_supersede_types(
        self, cli_runner, env_with_seeds, rel_type
    ):
        """The 0.8.0 `seeds supersede` verb is their only writer (seeds-txeg)."""
        result = cli_runner.invoke(
            main,
            ["link", "seed-test1", "--relates-to", "seed-test2", "--type", rel_type],
        )
        assert result.exit_code != 0
        assert "Invalid value for '--type'" in result.output
        assert _store().get("seed-test1").relationships == []

    def test_link_with_type(self, cli_runner, env_with_seeds):
        """Verify link with --type creates typed relationship."""
        result = cli_runner.invoke(
            main,
            ["link", "seed-test1", "--relates-to", "seed-test2", "--type", "questions"],
        )
        assert result.exit_code == 0
        assert "questions" in result.output

        # `questions` is directional, so the far end stores its named inverse.
        store = _store()
        assert [
            (e.target_id, e.rel_type) for e in store.get("seed-test1").relationships
        ] == [("seed-test2", RelationType.QUESTIONS)]
        assert [
            (e.target_id, e.rel_type) for e in store.get("seed-test2").relationships
        ] == [("seed-test1", RelationType.QUESTIONED_BY)]


class TestReadyDeferredBlocked:
    """Tests for ready, deferred, and blocked commands."""

    def test_ready_shows_captured_seeds(self, cli_runner, env_with_seeds):
        """Verify ready shows captured seeds, and exploring ones as captured."""
        result = cli_runner.invoke(main, ["ready"])
        assert result.exit_code == 0
        assert "seed-test1" in result.output
        assert "seed-test2" in result.output  # exploring reads as captured
        assert "seed-test3" not in result.output  # deferred

    def test_deferred_shows_deferred_seeds(self, cli_runner, env_with_seeds):
        """Verify deferred shows only deferred seeds."""
        result = cli_runner.invoke(main, ["deferred"])
        assert result.exit_code == 0
        assert "seed-test3" in result.output
        assert "seed-test1" not in result.output

    def test_blocked_shows_blocked_seeds(self, cli_runner, env_with_seeds):
        """Verify blocked shows seeds with unresolved children."""
        result = cli_runner.invoke(main, ["blocked"])
        assert result.exit_code == 0
        # seed-test1 has child seed-test1.1 which is captured (unresolved)
        assert "seed-test1" in result.output


class TestTreeCommand:
    """Tests for 'seeds tree' command."""

    def test_tree_shows_hierarchy(self, cli_runner, env_with_seeds):
        """Verify tree shows parent-child hierarchy."""
        result = cli_runner.invoke(main, ["tree", "seed-test1"])
        assert result.exit_code == 0
        assert "Current:" in result.output
        assert "seed-test1" in result.output
        assert "Children:" in result.output
        assert "seed-test1.1" in result.output


class TestPrimeCommand:
    """Tests for 'seeds prime' command."""

    @pytest.mark.parametrize("argv", [["prime"], ["prime", "--full"]])
    def test_prime_outputs_context_in_seeds_project(
        self, argv, cli_runner, initialized_env
    ):
        """Verify prime outputs workflow context when in a seeds project."""
        result = cli_runner.invoke(main, argv)
        assert result.exit_code == 0
        assert "seeds Workflow Context" in result.output
        assert "seeds jot" in result.output

    # --- The short form: the default, and what the plugin hooks inject ------
    # Bead seeds-oiy, ruled on seed seeds-i9y6.1.

    SHORT_BUDGET = 3500  # characters; bd prime is ~3,326

    SHORT_SECTIONS = (
        "## Seed or bead?",
        "## Capture the journey",
        "## Essential Commands",
        "## Correcting what a seed says",
        "## Session end",
        "**Store:**",
    )

    def test_short_form_is_the_default_and_leads_with_seed_or_bead(
        self, cli_runner, env_with_seeds
    ):
        """Seed-or-bead comes FIRST: deliberation filed as beads is the failure
        this form exists to stop (seed seeds-i9y6)."""
        out = cli_runner.invoke(main, ["prime"]).output

        positions = [out.find(heading) for heading in self.SHORT_SECTIONS]
        assert all(p >= 0 for p in positions), dict(
            zip(self.SHORT_SECTIONS, positions, strict=True)
        )
        assert positions == sorted(positions)
        first_section = out[out.index("\n## ") + 1 :].split("\n", 1)[0]
        assert first_section.startswith("## Seed or bead?")

    def test_short_form_points_at_full_for_recovery(self, cli_runner, initialized_env):
        head = cli_runner.invoke(main, ["prime"]).output.splitlines()[:5]
        assert any("seeds prime --full" in line for line in head), head

    def test_short_form_carries_no_full_only_material(self, cli_runner, env_with_seeds):
        out = cli_runner.invoke(main, ["prime"]).output

        assert "## Current Seeds" not in out
        assert "Recently Updated" not in out
        assert "seed-test1" not in out
        assert "### Gating Commits" not in out
        assert "seeds check --gate" not in out

    def test_short_form_names_both_correction_routes(self, cli_runner, initialized_env):
        """Option C (seed seeds-zxq8): --edit for a false fact, an appended dated
        note for a moved-past position."""
        out = cli_runner.invoke(main, ["prime"]).output
        _, _, section = out.partition("## Correcting what a seed says")
        section = section.split("\n## ")[0]

        assert "`seeds update <id> --edit OLD NEW`" in section
        assert "append a dated note" in section
        assert "Do not delete the old position" in section

    @pytest.mark.parametrize("argv", [["prime"], ["prime", "--full"]])
    def test_prime_says_never_to_discard_a_writes_stderr(
        self, argv, cli_runner, initialized_env
    ):
        """Bead seeds-zb4m (seed seeds-wmge): a refused write exits 1 and says
        why on stderr. Titan transcripts held 138 seeds writes with stderr sent
        to /dev/null, so each refusal was invisible to the agent."""
        out = cli_runner.invoke(main, argv).output

        assert "write's stderr to /dev/null" in out.lower()
        assert "only stdout" in out
        assert 'out=$(seeds <command> ... 2>&1) || echo "$out"' in out

    def test_short_form_count_line_is_computed(self, cli_runner, env_with_seeds):
        """Fixture: four seeds, none a question, seed-test2 still `exploring`.

        An unmigrated `exploring` seed adds a sentence that names seeds migrate.
        """
        out = cli_runner.invoke(main, ["prime"]).output

        assert (
            "**Store:** 4 seeds · 0 open questions. "
            "`seeds ready` shows what needs attention. "
            "1 seed(s) still have the retired status `exploring`: "
            "run `seeds migrate` once."
        ) in out

    def test_short_form_count_line_has_no_migrate_notice_when_migrated(
        self, cli_runner, initialized_env
    ):
        cli_runner.invoke(main, ["jot", "One idea"])
        out = cli_runner.invoke(main, ["prime"]).output

        assert "**Store:** 1 seeds · 0 open questions." in out
        assert "seeds migrate" not in out

    def test_short_form_gives_one_line_per_status(self, cli_runner, initialized_env):
        """Bead seeds-a30f (seed seeds-txeg): each status, with its use and misuse."""
        out = cli_runner.invoke(main, ["prime"]).output
        _, _, section = out.partition("## Statuses")
        section = section.split("\n## ")[0]

        for name in ("`captured`", "`resolved`", "`deferred`", "`abandoned`"):
            lines = [
                line for line in section.splitlines() if line.startswith(f"- {name}")
            ]
            assert len(lines) == 1, (name, section)
        assert "SAME turn" in section
        assert '`seeds defer <id> -r "revisit when' in section
        assert "--asks-for-work" in section
        assert "seeds supersede <old> --by <new>" in section
        assert "seeds reopen <id>" in section
        assert "RULED YYYY-MM-DD" in section

    @pytest.mark.parametrize("argv", [["prime"], ["prime", "--full"]])
    def test_prime_teaches_no_retired_verb(self, argv, cli_runner, initialized_env):
        """0.8.0 retired seeds explore, and seeds defer refuses without -r."""
        out = cli_runner.invoke(main, argv).output

        assert "seeds explore" not in out
        assert "`seeds defer <id>`" not in out
        assert "unresolved children" not in out

    def test_full_form_says_when_to_use_each_status_and_when_not(
        self, cli_runner, initialized_env
    ):
        out = cli_runner.invoke(main, ["prime", "--full"]).output
        _, _, section = out.partition("### Statuses and Markers")
        section = section.split("\n### ")[0]

        for heading in (
            "**`captured`:",
            "**`resolved`:",
            "**`--asks-for-work`",
            "**`deferred`:",
            "**`abandoned`:",
            "**`trellis` marker:",
            "**`seeds reopen <id>`:",
        ):
            assert heading in section, heading
            block = section.split(heading, 1)[1].split("\n**", 1)[0]
            assert "Not " in block or "Never" in block, heading
        assert "## Open questions" in section
        assert "RULED 2026-12-02" in section

    def test_full_form_names_seeds_migrate(self, cli_runner, initialized_env):
        out = cli_runner.invoke(main, ["prime", "--full"]).output

        assert "run `seeds migrate` once in each store" in out

    def test_short_form_no_digest_drops_the_count_line(
        self, cli_runner, env_with_seeds
    ):
        out = cli_runner.invoke(main, ["prime", "--no-digest"]).output

        assert "**Store:**" not in out
        assert "## Session end" in out

    def test_short_form_ignores_digest_limit(self, cli_runner, env_with_seeds):
        """--digest-limit caps --full's list; the short form has none to cap."""
        plain = cli_runner.invoke(main, ["prime"]).output
        limited = cli_runner.invoke(main, ["prime", "--digest-limit", "1"]).output

        assert limited == plain

    def test_short_form_stays_within_its_budget(self, cli_runner, env_with_seeds):
        """It is injected at every session start and compaction, so it must not
        quietly grow back into the ~25,000-character full reference."""
        out = cli_runner.invoke(main, ["prime"]).output

        assert len(out) <= self.SHORT_BUDGET, len(out)

    def test_short_form_stays_within_its_budget_on_this_repos_store(self):
        """The same budget, measured on the real corpus (read-only)."""
        from seeds.prime import get_prime_output

        store_dir = Path(__file__).resolve().parent.parent / ".seeds"
        if not (store_dir / "seeds").is_dir():
            pytest.skip("no seed store in this source tree")

        out = get_prime_output(store=Store(store_dir))

        assert "**Store:**" in out
        assert len(out) <= self.SHORT_BUDGET, len(out)

    def test_full_updating_list_names_edit(self, cli_runner, initialized_env):
        out = cli_runner.invoke(main, ["prime", "--full"]).output
        _, _, section = out.partition("### Updating")
        section = section.split("\n### ")[0]

        assert "`seeds update <id> --edit OLD NEW`" in section

    def test_full_form_says_it_is_the_full_reference(self, cli_runner, initialized_env):
        head = cli_runner.invoke(main, ["prime", "--full"]).output.splitlines()[:5]
        assert any("seeds prime --full" in line for line in head), head

    def test_prime_documents_prefix_commands(self, cli_runner, initialized_env):
        """Verify prime mentions the new prefix-related commands."""
        result = cli_runner.invoke(main, ["prime", "--full"])
        assert result.exit_code == 0
        assert "seeds rename-prefix" in result.output
        assert "seeds prefix" in result.output
        assert "--dry-run" in result.output

    def test_prime_tells_agents_to_fence_verbatim_text(
        self, cli_runner, initialized_env
    ):
        """Agents write nearly every body, and the writer formats what they
        hand it: unfenced literal text is silently reshaped."""
        result = cli_runner.invoke(main, ["prime", "--full"])
        assert result.exit_code == 0
        assert "FENCE anything that must stay verbatim" in result.output
        assert "mdformat" in result.output

    def test_prime_states_the_correct_vs_supersede_discipline(
        self, cli_runner, initialized_env
    ):
        """Beads seeds-2ya and seeds-oq2 (option C, seed seeds-zxq8).

        The recorded failure is misfiling, not ignorance, so prime carries the
        discriminating question and both halves of the rule: a FALSE fact goes
        through --edit in place; a position MOVED PAST gets an appended, dated
        note. The marker is still named, as optional, never as asked for.
        """
        result = cli_runner.invoke(main, ["prime", "--full"])

        assert result.exit_code == 0
        out = result.output
        assert "was it FALSE, or a position we MOVED PAST?" in out
        assert "A fact that turned out FALSE is corrected in place" in out
        assert "`seeds update <id> --edit OLD NEW`" in out
        assert "MOVED PAST is kept, and a labelled, dated note" in out
        assert "`seeds update <id> --append`, labelled RULED, UPDATE or" in out
        assert "UPDATE YYYY-MM-DD: <what changed" in out
        assert "still valid but optional" in out
        # The old instruction, that a moved-past position is MARKED, is gone.
        assert "is kept, and marked" not in out
        assert "reason mandatory" not in out

    def test_prime_names_the_marker_in_a_form_the_strict_reader_accepts(
        self, cli_runner, initialized_env
    ):
        """Under C the example block shows a dated note, not a marker, so this
        test (seeds-2ya's grammar check, changed by seeds-oq2) now parses the
        marker prime names inline: optional guidance still cannot drift from
        the §6.1 grammar it summarises."""
        from seeds.seedfile import superseded_scopes

        out = cli_runner.invoke(main, ["prime", "--full"]).output
        _, _, section = out.partition("### Correcting vs. Superseding")
        section = section.split("\n### ")[0]
        (marker,) = [
            span for span in section.split("`") if span.startswith("> [!SUPERSEDED]")
        ]
        body = (
            "## Old position\n"
            + marker.replace("YYYY-MM-DD", "2026-09-30").replace(
                "<reason>", "overtaken by the new design"
            )
            + "\n\nretired text\n"
        )

        (scope,) = superseded_scopes(body)
        assert scope.reason == "overtaken by the new design"

    def test_update_help_states_the_correct_vs_supersede_discipline(self, cli_runner):
        """`update` is the verb agents edit bodies with, so its --help carries
        the rule too (beads seeds-2ya, seeds-oq2)."""
        result = cli_runner.invoke(main, ["update", "--help"])

        assert result.exit_code == 0
        text = " ".join(result.output.split())
        assert "was the old text FALSE, or a position we MOVED PAST?" in text
        assert "turned out false is corrected in place with --edit" in text
        assert "a labelled, dated note is appended with --append" in text
        assert "UPDATE YYYY-MM-DD: <what changed, and why>" in result.output
        assert "still valid, but optional" in text
        assert "is kept and marked" not in text

    def test_prime_teaches_the_cross_repo_rg_recipe(self, cli_runner, initialized_env):
        """Bead seeds-4co.20: the gap prime exists to close.

        All 35 transcript invocations of cross-repo seed search were hand-rolled
        shell loops, reinvented each time, because nothing told the agent how.
        The recipe has to be in the document an agent is handed, not left to
        instinct -- and it has to name the glob rather than a loop.
        """
        result = cli_runner.invoke(main, ["prime", "--full"])

        assert result.exit_code == 0
        assert "rg -l" in result.output
        assert "/.seeds/seeds/" in result.output
        assert "-C2" in result.output, "context lines are half of why rg wins"
        assert "do not invent a shell loop" in result.output

    def test_prime_names_the_one_line_commit_gate_recipe(
        self, cli_runner, initialized_env
    ):
        """Bead seeds-l80: the recipe ships in the package (seeds-gi9k), so an
        agent in any repo learns the one line rather than inventing a wrapper.
        Asserted verbatim, recipe line and all, because a variant is the drift
        the flag exists to stop."""
        result = cli_runner.invoke(main, ["prime", "--full"])

        assert result.exit_code == 0
        assert (
            "seeds-check:\n"
            "    @command -v seeds >/dev/null 2>&1 || exit 0; seeds check --gate\n"
        ) in result.output
        assert "SEEDS_GATE_CONFIRM=1" in result.output

    def test_prime_does_not_send_agents_back_to_the_retired_jsonl(
        self, cli_runner, initialized_env
    ):
        result = cli_runner.invoke(main, ["prime", "--full"])

        _, _, recipe = result.output.partition("Searching Across Repos")
        assert "retired" in recipe
        assert "stale" in recipe

    def test_prime_frames_export_as_structured_extraction_not_search(
        self, cli_runner, initialized_env
    ):
        result = cli_runner.invoke(main, ["prime", "--full"])

        assert "STRUCTURED extraction" in result.output
        assert "DuckDB" in result.output

    @pytest.mark.parametrize("argv", [["prime"], ["prime", "--full"]])
    def test_prime_silent_exit_outside_seeds_project(self, argv, cli_runner):
        """Verify prime silently exits when not in a seeds project."""
        with tempfile.TemporaryDirectory() as tmpdir:
            original_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                result = cli_runner.invoke(main, argv)
                assert result.exit_code == 0
                assert result.output == ""  # Silent exit - no output
            finally:
                os.chdir(original_cwd)

    def test_prime_includes_digest_with_seeds(self, cli_runner, env_with_seeds):
        """Prime should append a digest of project state when seeds exist."""
        result = cli_runner.invoke(main, ["prime", "--full"])
        assert result.exit_code == 0
        assert "## Current Seeds" in result.output
        assert "Counts:" in result.output
        # Fixture has captured + exploring + deferred + child
        assert "seed-test1" in result.output
        assert "seed-test2" in result.output

    def test_prime_no_digest_flag_omits_digest(self, cli_runner, env_with_seeds):
        """--no-digest should produce only the workflow text."""
        result = cli_runner.invoke(main, ["prime", "--full", "--no-digest"])
        assert result.exit_code == 0
        assert "seeds Workflow Context" in result.output
        assert "## Current Seeds" not in result.output
        assert "seed-test1" not in result.output

    def test_prime_digest_with_empty_project(self, cli_runner, initialized_env):
        """Empty project should produce a friendly empty-digest hint."""
        result = cli_runner.invoke(main, ["prime", "--full"])
        assert result.exit_code == 0
        assert "## Current Seeds" in result.output
        assert "Project is empty" in result.output

    def test_prime_digest_limit_respected(self, cli_runner, env_with_seeds):
        """--digest-limit should cap the Recently Updated section."""
        result = cli_runner.invoke(main, ["prime", "--full", "--digest-limit", "1"])
        assert result.exit_code == 0
        assert "Recently Updated (top 1)" in result.output

    def test_prime_digest_counts_exploring_as_captured_and_names_migrate(
        self, cli_runner, env_with_seeds
    ):
        """`exploring` is retired in 0.8.0: no section of its own, a notice."""
        result = cli_runner.invoke(main, ["prime", "--full"])
        assert result.exit_code == 0
        # Fixture sets seed-test2 to EXPLORING
        assert "Active Exploration" not in result.output
        assert " exploring," not in result.output
        assert "1 seed(s) still have the retired status `exploring`" in result.output


class TestShowOutputFile:
    """Tests for 'seeds show --output-file' flag."""

    def test_show_output_file_creates_temp_file(self, cli_runner, env_with_seeds):
        """Verify show --output-file writes to temp file and prints path."""
        result = cli_runner.invoke(main, ["show", "seed-test1", "--output-file"])
        assert result.exit_code == 0
        # Output should be a file path
        output_path = result.output.strip()
        assert "seeds-seed-test1-" in output_path

        # File should contain seed details
        content = Path(output_path).read_text()
        assert "seed-test1" in content
        assert "Test Seed 1" in content

        # Cleanup
        Path(output_path).unlink(missing_ok=True)


class TestShowDetailFormatting:
    """Tests for format_seed_detail covering various fields."""

    def test_show_with_tags(self, cli_runner, initialized_env):
        """Verify show displays tags."""
        store = _store()
        seed = _record(
            id="seed-tagged", title="Tagged Seed", tags=["important", "urgent"]
        )
        store.create(seed)

        result = cli_runner.invoke(main, ["show", "seed-tagged"])
        assert result.exit_code == 0
        assert "Tags:" in result.output
        assert "important" in result.output

    def test_show_with_content(self, cli_runner, initialized_env):
        """Verify show displays content."""
        store = _store()
        seed = _record(
            id="seed-content", title="Content Seed", content="Detailed content here"
        )
        store.create(seed)

        result = cli_runner.invoke(main, ["show", "seed-content"])
        assert result.exit_code == 0
        assert "Content:" in result.output
        assert "Detailed content here" in result.output

    def test_show_with_related(self, cli_runner, initialized_env):
        """Verify show displays related seeds via relationships."""
        store = _store()
        seed1 = _record(id="seed-r1", title="Seed 1")
        seed2 = _record(id="seed-r2", title="Seed 2")
        store.create(seed1)
        store.create(seed2)
        store.link("seed-r1", "seed-r2", RelationType.RELATES_TO)

        result = cli_runner.invoke(main, ["show", "seed-r1"])
        assert result.exit_code == 0
        assert "Related to:" in result.output
        assert "seed-r2" in result.output

    def test_show_child_displays_parent(self, cli_runner, env_with_seeds):
        """Verify show of child displays parent ID."""
        result = cli_runner.invoke(main, ["show", "seed-test1.1"])
        assert result.exit_code == 0
        assert "Parent: seed-test1" in result.output

    def test_show_with_questions_flag(self, cli_runner, env_with_seeds):
        """Verify show --questions displays question-seeds via relationships."""
        store = _store()
        q_seed = _record(
            id="seeds-qshow", title="Show this?", seed_type=SeedType.QUESTION
        )
        store.create(q_seed)
        store.link("seeds-qshow", "seed-test1", RelationType.QUESTIONS)

        result = cli_runner.invoke(main, ["show", "seed-test1", "--questions"])
        assert result.exit_code == 0
        assert "Questions:" in result.output
        assert "seeds-qshow" in result.output
        assert "Show this?" in result.output

    def test_show_with_answered_question(self, cli_runner, env_with_seeds):
        """Verify show displays answered question-seeds with content."""
        store = _store()
        q_seed = _record(
            id="seeds-qanswered",
            title="Answered?",
            content="Yes it is",
            seed_type=SeedType.QUESTION,
            status=SeedStatus.RESOLVED,
        )
        store.create(q_seed)
        store.link("seeds-qanswered", "seed-test1", RelationType.QUESTIONS)

        result = cli_runner.invoke(main, ["show", "seed-test1", "--questions"])
        assert result.exit_code == 0
        assert "Yes it is" in result.output


class TestEmptyStateLists:
    """Tests for empty state messages in ready/deferred/blocked."""

    def test_ready_no_seeds(self, cli_runner, initialized_env):
        """Verify ready shows message when no captured seeds."""
        result = cli_runner.invoke(main, ["ready"])
        assert result.exit_code == 0
        assert "No captured seeds" in result.output

    def test_deferred_no_seeds(self, cli_runner, initialized_env):
        """Verify deferred shows message when no deferred seeds."""
        result = cli_runner.invoke(main, ["deferred"])
        assert result.exit_code == 0
        assert "No deferred seeds" in result.output

    def test_blocked_no_seeds(self, cli_runner, initialized_env):
        """Verify blocked shows message when no blocked seeds."""
        result = cli_runner.invoke(main, ["blocked"])
        assert result.exit_code == 0
        assert "No blocked seeds" in result.output


class TestExploreRetired:
    """seeds explore is a refusing stub that names seeds reopen (seeds-acae).

    These replace the tests of explore's old behaviour: its status change and
    its warning on a seed that was not captured.
    """

    @pytest.mark.parametrize("seed_id", ["seed-test1", "seed-test2", "seed-test3"])
    def test_explore_exits_1_and_changes_nothing(
        self, cli_runner, env_with_seeds, seed_id
    ):
        path = env_with_seeds / SEEDS_DIR / "seeds" / f"{seed_id}.md"
        before = path.read_bytes()

        result = cli_runner.invoke(main, ["explore", seed_id])

        assert result.exit_code == 1
        assert path.read_bytes() == before

    def test_explore_names_reopen_with_the_id(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(main, ["explore", "seed-test3"])
        assert result.stderr == (
            "seeds explore is retired in 0.8.0. The `exploring` status is "
            "gone. To return a deferred, resolved or abandoned seed to "
            "captured, run: seeds reopen seed-test3\n"
        )

    def test_explore_is_hidden_from_help(self, cli_runner):
        result = cli_runner.invoke(main, ["--help"])
        assert result.exit_code == 0
        commands = {
            line.split()[0]
            for line in result.output.splitlines()
            if line.startswith("  ")
        }
        assert "explore" not in commands
        assert "reopen" in commands


class TestReopen:
    """seeds reopen returns a closed seed to captured (seeds-acae)."""

    def _set(self, seed_id, status, resolution="", body=""):
        store = _store()
        record = store.get(seed_id)
        record.status = status
        record.resolution = resolution
        record.body = body
        record.resolved_at = (
            record.updated_at if status.value in ("resolved", "abandoned") else None
        )
        store.save(record)

    @pytest.mark.parametrize(
        "status", [SeedStatus.DEFERRED, SeedStatus.RESOLVED, SeedStatus.ABANDONED]
    )
    def test_reopen_sets_captured_and_clears_the_ruling(
        self, cli_runner, env_with_seeds, status
    ):
        self._set("seed-test1", status, resolution="Old ruling")

        result = cli_runner.invoke(main, ["reopen", "seed-test1"])

        assert result.exit_code == 0, result.output
        seed = _store().get("seed-test1")
        assert seed.status == SeedStatus.CAPTURED
        assert seed.resolution == ""
        assert seed.resolved_at is None

    def test_reopen_records_the_old_ruling_in_the_body(
        self, cli_runner, env_with_seeds
    ):
        self._set(
            "seed-test1",
            SeedStatus.RESOLVED,
            resolution="Shipped in PR 42",
            body="The deliberation.",
        )

        result = cli_runner.invoke(
            main, ["reopen", "seed-test1", "-r", "PR 42 was reverted"]
        )

        assert result.exit_code == 0, result.output
        assert "Reason: PR 42 was reverted" in result.output
        body = _store().get("seed-test1").body.rstrip("\n")
        today = now_utc().strftime("%Y-%m-%d")
        assert body == (
            "The deliberation.\n\n"
            f"REOPENED {today}: PR 42 was reverted\n"
            "Previous status: resolved. Previous resolution: Shipped in PR 42"
        )

    def test_reopen_without_reason_or_resolution(self, cli_runner, env_with_seeds):
        """No reason and no resolution: the note keeps the date and status."""
        self._set("seed-test1", SeedStatus.DEFERRED)

        result = cli_runner.invoke(main, ["reopen", "seed-test1"])

        assert result.exit_code == 0, result.output
        today = now_utc().strftime("%Y-%m-%d")
        assert _store().get("seed-test1").body.rstrip("\n") == (
            f"REOPENED {today}\nPrevious status: deferred."
        )

    def test_reopen_passes_check(self, cli_runner, env_with_seeds):
        self._set("seed-test1", SeedStatus.RESOLVED, resolution="Done")
        assert cli_runner.invoke(main, ["reopen", "seed-test1"]).exit_code == 0

        result = cli_runner.invoke(main, ["check"])
        assert result.exit_code == 0, result.output

    @pytest.mark.parametrize("seed_id", ["seed-test1", "seed-test2"])
    def test_reopen_refuses_an_open_seed(self, cli_runner, env_with_seeds, seed_id):
        """captured, and exploring not yet migrated, are already open."""
        path = env_with_seeds / SEEDS_DIR / "seeds" / f"{seed_id}.md"
        before = path.read_bytes()

        result = cli_runner.invoke(main, ["reopen", seed_id])

        assert result.exit_code == 1
        assert "already open" in result.stderr
        assert path.read_bytes() == before

    def test_reopen_refuses_a_swallowed_flag(self, cli_runner, env_with_seeds):
        self._set("seed-test1", SeedStatus.RESOLVED, resolution="Done")

        result = cli_runner.invoke(main, ["reopen", "seed-test1", "--reason", "--help"])

        assert result.exit_code != 0
        assert _store().get("seed-test1").status == SeedStatus.RESOLVED

    def test_reopen_unknown_seed(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(main, ["reopen", "seed-nope"])
        assert result.exit_code != 0


class TestDefer:
    """seeds defer requires a revisit condition and dates it (seeds-0aa4)."""

    def _path(self, root, seed_id="seed-test1"):
        return root / SEEDS_DIR / "seeds" / f"{seed_id}.md"

    def test_defer_appends_a_dated_line_and_leaves_resolution(
        self, cli_runner, env_with_seeds
    ):
        store = _store()
        record = store.get("seed-test1")
        record.body = "The deliberation."
        store.save(record)

        result = cli_runner.invoke(
            main, ["defer", "seed-test1", "-r", "revisit when 2.0 ships"]
        )

        assert result.exit_code == 0, result.output
        assert "Revisit: revisit when 2.0 ships" in result.output
        seed = _store().get("seed-test1")
        today = now_utc().strftime("%Y-%m-%d")
        assert seed.status == SeedStatus.DEFERRED
        assert seed.resolution == ""
        assert seed.resolved_at is None
        assert seed.body.rstrip("\n") == (
            f"The deliberation.\n\nDEFERRED {today}: revisit when 2.0 ships"
        )

    def test_deferring_again_appends_another_line(self, cli_runner, env_with_seeds):
        for reason in ("revisit when A ships", "revisit when B ships"):
            result = cli_runner.invoke(
                main, ["defer", "seed-test1", "--reason", reason]
            )
            assert result.exit_code == 0, result.output

        today = now_utc().strftime("%Y-%m-%d")
        body = _store().get("seed-test1").body
        assert f"DEFERRED {today}: revisit when A ships" in body
        assert f"DEFERRED {today}: revisit when B ships" in body
        assert body.index("A ships") < body.index("B ships")

    @pytest.mark.parametrize("extra", [[], ["-r", ""], ["-r", "   "]])
    def test_defer_without_a_reason_is_refused(self, cli_runner, env_with_seeds, extra):
        path = self._path(env_with_seeds)
        before = path.read_bytes()

        result = cli_runner.invoke(main, ["defer", "seed-test1", *extra])

        assert result.exit_code == 2
        assert "seeds defer needs -r: say when to revisit" in result.stderr
        assert 'seeds defer seed-test1 -r "revisit when' in result.stderr
        assert path.read_bytes() == before

    def test_defer_refuses_a_swallowed_flag(self, cli_runner, env_with_seeds):
        path = self._path(env_with_seeds)
        before = path.read_bytes()

        result = cli_runner.invoke(main, ["defer", "seed-test1", "-r", "--help"])

        assert result.exit_code == 1
        assert "swallowed" in result.stderr
        assert path.read_bytes() == before

    def test_defer_passes_check(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(
            main, ["defer", "seed-test1", "-r", "revisit when the API is stable"]
        )
        assert result.exit_code == 0, result.output

        result = cli_runner.invoke(main, ["check"])
        assert result.exit_code == 0, result.output


class TestSupersede:
    """seeds supersede <old> --by <new> (seeds-ndem)."""

    def _path(self, root, seed_id):
        return root / SEEDS_DIR / "seeds" / f"{seed_id}.md"

    def _close(self, seed_id, status, resolution, body):
        store = _store()
        record = store.get(seed_id)
        record.status = status
        record.resolution = resolution
        record.body = body
        record.resolved_at = record.updated_at
        store.save(record)

    def _assert_edges(self, old_id, new_id):
        store = _store()
        assert [(e.target_id, e.rel_type) for e in store.get(new_id).relationships] == [
            (old_id, RelationType.SUPERSEDES)
        ]
        assert [(e.target_id, e.rel_type) for e in store.get(old_id).relationships] == [
            (new_id, RelationType.SUPERSEDED_BY)
        ]

    def _check_is_green(self, cli_runner):
        result = cli_runner.invoke(main, ["check"])
        assert result.exit_code == 0, result.output

    @pytest.mark.parametrize(
        ("old_id", "new_id"),
        [
            ("seed-test1.1", "seed-test2"),  # captured
            ("seed-test2", "seed-test3"),  # exploring, not yet migrated
            ("seed-test3", "seed-test2"),  # deferred
        ],
    )
    def test_supersede_resolves_an_open_seed(
        self, cli_runner, env_with_seeds, old_id, new_id
    ):
        new_title = _store().get(new_id).title

        result = cli_runner.invoke(main, ["supersede", old_id, "--by", new_id])

        assert result.exit_code == 0, result.output
        old = _store().get(old_id)
        assert old.status == SeedStatus.RESOLVED
        assert old.resolved_at is not None
        assert old.resolution == f"Superseded by {new_id}: {new_title}"
        assert "SUPERSEDED" not in old.body
        assert _store().get(new_id).status != SeedStatus.RESOLVED
        self._assert_edges(old_id, new_id)
        self._check_is_green(cli_runner)

    @pytest.mark.parametrize("status", [SeedStatus.RESOLVED, SeedStatus.ABANDONED])
    def test_supersede_keeps_the_ruling_of_a_closed_seed(
        self, cli_runner, env_with_seeds, status
    ):
        self._close("seed-test2", status, "The original ruling", "Deliberation.")

        result = cli_runner.invoke(
            main, ["supersede", "seed-test2", "--by", "seed-test3"]
        )

        assert result.exit_code == 0, result.output
        old = _store().get("seed-test2")
        assert old.status == status
        assert old.resolution == "The original ruling"
        today = now_utc().strftime("%Y-%m-%d")
        assert old.body.rstrip("\n") == (
            f"Deliberation.\n\nSUPERSEDED {today} by seed-test3: Test Seed 3"
        )
        self._assert_edges("seed-test2", "seed-test3")
        self._check_is_green(cli_runner)

    def test_closed_seed_skips_the_gate(self, cli_runner, env_with_seeds):
        """seed-test1 has an open child, but a resolved seed is not resolved again."""
        self._close("seed-test1", SeedStatus.RESOLVED, "Ruled", "")

        result = cli_runner.invoke(
            main, ["supersede", "seed-test1", "--by", "seed-test2"]
        )

        assert result.exit_code == 0, result.output
        assert _store().get("seed-test1").resolution == "Ruled"

    def test_gate_refusal_writes_neither_file(self, cli_runner, env_with_seeds):
        """seed-test1 has an open child, seed-test1.1."""
        old_path = self._path(env_with_seeds, "seed-test1")
        new_path = self._path(env_with_seeds, "seed-test2")
        old_before, new_before = old_path.read_bytes(), new_path.read_bytes()

        result = cli_runner.invoke(
            main, ["supersede", "seed-test1", "--by", "seed-test2"]
        )

        assert result.exit_code == 1
        assert "seed-test1.1" in result.stderr
        assert "--allow-open" in result.stderr
        assert old_path.read_bytes() == old_before
        assert new_path.read_bytes() == new_before

    def test_allow_open_overrides_the_gate(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(
            main, ["supersede", "seed-test1", "--by", "seed-test2", "--allow-open"]
        )

        assert result.exit_code == 0, result.output
        assert _store().get("seed-test1").status == SeedStatus.RESOLVED
        self._assert_edges("seed-test1", "seed-test2")
        self._check_is_green(cli_runner)

    def test_same_pair_again_is_a_no_op(self, cli_runner, env_with_seeds):
        args = ["supersede", "seed-test2", "--by", "seed-test3"]
        assert cli_runner.invoke(main, args).exit_code == 0
        old_path = self._path(env_with_seeds, "seed-test2")
        new_path = self._path(env_with_seeds, "seed-test3")
        old_before, new_before = old_path.read_bytes(), new_path.read_bytes()

        result = cli_runner.invoke(main, args)

        assert result.exit_code == 0, result.output
        assert "Already superseded: seed-test2 by seed-test3" in result.output
        assert old_path.read_bytes() == old_before
        assert new_path.read_bytes() == new_before

    def test_rerun_resolves_an_old_seed_left_open_by_a_crash(
        self, cli_runner, env_with_seeds
    ):
        """The crash state: edge at both ends, <old> still open."""
        _store().link("seed-test3", "seed-test2", RelationType.SUPERSEDES)
        assert _store().get("seed-test2").status == SeedStatus.EXPLORING

        result = cli_runner.invoke(
            main, ["supersede", "seed-test2", "--by", "seed-test3"]
        )

        assert result.exit_code == 0, result.output
        assert "Already superseded" not in result.output
        old = _store().get("seed-test2")
        assert old.status == SeedStatus.RESOLVED
        assert old.resolution == "Superseded by seed-test3: Test Seed 3"
        self._assert_edges("seed-test2", "seed-test3")
        self._check_is_green(cli_runner)

    def test_rerun_after_a_crash_still_runs_the_gate(self, cli_runner, env_with_seeds):
        """seed-test1 has an open child; the edge exists but the gate still refuses."""
        _store().link("seed-test2", "seed-test1", RelationType.SUPERSEDES)
        path = self._path(env_with_seeds, "seed-test1")
        before = path.read_bytes()

        result = cli_runner.invoke(
            main, ["supersede", "seed-test1", "--by", "seed-test2"]
        )

        assert result.exit_code == 1
        assert path.read_bytes() == before

    def test_rerun_appends_the_line_a_crash_left_out(self, cli_runner, env_with_seeds):
        """Edge at both ends, <old> closed with its own ruling, no SUPERSEDED line."""
        self._close("seed-test2", SeedStatus.RESOLVED, "The original ruling", "Body.")
        _store().link("seed-test3", "seed-test2", RelationType.SUPERSEDES)

        result = cli_runner.invoke(
            main, ["supersede", "seed-test2", "--by", "seed-test3"]
        )

        assert result.exit_code == 0, result.output
        old = _store().get("seed-test2")
        assert old.resolution == "The original ruling"
        today = now_utc().strftime("%Y-%m-%d")
        assert old.body.rstrip("\n") == (
            f"Body.\n\nSUPERSEDED {today} by seed-test3: Test Seed 3"
        )

        again = cli_runner.invoke(
            main, ["supersede", "seed-test2", "--by", "seed-test3"]
        )
        assert "Already superseded" in again.output
        assert _store().get("seed-test2").body == old.body

    def test_a_seed_cannot_supersede_itself(self, cli_runner, env_with_seeds):
        path = self._path(env_with_seeds, "seed-test2")
        before = path.read_bytes()

        result = cli_runner.invoke(
            main, ["supersede", "seed-test2", "--by", "seed-test2"]
        )

        assert result.exit_code == 1
        assert "cannot supersede itself" in result.stderr
        assert path.read_bytes() == before

    @pytest.mark.parametrize(
        ("old_id", "new_id"), [("seed-nope", "seed-test2"), ("seed-test2", "seed-nope")]
    )
    def test_unknown_seed_writes_nothing(
        self, cli_runner, env_with_seeds, old_id, new_id
    ):
        path = self._path(env_with_seeds, "seed-test2")
        before = path.read_bytes()

        result = cli_runner.invoke(main, ["supersede", old_id, "--by", new_id])

        assert result.exit_code == 1
        assert "Error: Seed 'seed-nope' not found." in result.stderr
        assert path.read_bytes() == before

    def test_by_is_required(self, cli_runner, env_with_seeds):
        result = cli_runner.invoke(main, ["supersede", "seed-test2"])
        assert result.exit_code == 2


class TestUpdateContentAndTags:
    """Tests for update --content and --tags flags."""

    def test_update_content(self, cli_runner, env_with_seeds):
        """Verify update --content replaces content."""
        result = cli_runner.invoke(
            main,
            ["update", "seed-test1", "--content", "New content"],
        )
        assert result.exit_code == 0

        store = _store()
        seed = store.get("seed-test1")
        assert seed.body.rstrip("\n") == "New content"

    def test_update_tags(self, cli_runner, env_with_seeds):
        """Verify update --tags replaces tags."""
        result = cli_runner.invoke(
            main,
            ["update", "seed-test1", "--tags", "new,tags"],
        )
        assert result.exit_code == 0

        store = _store()
        seed = store.get("seed-test1")
        assert seed.tags == ["new", "tags"]

    def test_update_clear_tags(self, cli_runner, env_with_seeds):
        """Verify update --tags '' clears tags."""
        result = cli_runner.invoke(
            main,
            ["update", "seed-test1", "--tags", ""],
        )
        assert result.exit_code == 0

        store = _store()
        seed = store.get("seed-test1")
        assert seed.tags == []


class TestAnswerNotFound:
    """Test for answering nonexistent question-seed."""

    def test_answer_nonexistent_question(self, cli_runner, initialized_env):
        """Verify answer fails for nonexistent question-seed."""
        result = cli_runner.invoke(main, ["answer", "seeds-nonexistent", "The answer"])
        assert result.exit_code != 0
        assert "not found" in result.output


class TestQuestionsFiltering:
    """Tests for questions command filtering and empty state."""

    def test_questions_no_open(self, cli_runner, initialized_env):
        """Verify questions shows message when no open questions."""
        result = cli_runner.invoke(main, ["questions"])
        assert result.exit_code == 0
        assert "No open questions" in result.output

    def test_questions_filter_by_seed(self, cli_runner, env_with_seeds):
        """Verify questions --seed filters by seed."""
        store = _store()
        q1 = _record(id="seeds-qs1", title="Q for seed1?", seed_type=SeedType.QUESTION)
        q2 = _record(id="seeds-qs2", title="Q for seed2?", seed_type=SeedType.QUESTION)
        store.create(q1)
        store.create(q2)
        store.link("seeds-qs1", "seed-test1", RelationType.QUESTIONS)
        store.link("seeds-qs2", "seed-test2", RelationType.QUESTIONS)

        result = cli_runner.invoke(main, ["questions", "--seed", "seed-test1"])
        assert result.exit_code == 0
        assert "seeds-qs1" in result.output
        assert "seeds-qs2" not in result.output


class TestLinkNotFound:
    """Test for linking to nonexistent seed."""

    def test_link_nonexistent_related(self, cli_runner, env_with_seeds):
        """Verify link fails when related seed doesn't exist."""
        result = cli_runner.invoke(
            main,
            ["link", "seed-test1", "--relates-to", "nonexistent"],
        )
        assert result.exit_code != 0
        assert "not found" in result.output

    def test_link_nonexistent_source(self, cli_runner, initialized_env):
        """Verify link fails when source seed doesn't exist."""
        result = cli_runner.invoke(
            main,
            ["link", "nonexistent", "--relates-to", "also-nonexistent"],
        )
        assert result.exit_code != 0
        assert "not found" in result.output


class TestTreeAdvanced:
    """Tests for tree with parent chains, grandchildren, and related seeds."""

    def test_tree_shows_parent_chain(self, cli_runner, env_with_seeds):
        """Verify tree shows ancestor chain for child seeds."""
        result = cli_runner.invoke(main, ["tree", "seed-test1.1"])
        assert result.exit_code == 0
        assert "Ancestors:" in result.output
        assert "seed-test1" in result.output

    def test_tree_shows_grandchildren(self, cli_runner, initialized_env):
        """Verify tree shows grandchildren."""
        store = _store()
        store.create(_record(id="seed-p", title="Parent"))
        store.create(_record(id="seed-p.1", title="Child"))
        store.create(_record(id="seed-p.1.1", title="Grandchild"))

        result = cli_runner.invoke(main, ["tree", "seed-p"])
        assert result.exit_code == 0
        assert "Children:" in result.output
        assert "seed-p.1" in result.output
        assert "seed-p.1.1" in result.output

    def test_tree_shows_related(self, cli_runner, initialized_env):
        """Verify tree shows related seeds via relationships."""
        store = _store()
        store.create(_record(id="seed-x", title="Main"))
        store.create(_record(id="seed-y", title="Related"))
        store.link("seed-x", "seed-y", RelationType.RELATES_TO)

        result = cli_runner.invoke(main, ["tree", "seed-x"])
        assert result.exit_code == 0
        assert "Related:" in result.output
        assert "seed-y" in result.output

    def test_tree_shows_missing_related(self, cli_runner, initialized_env):
        """Verify tree handles missing related seeds gracefully."""
        store = _store()
        store.create(_record(id="seed-x", title="Main"))
        store.create(_record(id="seed-gone", title="Will be deleted"))
        store.link("seed-x", "seed-gone", RelationType.RELATES_TO)
        # Delete the target's file but leave the edge in seed-x naming it. The
        # foreign key SQLite used to enforce is a file-existence test now, so
        # this is exactly the state `seeds check` reports and `tree` must
        # survive.
        store.path_for("seed-gone").unlink()

        result = cli_runner.invoke(main, ["tree", "seed-x"])
        assert result.exit_code == 0
        assert "seed-gone" in result.output
        assert "(not found)" in result.output


class TestDoctorCommand:
    """Tests for 'seeds doctor' command.

    Every JSONL/DB comparison this class used to hold is gone with the second
    store that made it possible: whether the two agreed, whether an import
    would refuse a record, whether the file held a body the database had never
    seen. There is one store now, so those checks could only ever pass, and a
    check that cannot fail is the "green while broken" shape they were written
    to prevent. What doctor still answers is below; the files themselves are
    `seeds check`'s job, and doctor says so.
    """

    def test_doctor_passes_on_healthy_install(self, cli_runner, env_with_seeds):
        """Verify doctor passes on a healthy installation."""
        result = cli_runner.invoke(main, ["doctor"])
        assert result.exit_code == 0
        assert "Seed files at" in result.output
        assert "passed" in result.output

    def test_doctor_reports_no_sync_state(self, cli_runner, env_with_seeds):
        """The two-store section is gone, not silently passing.

        Its replacement points at the command that actually verifies the
        files, rather than reporting a comparison that no longer has two
        things to compare.
        """
        result = cli_runner.invoke(main, ["doctor"])
        assert result.exit_code == 0
        assert "JSONL" not in result.output
        assert "seeds check" in result.output

    def test_doctor_fails_on_an_edge_naming_a_missing_seed(
        self, cli_runner, env_with_seeds
    ):
        """The foreign key SQLite enforced is a file-existence test now.

        Deleting a linked seed's file leaves the other end's edge pointing at
        nothing. Nothing structural catches that any more, so doctor has to
        ask -- and it must fail, not warn: an edge to a seed that is not there
        cannot be rendered and cannot be right.
        """
        store = _store()
        store.link("seed-test1", "seed-test2", RelationType.RELATES_TO)
        store.path_for("seed-test2").unlink()

        result = cli_runner.invoke(main, ["doctor"])

        assert result.exit_code == 1
        assert "seed-test1 -> seed-test2" in result.output

    def test_doctor_fails_and_names_the_file_when_a_seed_will_not_read(
        self, cli_runner, env_with_seeds
    ):
        """A strict read refuses the corpus on one bad file, so doctor must
        say WHICH file rather than dying with a traceback."""
        store = _store()
        store.path_for("seed-test2").write_text("not a seed file\n")

        result = cli_runner.invoke(main, ["doctor"])

        assert result.exit_code == 1
        assert "seed-test2.md" in result.output
        assert "seeds check" in result.output

    def test_doctor_warns_on_nonstandard_types_without_failing(
        self, cli_runner, env_with_seeds
    ):
        """A non-standard type is legal, so it warns and does not fail.

        With the vocabulary open (bead seeds-0lb) this is the only thing that
        surfaces a typo, so it is load-bearing rather than cosmetic.
        """
        store = _store()
        store.create(_record(id="seed-typo", title="Typo", seed_type="ideea"))

        result = cli_runner.invoke(main, ["doctor"])
        assert result.exit_code == 0
        assert "ideea (1)" in result.output
        assert "seeds retype" in result.output

    def test_doctor_shows_warnings_count(self, cli_runner, initialized_env):
        """Verify doctor shows warning count when there are issues."""
        result = cli_runner.invoke(main, ["doctor"])
        assert result.exit_code == 0
        # No open seeds = warning
        assert "warning" in result.output

    def test_doctor_shows_open_questions(self, cli_runner, env_with_seeds):
        """Verify doctor reports open question-seeds."""
        store = _store()
        store.create(
            _record(
                id="seeds-qdoc",
                title="Doctor question?",
                seed_type=SeedType.QUESTION,
            )
        )
        store.link("seeds-qdoc", "seed-test1", RelationType.QUESTIONS)

        result = cli_runner.invoke(main, ["doctor"])
        assert result.exit_code == 0
        assert "open question" in result.output

    def test_doctor_reports_configured_prefix(self, cli_runner, initialized_env):
        """Doctor surfaces the configured project prefix."""
        result = cli_runner.invoke(main, ["doctor"])
        assert result.exit_code == 0
        assert "Project:" in result.output
        assert "Prefix configured: 'seeds'" in result.output

    def test_doctor_nudges_when_default_prefix_mismatches_dir(self, cli_runner):
        """When prefix=default but dir name differs, doctor warns with a hint."""
        with tempfile.TemporaryDirectory() as parent:
            project = Path(parent) / "shiny-project"
            project.mkdir()
            original_cwd = os.getcwd()
            os.chdir(project)
            try:
                store = _store()
                store.files_dir.mkdir(parents=True, exist_ok=True)
                store.set_prefix("seeds")  # explicit default

                result = cli_runner.invoke(main, ["doctor"])
                assert result.exit_code == 0
                assert "shiny-project" in result.output
                assert "rename-prefix" in result.output
            finally:
                os.chdir(original_cwd)

    def test_doctor_warns_when_prefix_unconfigured(self, cli_runner):
        """Doctor warns when config.yaml records no prefix.

        A store can reach this state -- a converted repo whose legacy database
        never had one, or a hand-made .seeds/seeds/ -- and the fallback is
        silent, so doctor is what surfaces it.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            original_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                _store().files_dir.mkdir(parents=True, exist_ok=True)

                result = cli_runner.invoke(main, ["doctor"])
                assert result.exit_code == 0
                assert "fallback" in result.output.lower() or (
                    "rename-prefix" in result.output
                )
            finally:
                os.chdir(original_cwd)


# What `claude plugin list --json` prints with the seeds plugin at user scope.
INSTALLED_AT_USER_SCOPE = json.dumps(
    [
        {
            "id": "seeds@seeds-marketplace",
            "version": "0.0.1",
            "scope": "user",
            "enabled": True,
        }
    ]
)


class TestSkillsInstall:
    """Tests for 'seeds skills install' (Claude Code plugin installer)."""

    @staticmethod
    def _completed(stdout: str = "") -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")

    @staticmethod
    def _argvs(mock_run):
        """The `claude ...` argv list passed to each subprocess.run call."""
        return [c.args[0] for c in mock_run.call_args_list]

    def test_fresh_install_then_enables(self, cli_runner):
        """A not-yet-installed plugin is installed and then explicitly enabled.

        Enabling is the whole point: install alone can leave the plugin disabled,
        which silently drops every seeds:* skill from new sessions.
        """
        with (
            patch("seeds.claude_plugin.claude_path", return_value="/usr/bin/claude"),
            patch(
                "subprocess.run", return_value=self._completed(stdout="[]")
            ) as mock_run,
        ):
            result = cli_runner.invoke(main, ["skills", "install"])

        assert result.exit_code == 0, result.output
        argvs = self._argvs(mock_run)
        assert [
            "claude",
            "plugin",
            "install",
            "seeds@seeds-marketplace",
            "--scope",
            "user",
        ] in argvs
        assert [
            "claude",
            "plugin",
            "enable",
            "seeds@seeds-marketplace",
            "--scope",
            "user",
        ] in argvs
        assert "enabled" in result.output

    def test_already_installed_updates_then_enables(self, cli_runner):
        """When already present, the command updates (not re-installs) and enables."""
        with (
            patch("seeds.claude_plugin.claude_path", return_value="/usr/bin/claude"),
            patch(
                "subprocess.run",
                return_value=self._completed(stdout=INSTALLED_AT_USER_SCOPE),
            ) as mock_run,
        ):
            result = cli_runner.invoke(main, ["skills", "install"])

        assert result.exit_code == 0, result.output
        argvs = self._argvs(mock_run)
        assert [
            "claude",
            "plugin",
            "update",
            "seeds@seeds-marketplace",
            "--scope",
            "user",
        ] in argvs
        # Update path must NOT uninstall.
        assert not any(a[:3] == ["claude", "plugin", "uninstall"] for a in argvs)
        assert [
            "claude",
            "plugin",
            "enable",
            "seeds@seeds-marketplace",
            "--scope",
            "user",
        ] in argvs

    def test_reinstall_refreshes_marketplace_and_replaces_before_enabling(
        self, cli_runner
    ):
        """--reinstall refreshes the source and replaces the stale copy."""
        with (
            patch("seeds.claude_plugin.claude_path", return_value="/usr/bin/claude"),
            patch(
                "subprocess.run",
                return_value=self._completed(stdout=INSTALLED_AT_USER_SCOPE),
            ) as mock_run,
        ):
            result = cli_runner.invoke(main, ["skills", "install", "--reinstall"])

        assert result.exit_code == 0, result.output
        argvs = self._argvs(mock_run)
        assert [
            "claude",
            "plugin",
            "marketplace",
            "update",
            "seeds-marketplace",
        ] in argvs
        # Stale copy is uninstalled, then a fresh copy installed, then enabled —
        # in that order.
        order = {
            a[2]: i
            for i, a in enumerate(argvs)
            if a[1] == "plugin" and a[2] in ("uninstall", "install", "enable")
        }
        assert order["uninstall"] < order["install"] < order["enable"]

    def test_aborts_without_claude_cli(self, cli_runner):
        """The command fails cleanly when the `claude` CLI is not installed."""
        with patch("seeds.claude_plugin.claude_path", return_value=None):
            result = cli_runner.invoke(main, ["skills", "install"])

        assert result.exit_code != 0
        assert "claude" in result.output.lower()

    def test_upgrade_is_an_alias_for_reinstall(self, cli_runner):
        """--upgrade behaves identically to --reinstall."""
        with (
            patch("seeds.claude_plugin.claude_path", return_value="/usr/bin/claude"),
            patch(
                "subprocess.run",
                return_value=self._completed(stdout=INSTALLED_AT_USER_SCOPE),
            ) as mock_run,
        ):
            result = cli_runner.invoke(main, ["skills", "install", "--upgrade"])

        assert result.exit_code == 0, result.output
        argvs = self._argvs(mock_run)
        assert [
            "claude",
            "plugin",
            "marketplace",
            "update",
            "seeds-marketplace",
        ] in argvs
        assert any(a[:3] == ["claude", "plugin", "uninstall"] for a in argvs)


class TestNormalizeRefusesToMixAReformatIn:
    """Ruled 2026-09-10 after three sessions each nearly swept somebody's
    uncommitted seed into a commit labelled "reformat, not an edit"."""

    def test_it_refuses_when_the_store_is_dirty(self, cli_runner, tmp_path):
        repo = tmp_path / "repo"
        (repo / ".seeds" / "seeds").mkdir(parents=True)
        git_init(repo)
        original = os.getcwd()
        os.chdir(repo)
        try:
            assert cli_runner.invoke(main, ["init", "--prefix", "t"]).exit_code == 0
            cli_runner.invoke(main, ["jot", "A thought"])
            result = cli_runner.invoke(main, ["normalize"])
            assert result.exit_code != 0
            assert "uncommitted changes" in result.output
            assert "reformat has to land on its own" in result.output
        finally:
            os.chdir(original)

    def test_a_dry_run_is_allowed_on_a_dirty_store(self, cli_runner, tmp_path):
        """It writes nothing, so there is nothing to mix in."""
        repo = tmp_path / "repo"
        (repo / ".seeds" / "seeds").mkdir(parents=True)
        git_init(repo)
        original = os.getcwd()
        os.chdir(repo)
        try:
            cli_runner.invoke(main, ["init", "--prefix", "t"])
            cli_runner.invoke(main, ["jot", "A thought"])
            result = cli_runner.invoke(main, ["normalize", "--dry-run"])
            assert result.exit_code == 0
        finally:
            os.chdir(original)


class TestAppendCanComeFromStdin:
    """The route that was missing, and the one agents actually need.

    `seeds create --content-file` existed; `--append` took TEXT only, so the
    only way to add several hundred words was argv or `cat >>` straight into
    the file — and that second one bypasses the writer, so the body is never
    formatted. Measured on a real store: the only four files wanting a reformat
    were the four seeds written that day by exactly that route.
    """

    def test_appending_from_stdin_leaves_the_store_canonical(
        self, cli_runner, initialized_env
    ):
        created = cli_runner.invoke(main, ["create", "-t", "A seed", "-c", "first"])
        assert created.exit_code == 0
        seed_id = created.output.split("Created seed: ")[1].split()[0]

        appended = cli_runner.invoke(
            main,
            ["update", seed_id, "--append", "-"],
            input="more text\n\n- a bullet\n- another\n",
        )
        assert appended.exit_code == 0

        body = cli_runner.invoke(main, ["show", seed_id]).output
        assert "more text" in body
        assert "a bullet" in body
        # The point: it went through the writer, so it is already formatted.
        assert cli_runner.invoke(main, ["normalize", "--dry-run"]).output.startswith(
            "1 seed file(s), 0 would be rewritten."
        )


class TestAnUnreadableFileIsAMessageNotATraceback:
    """Reads are strict (§7) and that does not change. What changed is that
    "fails loudly" no longer means a Python traceback: `list`, `ready`, `show`,
    `tree` and `winnow` all died that way on one malformed seed, naming the
    file and nothing else useful. Found by home-manager-main on a store where
    an edit had left `relationships: []` behind."""

    def _broken_store(self, tmp_path):
        seeds_dir = tmp_path / ".seeds"
        (seeds_dir / "seeds").mkdir(parents=True)
        (seeds_dir / "config.yaml").write_text("prefix: t\n", encoding="utf-8")
        (seeds_dir / "seeds" / "t-a1b2.md").write_text(
            "---\nid: t-a1b2\ntitle: x\nstatus: captured\ntype: idea\n"
            "created_at: 2026-01-01T00:00:00+00:00\n"
            "updated_at: 2026-01-01T00:00:00+00:00\n"
            "relationships: []\n---\n\nbody\n",
            encoding="utf-8",
        )
        return seeds_dir

    @pytest.mark.parametrize(
        "argv",
        [["list"], ["ready"], ["winnow"], ["show", "t-a1b2"], ["tree", "t-a1b2"]],
    )
    def test_it_names_the_file_and_points_at_check(self, cli_runner, tmp_path, argv):
        self._broken_store(tmp_path)
        original = os.getcwd()
        os.chdir(tmp_path)
        try:
            result = cli_runner.invoke(main, argv)
        finally:
            os.chdir(original)
        assert result.exit_code != 0
        assert not isinstance(result.exception, SeedFileError)
        assert "t-a1b2.md" in result.output
        assert "seeds check" in result.output


class TestAMultiLineBodyCannotComeThroughArgv:
    """The most common way deliberation is corrupted, and it is silent.

    A shell substitutes backticks and $expansions in a double-quoted word
    BEFORE seeds runs, so a body quoting a command is replaced by that
    command's output and seeds cannot tell. Six incidents in three months on
    the corpus this was written against, two of them silent content loss found
    later; 44% of its 1,904 bodies contain a backtick.
    """

    def test_create_refuses_it_and_names_the_safe_routes(
        self, cli_runner, initialized_env
    ):
        result = cli_runner.invoke(
            main, ["create", "-t", "T", "--content", "line one\nline two"]
        )
        assert result.exit_code == 1
        assert "spans lines" in result.output
        assert "--content-file" in result.output
        assert "--content -" in result.output
        assert "<<'EOF'" in result.output

    def test_update_refuses_it_too(self, cli_runner, initialized_env):
        created = cli_runner.invoke(main, ["create", "-t", "T", "-c", "one line"])
        seed_id = created.output.split("Created seed: ")[1].split()[0]
        result = cli_runner.invoke(
            main, ["update", seed_id, "--content", "a\nb", "--replace"]
        )
        assert result.exit_code == 1
        assert "spans lines" in result.output

    def test_a_single_line_body_is_still_accepted(self, cli_runner, initialized_env):
        """One short shell word an author can see. Refusing it would make
        quick capture unusable and buy nothing."""
        result = cli_runner.invoke(main, ["create", "-t", "T", "-c", "one line"])
        assert result.exit_code == 0

    def test_the_safe_routes_still_take_a_multi_line_body(
        self, cli_runner, initialized_env, tmp_path
    ):
        body = "line one\n\n- and a list\n- of things\n"
        path = tmp_path / "body.md"
        path.write_text(body)
        from_file = cli_runner.invoke(
            main, ["create", "-t", "F", "--content-file", str(path)]
        )
        assert from_file.exit_code == 0
        from_stdin = cli_runner.invoke(
            main, ["create", "-t", "S", "--content", "-"], input=body
        )
        assert from_stdin.exit_code == 0


class TestSearchCommand:
    def test_dash_i_is_accepted_and_search_stays_case_insensitive(
        self, cli_runner, initialized_env
    ):
        """Agents type `seeds search -i` from grep habit. Titan transcripts
        held 68 such calls, and every one failed with a usage error before
        the flag existed (measured 2026-11-05)."""
        created = cli_runner.invoke(main, ["create", "-t", "Deliberation capture"])
        seed_id = _extract_created_id(created.output)

        for args in (["-i", "DELIBERATION"], ["--ignore-case", "deliberation"]):
            result = cli_runner.invoke(main, ["search", *args])
            assert result.exit_code == 0, result.output
            assert seed_id in result.output


class TestNotFoundHints:
    """An unknown seed ID gets a hint after the error line. Bead seeds-ptxi.

    Three checks, first match wins: the ID is a bead; a fixed correction of
    its form names a seed that exists; its prefix is not this store's.
    """

    @pytest.fixture
    def env(self, initialized_env):
        store = Store(initialized_env / SEEDS_DIR)
        for seed_id in ("seeds-176", "seeds-60", "seeds-11", "seeds-11.1"):
            store.create(new_record(seed_id, f"Seed {seed_id}"))
        return initialized_env

    def _refusal(self, cli_runner, args, missing, noun="Seed"):
        result = cli_runner.invoke(main, args)
        assert result.exit_code == 1, result.output
        assert "Traceback" not in result.output
        lines = result.stderr.splitlines()
        assert lines[0] == f"Error: {noun} '{missing}' not found."
        return lines[1:]

    def test_bead_id_names_bd_show(self, cli_runner, env, tmp_path, monkeypatch):
        make_beads_workspace(env / SEEDS_DIR)
        log = install_fake_bd(
            tmp_path, monkeypatch, stdout=json.dumps([{"id": "seeds-ab1"}])
        )
        hint = self._refusal(cli_runner, ["show", "seeds-ab1"], "seeds-ab1")
        assert len(hint) == 1
        assert "is a bead, not a seed" in hint[0]
        assert "bd show seeds-ab1" in hint[0]
        assert any("show seeds-ab1 --json" in line for line in call_lines(log))

    def test_no_bd_on_path_gives_no_bead_hint(
        self, cli_runner, env, tmp_path, monkeypatch
    ):
        make_beads_workspace(env / SEEDS_DIR)
        hide_bd(monkeypatch, tmp_path)
        hint = self._refusal(cli_runner, ["show", "seeds-ab1"], "seeds-ab1")
        assert hint == []

    def test_bd_says_no_such_bead_falls_through(
        self, cli_runner, env, tmp_path, monkeypatch
    ):
        make_beads_workspace(env / SEEDS_DIR)
        install_fake_bd(
            tmp_path, monkeypatch, stdout=json.dumps({"error": "no issues found"})
        )
        hint = self._refusal(cli_runner, ["show", "176"], "176")
        assert hint == ["Hint: did you mean 'seeds-176'? That seed exists."]

    @pytest.mark.parametrize(
        ("given", "suggested"),
        [
            ("176", "seeds-176"),
            ("11.1", "seeds-11.1"),
            ("seeds~176", "seeds-176"),
            ("seeds-060", "seeds-60"),
            ("060", "seeds-60"),
            ("seeds-011.01", "seeds-11.1"),
        ],
    )
    def test_wrong_form_suggests_existing_seed(self, cli_runner, env, given, suggested):
        hint = self._refusal(cli_runner, ["show", given], given)
        assert hint == [f"Hint: did you mean '{suggested}'? That seed exists."]

    @pytest.mark.parametrize("given", ["177", "seeds~177", "seeds-061"])
    def test_correction_naming_no_seed_suggests_nothing(self, cli_runner, env, given):
        hint = self._refusal(cli_runner, ["show", given], given)
        assert hint == []

    def test_other_prefix_names_store_prefix(self, cli_runner, env):
        hint = self._refusal(cli_runner, ["show", "q-abc"], "q-abc")
        assert len(hint) == 1
        assert "prefix 'seeds'" in hint[0]
        assert "not 'q'" in hint[0]

    def test_resolve_shows_hint(self, cli_runner, env):
        hint = self._refusal(cli_runner, ["resolve", "176"], "176")
        assert hint == ["Hint: did you mean 'seeds-176'? That seed exists."]

    def test_link_source_shows_hint(self, cli_runner, env):
        hint = self._refusal(
            cli_runner, ["link", "176", "--relates-to", "seeds-60"], "176"
        )
        assert hint == ["Hint: did you mean 'seeds-176'? That seed exists."]

    def test_link_target_shows_hint(self, cli_runner, env):
        hint = self._refusal(
            cli_runner, ["link", "seeds-60", "--relates-to", "176"], "176"
        )
        assert hint == ["Hint: did you mean 'seeds-176'? That seed exists."]

    def test_create_parent_shows_hint(self, cli_runner, env):
        hint = self._refusal(
            cli_runner,
            ["create", "-t", "Child", "--parent", "176"],
            "176",
            noun="Parent seed",
        )
        assert hint == ["Hint: did you mean 'seeds-176'? That seed exists."]

    @pytest.mark.parametrize("command", ["history", "tree"])
    def test_other_readers_show_hint(self, cli_runner, env, command):
        hint = self._refusal(cli_runner, [command, "176"], "176")
        assert hint == ["Hint: did you mean 'seeds-176'? That seed exists."]

    def test_ask_shows_hint(self, cli_runner, env):
        hint = self._refusal(cli_runner, ["ask", "Why?", "--seed", "176"], "176")
        assert hint == ["Hint: did you mean 'seeds-176'? That seed exists."]

    def test_answer_shows_hint(self, cli_runner, env):
        """A question is a seed, so a question ID gets the same hints."""
        hint = self._refusal(
            cli_runner, ["answer", "176", "Because."], "176", noun="Question"
        )
        assert hint == ["Hint: did you mean 'seeds-176'? That seed exists."]

    def test_questions_for_an_unknown_seed_is_refused(self, cli_runner, env):
        """It printed "No open questions." and exited 0, which reads as an
        answer about a seed that does not exist."""
        hint = self._refusal(cli_runner, ["questions", "--seed", "176"], "176")
        assert hint == ["Hint: did you mean 'seeds-176'? That seed exists."]

    def test_questions_for_a_known_seed_without_questions_still_succeeds(
        self, cli_runner, env
    ):
        result = cli_runner.invoke(main, ["questions", "--seed", "seeds-176"])
        assert result.exit_code == 0, result.output
        assert "No open questions." in result.output
