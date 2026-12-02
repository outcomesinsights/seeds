---
id: seeds-g885
title: 'A ripe status: the deliberation is finished and the seed waits to become beads'
status: captured
type: decision
created_at: 2026-12-02T18:30:21.251079+00:00
updated_at: 2026-12-02T18:34:30.873749+00:00
tags:
  - status
  - lifecycle
  - ripe
  - greenhouse
relationships:
  - target_id: seeds-xzv1
    rel_type: questioned-by
    created_at: 2026-12-02T18:30:29.298695+00:00
  - target_id: seeds-zgkc
    rel_type: questioned-by
    created_at: 2026-12-02T18:30:29.839191+00:00
---

## RULED 2026-12-02 (Ryan, relayed by the greenhouse session greenhouse-c3)

seeds gets a sixth status, `ripe`. It means that the deliberation is finished, the decisions are made, and the seed waits to become beads. This is the "ready for implementation" stage that seeds-baqe (the cross-repo seeds board, on branch `seeds/cross-repo-board`) says has no status today. Today `resolved` means both "ruled" and "done".

Ryan chose `ripe` from four options: ruled, ready, ripe and decided. The greenhouse session recommended `ruled`. `ready` was rejected because it collides with the `seeds ready` and `bd ready` commands.

Ryan also wants the default view of greenhouse to show only `exploring` and `ripe` seeds. greenhouse reads the .md files directly and does not check status values, so it already accepts `ripe`. That part is greenhouse's work, not seeds'.

This ruling records the direction. It does not authorize the build. The order stays seeds, then beads, then code.

## What the build touches (verified 2026-12-02 on main, 7279fdf)

- `SeedStatus` in `src/seeds/models.py:15` has five values: captured, exploring, deferred, resolved, abandoned.
- `seeds check` treats status as a closed set (rule `status-unknown`, from seeds-ebg1). `ripe` extends the closed set. It does not open it.
- The commands that change status. A `seeds ripen` command, or a similar one, is a design call for the bead.
- The status symbols in prime, winnow, the disposition list of the tend skill, `docs/storage-format.md`, and the README.

## Constraint: an older binary cannot read a store that holds one ripe seed

Probed 2026-12-02 with seeds 0.7.3 in a temp store with one seed set to `status: ripe`:

```
$ seeds list
Error: .../.seeds/seeds/<id>.md: line 4: field 'status': status is a closed set (captured, exploring, deferred, resolved, abandoned) (value: 'ripe')
```

`seeds show` stops the same way, and `seeds check` reports `status-unknown` as a violation. So one ripe seed makes the WHOLE store unreadable to an older binary, and it fails `seeds check --gate`, which 14 of 37 stores on titan run at commit. Every host and every CI job must run a release that knows `ripe` before any store uses it. The nix flake pins seeds to a release tag, so the order is: tag a release, bump the pin on every host, then mark the first seed ripe.

## Not ruled (questions for Ryan, attached)

1. Does a `ripe` seed become `resolved` when its beads are filed, or when they ship? The resolve-seeds-from-beads skill resolves on shipped code today.
2. Should the "Promote to a bead" choice in `/seeds:tend` set `ripe` first?

## 2026-12-02: does resolved mean "discussion over" or "implemented"? (not ruled)

Ryan, verbatim: "I feel like a resolved seed represents a seed that needs no further discussion, but it doesn't necessarily mean that a seed has been implemented? this is that fuzzy border between "design" and "spec" and "implementation". Perhaps we've been misusing "resolved" to indicate "implemented" and I wonder if those are two different things."

What the code and the store say (measured 2026-12-02):

- The definition in `src/seeds/models.py:21` is "Reached a conclusion". That is a design meaning.
- The resolve-seeds-from-beads skill resolves a seed only after its work is found in shipped code. That is an implementation meaning.
- This store has 165 resolved seeds. 72 have no resolution text. Of the 93 that have one, 65 cite shipped code or a commit, and 12 cite only a ruling or a decision (keyword count, approximate). Practice has moved toward "implemented".
- seeds-baqe already says: "The implementation view is beads, not seeds."

Three separate facts are in play: (1) the discussion is over, (2) the work is specified as beads, (3) the work shipped. Beads already tracks (3).

Directions:

(a) resolved means "discussion over". `ripe` is the step between the ruling and the beads, and filing the beads moves a seed from ripe to resolved (this answers seeds-xzv1 with "when filed"). Whether it shipped is read from beads through the `Source:` lineage. The resolve-seeds-from-beads skill changes from a status gate to a reconciliation pass that appends what shipped. Cost: a seed whose bead never ships looks finished in seeds, so a view that joins seeds to bead status is needed (greenhouse could show it). Today's sweep found 5 of 10 seeds whose build differed from the plan, and that capture must keep a trigger.

(b) resolved means "implemented", as practice has it now. `ripe` covers the time from ruling to shipping. Seeds stays one board through implementation. Cost: seeds tracks a fact that beads owns, and the verification sweep stays necessary to keep the two in agreement.

Lean (the agent's, not Ryan's): (a).
