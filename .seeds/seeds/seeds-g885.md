---
id: seeds-g885
title: 'A ripe status: the deliberation is finished and the seed waits to become beads'
status: captured
type: decision
created_at: 2026-12-02T18:30:21.251079+00:00
updated_at: 2026-12-02T18:30:29.840233+00:00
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
