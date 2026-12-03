---
id: seeds-jyxt
title: 'Khan review 2026-12-02 (second): complete seed-state proposal (seeds-txeg): concerns not substantiated'
status: deferred
type: concern
created_at: 2026-12-02T22:48:30.162269+00:00
updated_at: 2026-12-02T22:48:30.674817+00:00
tags:
  - khan
  - status
  - lifecycle
---

Second Khan review of "The complete proposal, as of 2026-12-02" in seeds-txeg. 12 concerns were raised. These were not substantiated or only partly. Logs in the seeds worktree (titan, not committed): `claude_stuff/khan2-verify-plan-20261202-143720.log`, `claude_stuff/khan2-verify-migrate-20261202-143717.log`, `claude_stuff/khan2-verify-gate-20261202-143711.log`.

## The guidance may not fit the short prime

Claim: per-status and per-marker guidance with examples will not fit the short prime, which the SessionStart and PreCompact hooks inject, so it will move to `prime --full`, which no hook injects.

Verdict: UNRESOLVED. The budget test is `SHORT_BUDGET = 3500` (`tests/test_cli.py:3296`). The short prime is 2,700 characters today. A terse draft of the guidance (892 characters), minus the two lines it replaces, projects to about 3,494 of 3,500.

What would settle it: write the real guidance block and run `uv run pytest tests/test_cli.py -k budget` on this store. Trim it or raise the budget in the same change.

## A rerun of the sweep appends a second "shipped as" note

Claim: the candidates pile keys on `resolved_at`, and appending a note does not change `resolved_at`, so a second sweep inside the window offers the same seed again.

Verdict: NOT SUBSTANTIATED as an occurrence. The mechanism holds (demonstrated in /tmp). But no two sweeps have run inside one 30-day window: the last two were 2026-09-30 and 2026-12-02. The fix for the substantiated pile finding (compare against a note already in the body) also removes this.

What would change it: sweeps that run more often than the window.

## The supersedes link resolves a blocked seed

Claim: linking "B supersedes A" resolves A without the gate.

Verdict: NOT SUBSTANTIATED today. 0 of 20 `superseded`-tagged seeds are blocked. It is covered by the substantiated finding that every resolve path must use one gate.

## Not tested

The private store and helper script of the other known seeds user. molt's seeds version. greenhouse's future inference.
