"""The Conformance section of ``seeds doctor`` (bead seeds-tgh2).

Each pile names the seeds a store must change to match the 0.8.0 model, and
the command that reviews or fixes them. It reports only: no pile writes, no
pile suggests ``seeds resolve``, and the section does not change the exit
status.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from click.testing import CliRunner

from seeds.cli import main
from seeds.conformance import CONFORMANCE_CAP, Pile, conformance_piles
from seeds.gate import ruled_lines, unseen_open_question_headings
from seeds.migrate import TRELLIS_RESOLUTION_PREFIX
from seeds.models import RelationType, SeedMark, SeedStatus, SeedType
from seeds.store import new_record

QUESTION = SeedType.QUESTION.value
TERMINAL = (SeedStatus.RESOLVED, SeedStatus.ABANDONED)


def add(store, seed_id, title="A title", **kwargs):
    status = kwargs.pop("status", SeedStatus.CAPTURED)
    resolution = kwargs.pop("resolution", "")
    tags = kwargs.pop("tags", [])
    marks = kwargs.pop("marks", [])
    age = kwargs.pop("age_days", 0)
    record = new_record(seed_id, title, **kwargs)
    record.status = status
    record.resolution = resolution
    record.tags = tags
    record.marks = marks
    if age:
        record.created_at -= timedelta(days=age)
        record.updated_at = record.created_at
    if status in TERMINAL:
        record.resolved_at = record.updated_at
    store.create(record)
    return record


def asks(store, question_id, seed_id):
    store.link(question_id, seed_id, RelationType.QUESTIONS)


def piles(store) -> dict[str, Pile]:
    return {pile.title: pile for pile in conformance_piles(store)}


def ids(store, word: str) -> list[str]:
    """The seed ids of the one pile whose title contains ``word``."""
    matches = [p for title, p in piles(store).items() if word in title]
    assert len(matches) == 1, word
    return [item.seed_id for item in matches[0].items]


# --- The gate helpers the piles read ----------------------------------------


class TestGateHelpers:
    def test_ruled_lines_are_dated_and_outside_fences(self):
        body = (
            "RULED 2026-12-02: yes\n"
            "RULED without a date\n"
            "```\n"
            "RULED 2026-12-01: quoted\n"
            "```\n"
            "## RULED 2026-12-03 (Ryan): also\n"
        )
        assert ruled_lines(body) == [1, 6]

    @pytest.mark.parametrize(
        "heading",
        [
            "## Not ruled",
            "### open question: attribution",
            "## Still open",
            "# Unresolved items",
            "## Open Questions for Ryan",
        ],
    )
    def test_a_variant_heading_is_reported(self, heading):
        assert unseen_open_question_headings(f"x\n{heading}\n- q?\n") == [(2, heading)]

    @pytest.mark.parametrize(
        "line", ["## Open questions", "### open question", "not ruled at all"]
    )
    def test_the_gate_form_and_plain_text_are_not_reported(self, line):
        assert unseen_open_question_headings(f"{line}\n- q?\n") == []

    def test_a_heading_inside_a_fence_is_not_reported(self):
        assert unseen_open_question_headings("```\n## Still open\n```\n") == []


# --- Each pile --------------------------------------------------------------


class TestPiles:
    def test_terminal_seeds_the_gate_would_block(self, store):
        add(store, "seeds-a1", status=SeedStatus.RESOLVED)
        add(store, "seeds-a1.1")  # an open child
        add(store, "seeds-a2", status=SeedStatus.RESOLVED)
        add(store, "seeds-a2.1", status=SeedStatus.DEFERRED)  # does not block
        add(
            store,
            "seeds-a3",
            status=SeedStatus.ABANDONED,
            body="## Open questions\n- q?\n",
        )
        add(store, "seeds-a4")
        add(store, "seeds-a4.1")  # open parent: not this pile
        assert ids(store, "Terminal") == ["seeds-a1", "seeds-a3"]

    def test_question_seeds_attached_to_no_seed(self, store):
        add(store, "seeds-a1")
        add(store, "seeds-q1", seed_type=QUESTION)
        add(store, "seeds-q2", seed_type=QUESTION)
        asks(store, "seeds-q2", "seeds-a1")
        add(store, "seeds-a1.1", seed_type=QUESTION)  # dotted parent
        add(store, "seeds-q3", seed_type=QUESTION, status=SeedStatus.DEFERRED)
        add(store, "seeds-q4", seed_type=QUESTION, status=SeedStatus.RESOLVED)
        assert ids(store, "attached to no seed") == ["seeds-q1", "seeds-q3"]

    def test_stale_questions_are_every_blocking_question_oldest_first(self, store):
        add(store, "seeds-a1")
        add(store, "seeds-a2")
        add(store, "seeds-done", status=SeedStatus.RESOLVED)
        add(store, "seeds-q1", seed_type=QUESTION, age_days=10)
        add(store, "seeds-q2", seed_type=QUESTION, age_days=200)
        add(store, "seeds-q3", seed_type=QUESTION, status=SeedStatus.DEFERRED)
        add(store, "seeds-q4", seed_type=QUESTION, age_days=50)
        add(store, "seeds-a1.1", seed_type=QUESTION, age_days=100)
        asks(store, "seeds-q1", "seeds-a1")
        asks(store, "seeds-q2", "seeds-a2")
        asks(store, "seeds-q3", "seeds-a1")  # deferred: does not block
        asks(store, "seeds-q4", "seeds-done")  # terminal parent
        # Linking re-stamps the question seed, so age it again afterwards.
        for seed_id in ("seeds-q1", "seeds-q2"):
            record = store.get(seed_id)
            record.updated_at = record.created_at
            store.save(record, touch=False)

        pile = next(p for p in conformance_piles(store) if "block an open" in p.title)
        assert [i.seed_id for i in pile.items] == [
            "seeds-q2",
            "seeds-a1.1",
            "seeds-q1",
        ]
        assert pile.items[0].detail == "200d unchanged, blocks seeds-a2"
        assert pile.summary == "2 open parents; median 100 days unchanged"

    def test_exploring_seeds(self, store):
        add(store, "seeds-a1", status=SeedStatus.EXPLORING)
        add(store, "seeds-a2")
        assert ids(store, "exploring") == ["seeds-a1"]

    def test_trellis_tags_moved_and_left(self, store):
        resolution = f"{TRELLIS_RESOLUTION_PREFIX} CLAUDE.md on 2026-09-13: P."
        add(
            store,
            "seeds-t1",
            status=SeedStatus.RESOLVED,
            resolution=resolution,
            tags=["trellis"],
        )
        add(
            store,
            "seeds-t2",
            status=SeedStatus.RESOLVED,
            resolution=resolution,
            marks=[SeedMark.TRELLIS],
        )
        add(store, "seeds-t3", tags=["trellis"])
        assert ids(store, "instead of the mark") == ["seeds-t1"]
        assert ids(store, "left as a tag") == ["seeds-t3"]

    def test_open_seeds_with_a_ruling(self, store):
        add(store, "seeds-a1", body="RULED 2026-12-02 (Ryan): do it.\n")
        add(store, "seeds-a2", body="```\nRULED 2026-12-02: quoted\n```\n")
        add(
            store,
            "seeds-a3",
            status=SeedStatus.RESOLVED,
            body="RULED 2026-12-02: done.\n",
        )
        assert ids(store, "holds a ruling") == ["seeds-a1"]

    def test_variant_headings_one_item_per_seed(self, store):
        add(store, "seeds-a1", body="## Not ruled\n- a?\n\n## Still open\n- b?\n")
        add(store, "seeds-a2", body="## Open questions\n- a?\n")
        add(
            store,
            "seeds-a3",
            status=SeedStatus.RESOLVED,
            body="## Still open\n- a?\n",
        )
        pile = next(p for p in conformance_piles(store) if "cannot see" in p.title)
        assert [i.seed_id for i in pile.items] == ["seeds-a1"]
        assert pile.items[0].detail == "line 1: ## Not ruled (+1 more)"

    def test_variant_headings_advice_does_not_say_rename(self, store):
        # The match also catches analysis sections such as "## Analysis
        # (agent, not ruled)", so the advice asks for a look, not a rename
        # (seeds-tl6z).
        add(store, "seeds-a1", body="## Analysis (agent, not ruled)\nText.\n")
        pile = next(p for p in conformance_piles(store) if "cannot see" in p.title)
        assert [i.seed_id for i in pile.items] == ["seeds-a1"]
        assert "may hold open questions" in pile.title
        assert "rename" not in pile.command
        assert "Leave analysis and option sections" in pile.command

    def test_no_pile_suggests_resolve(self, store):
        for pile in conformance_piles(store):
            assert "seeds resolve" not in pile.command


# --- The doctor section -----------------------------------------------------


class TestDoctorSection:
    def run(self, store, monkeypatch, *args):
        monkeypatch.chdir(store.seeds_dir.parent)
        return CliRunner().invoke(main, ["doctor", *args])

    def test_counts_show_for_every_pile_and_the_exit_status_is_unchanged(
        self, store, monkeypatch
    ):
        add(store, "seeds-a1", status=SeedStatus.EXPLORING)
        before = {p: p.read_bytes() for p in store.files_dir.iterdir()}
        result = self.run(store, monkeypatch)
        assert result.exit_code == 0, result.output
        assert "Conformance (0.8.0 model; reports only, changes nothing):" in (
            result.output
        )
        assert "• Seeds with the retired status exploring: 1" in result.output
        assert "      seeds-a1  A title" in result.output
        assert "      → seeds migrate" in result.output
        assert "✓ Open seeds whose body holds a ruling: 0" in result.output
        assert "seeds resolve" not in result.output
        # It reports only: every file is byte-identical afterwards.
        assert {p: p.read_bytes() for p in store.files_dir.iterdir()} == before

    def test_the_section_adds_nothing_to_the_totals(self, store, monkeypatch):
        add(store, "seeds-a1")
        plain = self.run(store, monkeypatch).output.splitlines()[-1]
        add(store, "seeds-a2", status=SeedStatus.EXPLORING)
        add(store, "seeds-a3", body="RULED 2026-12-02: yes.\n")
        assert self.run(store, monkeypatch).output.splitlines()[-1] == plain

    def test_a_long_pile_is_capped_and_all_ids_lists_every_one(
        self, store, monkeypatch
    ):
        total = CONFORMANCE_CAP + 3
        for index in range(total):
            add(store, f"seeds-e{index:02d}", status=SeedStatus.EXPLORING)

        capped = self.run(store, monkeypatch).output
        assert f"exploring: {total}" in capped
        assert "seeds-e09" in capped
        assert "seeds-e10" not in capped
        assert "... and 3 more (seeds doctor --all-ids lists every one)" in capped

        full = self.run(store, monkeypatch, "--all-ids").output
        assert "seeds-e12" in full
        assert "more (seeds doctor --all-ids" not in full
