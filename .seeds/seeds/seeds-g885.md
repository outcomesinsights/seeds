---
id: seeds-g885
title: 'A ripe status: the deliberation is finished and the seed waits to become beads'
status: captured
type: decision
created_at: 2026-12-02T18:30:21.251079+00:00
updated_at: 2026-12-02T19:10:39.629951+00:00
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
  - target_id: seeds-txeg
    rel_type: relates-to
    created_at: 2026-12-02T19:10:39.489393+00:00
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

## 2026-12-02: Ryan's position, second round (not settled; Ryan: "I don't feel resolved about this")

Ryan, verbatim: "resolved means "discussion over", the presence of beads referencing the seed means "ripe" and "ripe" is no longer an assigned status but is instead inferred/imputed and "implemented" is a second inferred/imputed status. My only concern here is that beads has been flaky in the past and we've been willing to decimate the beads database as we saw it as "ephemeral" and felt we Could easily destroy a Beads database if it had gone wonky because we didn't truly need its history, but now we would. Also, my the only other user of seeds that I'm aware of doesn't use beads. So ripe and implemented no longer work, would not work for him. That said, I think having the notion of resolved meaning discussion is over is correct. And inference or imputation of ripe and implemented are outside of the scope of seeds. Seeds are supposed to stop when the discussion and deliberation have concluded and decisions have been reached"

This position withdraws `ripe` as an assigned status. It is not yet a ruling.

Measured 2026-12-02 for this round:

- How reliable "a bead references this seed" is. The all-time candidates sweep found 30 open seeds that some closed bead cites. Structured `Source:` lines in notes: 5 candidates, and 5 of 5 had shipped. Prose mentions: 25 candidates, and only 5 had shipped. Most prose mentions were seed IDs used as examples or test fixtures. 27 beads put a `Source:` line in the description instead of the notes. Inference from any reference would have marked about 20 seeds ripe that were not.
- Only 4 of 173 open seeds carry a RULED note (seeds-g885, seeds-i9y6, seeds-q0mg, seeds-dgyw). Few seeds wait open after a ruling today.

Agent feedback for this round:

1. A resolved seed with no beads covers two cases: a decision that waits for build work, and a decision that needs no work. The board stage of seeds-baqe ("ready for implementation") is the first case. An inference from beads cannot tell the two apart. Only the deliberation knows whether action follows.
2. Evidence of "implemented" is more durable in git than in beads: commits and merge branches name the bead. Evidence of "ripe" needs the bead to exist.
3. An outbound pointer on the seed ("Beads: x, y", or an issue URL for a user without beads) records where the decision went without tracking status. It would survive a wiped beads database and works with any tracker.
4. The inference needs a home outside seeds. greenhouse reads both stores.

## 2026-12-02: third round. How the other known seeds user goes from a decision to a build

Ryan, verbatim: "the one thing I cannot figure out how to answer is whether or not a seed has some way of indicating that it requires implementation or suggests the need for in implementation to make it a little bit more watered down and less prescriptive I don't know. do you think that a seed should record the decision asks for work? I like that phrasing, by the way. I think m having seeds rely on beads is a misstep. so having a pointer from a seed to beads is not necessarily what we were looking to do."

So: inference of ripe and implemented belongs to greenhouse, and a pointer from a seed to beads is out (seeds must not depend on beads).

Measured 2026-12-02 in the store of the other known seeds user. It is a private repo, so this note gives only its general practice. That store holds 653 seeds and no beads: 495 resolved, 131 captured, 27 deferred, 0 exploring. 441 are type `decision`.

- **resolved means "decided".** 389 of the 495 resolutions are a stock line: "Decided; the seed's content records the decision" (243) or "Recorded." (146). The user's helper script resolves a decision seed when it is created. Only a handful of resolutions say "Built".
- **"Asks for work" is a separate seed, not a field on the decision.** A work item is a seed tagged `backlog` with status `deferred`, and the backlog is the list of deferred seeds. 34 seeds carry the tag: 24 are deferred (waiting) and 10 are resolved. A resolved backlog seed says "Built <date>: …", "Done in …", or "Ruled in <seed>". So the decision seed resolves when it is decided, and the work seed resolves when it is built.
- **Between the decision and the code is a document layer, not seeds.** Design docs are updated in the same commit as the decision. A spec document is written "before they are built", with the open questions for the user marked inline. A build plan holds the detail, cites the seed, and marks each entry with checkboxes and BUILT <date>. The user's other two active repos have no seed store and use plan and design documents.

What this means for the question (agent analysis, not ruled):

1. The practice agrees with Ryan's direction: resolved = discussion over.
2. The practice also answers "does the decision ask for work?" with tools seeds already has: a tag and the `deferred` status, and no new status. It works without beads. In that practice, beads take the place of the build plan document.
3. Cost of that practice: `deferred` means two things, "not now" and "queued work", and only the tag separates them. In seeds-baqe's board, deferred is the backlog column, which mixes the two.

## 2026-12-02: fourth round. Prior art for a fixed tag

Ryan asked whether any tag is already used in a permanent, fixed way, and how trellis is recorded. He also said, verbatim: "for greenhouse matching, currently let's assume that beads exists and is used. We might need to have each seeds implementation kind of in a given repo explain how it is tracking seats, because it does sound like Mark has documents that are tracking seats, which Greenhouse would be able to read from as well, but I'm not looking to build that just yet."

So for now, greenhouse matches a decision to its work through beads. A later option is a per-repo statement of how that repo tracks the work that seeds ask for (beads, or plan documents), which greenhouse could read. It is not to be built yet.

### Trellis is the prior art

`seeds trellis <id> --to <file> --as "<principle>"` (`src/seeds/cli.py:1650`) does three things: it appends a bullet that cites the seed to the target file, writes a resolution that names the file, adds the tag `trellis`, and resolves the seed (unless `--no-resolve`). The tag is set by a command at resolution and is never removed. Across titan's stores 16 seeds carry it (habituate 6, code_set_catalog 4, code_collector 2, vocabulary_formats 2, epc 1, seeds 1).

### Agents also invented state tags with no command behind them

Survey of 2,640 seeds in every store on titan, 2026-12-02 (`seeds export --json` per store). Counts are seeds with the tag, by status:

```
ruled              20 captured  20 resolved
decided             7 captured   6 resolved
needs-ruling       10 resolved   1 abandoned
superseded          1 captured  19 resolved
trellis-candidate  15 captured   4 resolved  1 abandoned
backlog             4 captured   3 deferred  1 resolved
implemented         3 captured
shipped             3 resolved
```

- 20 seeds in 6 repos carry `ruled` and are still captured (code_collector 9, gator 6, home-manager 2, and one each in code_set_catalog, icd10cm and outcomesinsights.github.io). That is a hand-made "ripe": agents marked a ruling and left the seed open.
- 10 of 11 `needs-ruling` seeds are resolved (9 in icd10cm). Nobody removed the tag after the ruling, so it now says something false.
- 3 seeds carry `implemented` and are still captured.

### What this says (agent analysis, not ruled)

A tag that describes a state that later changes goes stale, because nothing removes it. A tag that a command sets at resolution, and that states a fact that cannot change afterwards, stays true: `trellis` is the one example. "This decision asks for work" is that second kind: it is a fact about the decision as made. A form parallel to trellis would be a flag on `seeds resolve` that adds the tag. The name and the form are not ruled.

Not ready to merge: Ryan wants at least one more round of feedback on this seed first.
