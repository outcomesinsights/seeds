"""The resolve gate's rules (bead seeds-29ml): children, question seeds, body lists."""

from __future__ import annotations

import pytest

from seeds.gate import (
    BODY_LIST,
    CHILD,
    QUESTION,
    body_list_blockers,
    refusal_lines,
    resolution_blockers,
)
from seeds.models import RelationType, SeedStatus, SeedType
from seeds.store import new_record


def add(store, seed_id, title="A title", **kwargs):
    record = new_record(seed_id, title, **kwargs)
    if record.status in (SeedStatus.RESOLVED, SeedStatus.ABANDONED):
        record.resolved_at = record.updated_at
    store.create(record)
    return record


# --- Body open-questions lists ----------------------------------------------


class TestBodyLists:
    def test_an_unanswered_list_blocks_and_names_its_heading_line(self):
        body = "Intro.\n\n## Open questions\n\n- Which name?\n- Which flag?\n"
        [blocker] = body_list_blockers(body)
        assert blocker.kind == BODY_LIST
        assert blocker.line == 3
        assert blocker.heading == "## Open questions"

    @pytest.mark.parametrize(
        "heading",
        ["# Open question", "### OPEN QUESTIONS", "###### open questions  "],
    )
    def test_the_heading_matches_any_level_and_case(self, heading):
        assert body_list_blockers(f"{heading}\n- q?\n")

    @pytest.mark.parametrize(
        "heading",
        [
            "## Open questions resolved (2026-08-10)",
            "### Open questions, closed",
            "Open questions",
            "####### Open questions",
        ],
    )
    def test_other_headings_do_not_start_a_list(self, heading):
        assert body_list_blockers(f"{heading}\n- q?\n") == []

    @pytest.mark.parametrize("item", ["- q?", "* q?", "1. q?", "12. q?", "  - q?"])
    def test_each_list_item_form_counts(self, item):
        assert body_list_blockers(f"## Open questions\n{item}\n")

    def test_an_empty_list_does_not_block(self):
        assert body_list_blockers("## Open questions\n\nNone right now.\n") == []

    @pytest.mark.parametrize(
        "ruled",
        [
            "## RULED 2026-12-02 (Ryan): use the body.",
            "RULED 2026-12-02 (Ryan, verbatim): yes.",
            "## RULED, Ryan 2026-11-03 (relayed): yes.",
            "## RULED (Ryan, 2026-09-30): option C.",
            "> RULED 2026-12-02: quoted.",
            "**RULED 2026-12-02**: bold.",
        ],
    )
    def test_a_dated_ruled_line_after_the_list_answers_it(self, ruled):
        body = f"## Open questions\n- q?\n\n{ruled}\n"
        assert body_list_blockers(body) == []

    def test_a_ruled_line_in_the_same_section_after_the_items_answers_it(self):
        body = "## Open questions\n- q?\n\nRULED 2026-12-02: yes.\n"
        assert body_list_blockers(body) == []

    @pytest.mark.parametrize(
        "line",
        [
            "## RULED: no date",
            "ruled 2026-12-02: lowercase",
            "Ryan RULED 2026-12-02 mid-sentence",
            "## RULED " + "x" * 41 + " 2026-12-02",
        ],
    )
    def test_an_undated_or_misplaced_ruled_line_does_not_answer(self, line):
        body = f"## Open questions\n- q?\n\n{line}\n"
        assert body_list_blockers(body)

    def test_a_ruled_line_before_the_list_does_not_answer_it(self):
        body = "## RULED 2026-11-01: old.\n\n## Open questions\n- q?\n"
        assert body_list_blockers(body)

    def test_a_same_level_heading_ends_the_list(self):
        body = "## Open questions\n\n## Notes\n- not a question\n"
        assert body_list_blockers(body) == []

    def test_a_deeper_heading_does_not_end_the_list(self):
        body = "## Open questions\n### About names\n- q?\n"
        assert body_list_blockers(body)

    def test_each_unanswered_list_is_one_blocker(self):
        body = "## Open questions\n- a?\n- b?\n\n# Later\n\n## Open questions\n- c?\n"
        assert [b.line for b in body_list_blockers(body)] == [1, 7]

    def test_a_ruling_after_the_second_list_answers_both(self):
        body = (
            "## Open questions\n- a?\n\n## Open questions\n- c?\nRULED 2026-12-02: x\n"
        )
        assert body_list_blockers(body) == []

    def test_a_heading_inside_a_fence_is_not_structure(self):
        body = "Log:\n\n```\n## Open questions\n- q?\n```\n"
        assert body_list_blockers(body) == []

    def test_a_ruled_line_inside_a_fence_does_not_answer(self):
        body = "## Open questions\n- q?\n\n```\nRULED 2026-12-02: quoted\n```\n"
        assert body_list_blockers(body)

    def test_a_tilde_fence_and_a_longer_backtick_fence_are_fences(self):
        body = (
            "~~~\n## Open questions\n- q?\n~~~\n"
            "````\n```\n## Open questions\n- q?\n````\n"
        )
        assert body_list_blockers(body) == []


# --- Children and question seeds --------------------------------------------


class TestSeedBlockers:
    @pytest.mark.parametrize(
        ("status", "blocks"),
        [
            (SeedStatus.CAPTURED, True),
            (SeedStatus.EXPLORING, True),
            (SeedStatus.DEFERRED, False),
            (SeedStatus.RESOLVED, False),
            (SeedStatus.ABANDONED, False),
        ],
    )
    def test_a_child_blocks_only_while_captured_or_exploring(
        self, store, status, blocks
    ):
        parent = add(store, "seeds-a1")
        add(store, "seeds-a1.1", "The child", status=status)
        blockers = resolution_blockers(store, parent)
        assert bool(blockers) is blocks
        if blocks:
            assert blockers[0].kind == CHILD
            assert blockers[0].seed_id == "seeds-a1.1"

    @pytest.mark.parametrize(
        ("status", "blocks"),
        [
            (SeedStatus.CAPTURED, True),
            (SeedStatus.EXPLORING, True),
            (SeedStatus.DEFERRED, False),
            (SeedStatus.RESOLVED, False),
        ],
    )
    def test_a_question_seed_blocks_only_while_captured_or_exploring(
        self, store, status, blocks
    ):
        add(store, "seeds-a1")
        add(store, "seeds-q1", "Which?", seed_type=SeedType.QUESTION.value)
        store.link("seeds-q1", "seeds-a1", RelationType.QUESTIONS)
        question = store.get("seeds-q1")
        question.status = status
        if status is SeedStatus.RESOLVED:
            question.resolved_at = question.updated_at
        store.save(question)

        blockers = resolution_blockers(store, store.get("seeds-a1"))
        assert bool(blockers) is blocks
        if blocks:
            assert blockers[0].kind == QUESTION
            assert blockers[0].seed_id == "seeds-q1"

    def test_the_kinds_are_reported_together(self, store):
        add(store, "seeds-a1", body="## Open questions\n- q?\n")
        add(store, "seeds-a1.1")
        add(store, "seeds-q1", seed_type=SeedType.QUESTION.value)
        store.link("seeds-q1", "seeds-a1", RelationType.QUESTIONS)

        kinds = [b.kind for b in resolution_blockers(store, store.get("seeds-a1"))]
        assert kinds == [CHILD, QUESTION, BODY_LIST]


class TestRefusalText:
    def test_it_names_each_blocker_then_the_flag_then_the_alternatives(self, store):
        # The writer puts a blank line before the heading, so the stored body
        # has the heading on line 3. The line number is of the stored body.
        add(store, "seeds-a1", body="x\n## Open questions\n- q?\n")
        add(store, "seeds-a1.1", "The child")
        record = store.get("seeds-a1")
        lines = refusal_lines(record, resolution_blockers(store, record), "resolved")

        text = "\n".join(lines)
        assert lines[0].startswith("Error: seeds-a1 cannot be resolved: 2 open items")
        assert "seeds-a1.1 (child, captured): The child" in text
        assert "body line 3: ## Open questions" in text
        flag = text.index("--allow-open")
        assert flag < text.index("RULED YYYY-MM-DD")
        # defer refuses without -r since 0.8.0, so the advice must carry it.
        assert flag < text.index('seeds defer <id> -r "revisit when')
        assert flag < text.index("seeds abandon <id>")
