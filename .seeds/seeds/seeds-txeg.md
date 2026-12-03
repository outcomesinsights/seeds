---
id: seeds-txeg
title: 'Seed state has more than one dimension: what agents reach for with tags, what seeds provides, and what stays unaddressed'
status: captured
type: exploration
created_at: 2026-12-02T19:10:38.974277+00:00
updated_at: 2026-12-03T04:54:35.030717+00:00
tags:
  - status
  - lifecycle
  - tags
  - guidance
  - greenhouse
relationships:
  - target_id: seeds-g885
    rel_type: relates-to
    created_at: 2026-12-02T19:10:39.489393+00:00
---

## The question (Ryan, 2026-12-02, verbatim excerpt)

"it looks like agents are interested in some sort of statefulness of seeds and this would help greenhouse as well. from what I've recently been learning about agents, what we should do is provide a set of recommended states with examples of when and how they should be used and when they shouldn't be used [...] are is our agents trying to find certain states that don't currently conveniently live along just a single dimension, the dimension that we already provided? Or are they just not being given enough guidance? [...] a seed should really be limited to the notion of deliberation and debate and discussion that whatever states exist in that life cycle are, I think, the strongest candidates for states in seeds"

Grew out of seeds-g885 (a ripe status), rounds 1 to 4.

## Measured 2026-12-02 (2,640 seeds, every store on titan, `seeds export --json`)

- Status: 1,226 captured, 1,182 resolved, 135 deferred, 66 abandoned, 31 exploring. `exploring` holds 1% of seeds. Agents almost never move a seed out of `captured`.
- 245 of the 1,247 open seeds (captured or exploring) already contain a ruling in the body (regex RULED, "ruled by", DECIDED, and similar; approximate). Only 20 carry a `ruled` tag. code_set_catalog has 69, roobetl 28, code_collector 21.
- `seeds prime` names the lifecycle verbs, but it never says WHEN to use each one. The resolve-seeds-from-beads skill teaches resolving only after code ships, which keeps ruled seeds open.
- The 20 seeds tagged `ruled` and still captured fall into these groups when read:
  - ruled, next step is beads (gator-4ws.33, icd10cm-29i);
  - ruled and already shipped (gator-fnz, clc-fz6k, clc-j61g);
  - ruled to wait for an outside event or to revisit on a condition (hm-1.26, hm-1.27, gator-81r, gator-vgy);
  - several questions in one seed, some ruled, some marked STILL OPEN (csc-r9d8, clc-82ll, clc-ze13);
  - a standing rule that wants to become a trellis (clc-bllm, clc-s24a);
  - a drop (oigh-5ys.3, "dropped, not softened"), which is `abandoned`.
- State-like tags with no command behind them (seeds with the tag): ruled 40, superseded 20, trellis-candidate 20, decided 13, needs-ruling 11, backlog 8, implemented 3, shipped 3. 10 of 11 `needs-ruling` seeds are resolved, so that tag is now false.
- `seeds link` has two types only: relates-to and questions. `seeds defer` takes no date or condition.

## Analysis (agent, not ruled): both causes are present

### 1. Missing guidance on the deliberation dimension

These tags restate a status: `ruled` and `decided` mean resolved, `needs-ruling` means exploring or an open question seed, and `implemented` and `shipped` lie outside seeds. The data: 245 open seeds with rulings, 1% exploring. Guidance with examples of when to move each status, and when not to, would address this directly. `resolved` = the discussion is over (seeds-g885).

### 2. Dimensions that seeds does not model

| Dimension                                       | Agent tags                                   | What seeds has now                                             |
| ----------------------------------------------- | -------------------------------------------- | -------------------------------------------------------------- |
| What the decision produces                      | trellis-candidate, backlog, (asks for work)  | `trellis` tag, set by `seeds trellis`                          |
| Replacement of one seed by another              | superseded, corrects-29, supersedes          | free text only; no link type                                   |
| Decided to wait, revisit on a condition         | waiting-upstream, "revisit when" in bodies   | `deferred`, with no condition                                  |
| Several questions in one seed, ruled one by one | RULED and STILL OPEN headings                | question seeds (`seeds ask`), which agents seldom use for this |
| Who said it                                     | ryan, mark, ruled-by-ryan, corrected-by-ryan | free tags; probably enough                                     |
| Whether the work shipped                        | implemented, shipped                         | outside seeds; greenhouse infers (seeds-g885)                  |

### Shape this suggests (not ruled)

- Keep status on one dimension: deliberation. Keep the five statuses, and ship guidance with examples for each in prime and the skills.
- Resolution markers set by a command and never changed afterwards: `trellis` (exists) and "asks for work" (seeds-g885).
- A relationship for replacement (supersedes), because a ruling that reverses an earlier ruling is common.
- Unaddressed so far: a condition for revisiting a decided wait, and how to rule a seed that holds several questions.

## 2026-12-02: round 2. Is there any point to exploring? Would guidance make state reliable?

Ryan, verbatim: "Based on item one, is there any point for exploring? It seems like state isn't well maintained. Are you thinking that guidance would make this more reliable? For item two, I think I'd like to see this table redrawn with with your proposed approach to each dimension."

### Measured

- No behavior reads `exploring`. In the code it is a display symbol (`src/seeds/cli.py:1032`, `src/seeds/prime.py:412`), a count and a list in `prime --full`, and winnow treats it the same as captured (`src/seeds/winnow.py:295`). `seeds ready` lists captured seeds only.
- Of the 30 exploring seeds on titan, 17 have not been updated in more than 45 days, 9 in 15 to 45 days, and 4 in the last 14 days. The status says "actively being developed", which is false for most.
- 40 captured seeds were updated in the last 14 days after their creation day. That is 10 times as many as the exploring seeds updated in the same period. Activity shows in `updated_at`, not in the status.

### Analysis (agent, not ruled): two kinds of state

- An EVENT state is set at a moment and stays true afterwards: captured (created), resolved (ruled), abandoned (dropped), deferred (decided "not now"), `trellis`. A command or a clear moment sets it, and nobody has to maintain it.
- A CONDITION state describes something ongoing and is true only while it lasts: exploring ("being worked on now"), needs-ruling, ripe, implemented. Someone must remove it when the condition ends, and the data shows that nobody does (17 of 30 exploring seeds stale, 10 of 11 needs-ruling tags false).
- Guidance helps event states, because an agent acts at the moment of the event (the ruling arrives in the same turn). Guidance does not keep a condition state true, because nothing triggers its removal. So seeds should store only event states. Condition states should be inferred from evidence (`updated_at`, git, beads), and greenhouse is the natural place for that.
- That puts `exploring` with the inferred states. "Being worked on" is recency. "Never looked at" (the inbox of seeds-baqe) is a seed whose `updated_at` equals its `created_at`.

### The table, with a proposed approach for each dimension (not ruled)

| Dimension                     | Agent tags today                 | Proposed approach                                                                                                                                                    | Kind                |
| ----------------------------- | -------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------- |
| Deliberation outcome          | ruled, decided                   | Status: captured, deferred, resolved, abandoned. Guidance: resolve in the turn the ruling arrives. resolve-seeds-from-beads stops gating resolution on shipped code. | event, stored       |
| Activity                      | exploring                        | Retire `exploring` as an assigned status. greenhouse infers "active" and "inbox" from `updated_at` and git.                                                          | condition, inferred |
| Waiting on a person's ruling  | needs-ruling                     | An open question seed (`seeds ask`). `seeds questions` already lists them, and greenhouse can show "rulings owed".                                                   | event, stored       |
| Several questions in one seed | RULED and STILL OPEN headings    | Guidance: one ruling per seed. Split the questions into question seeds; the parent is blocked until all are answered (exists).                                       | structure           |
| What the decision produces    | trellis-candidate, backlog       | Fixed tags set by a command at resolution: `trellis` (exists) and asks-for-work (new flag on `seeds resolve`).                                                       | event, stored       |
| Replacement                   | superseded, corrects-N           | A new link type, supersedes. Setting it resolves the older seed with a resolution that names the newer one.                                                          | event, stored       |
| Decided to wait               | waiting-upstream, "revisit when" | `seeds defer` takes a reason that states the revisit condition. winnow already reports old deferrals.                                                                | event, stored       |
| Who ruled                     | ryan, mark, ruled-by-ryan        | Free tags or the resolution text. No change.                                                                                                                         | metadata            |
| Work progress                 | ripe, implemented, shipped       | Outside seeds. greenhouse infers from beads (seeds-g885).                                                                                                            | condition, inferred |

## 2026-12-02: Khan review of the round 2 proposal

Ryan liked the round 2 proposal and asked for an adversarial review before beads. Khan raised 13 concerns. 11 were substantiated, 2 were not (seed seeds-vea5, deferred). Logs: `claude_stuff/khan-verify-*-20261202-*.log` and `claude_stuff/khan-phase4-*.log` in the seeds worktree. The top three were re-run by the parent session and reproduced.

### Fix (silent failure, measured)

- **A. `seeds resolve` ignores the blocked rule.** It resolves a parent with an open child or open question seed, rc=0, and `seeds check` passes (re-run in /tmp, 0.7.3). 11 of 1,153 terminal seeds on titan are blocked today. Item 3 (resolve in the turn of the ruling) and item 8 (split into question seeds; "blocked until answered, which already works") rely on a gate that does not exist. Smallest fix: `resolve` and `trellis` refuse when `is_blocked`, with an escape flag; a check finding for the 11.
- **B. Most question seeds are not attached.** 171 of 307 open question seeds (56%) have no questions edge and no dotted parent; 79 of 114 created in the last 60 days (69%). Agents use `seeds create --type question`, not `seeds ask`. Smallest fix: guidance names `seeds ask`, and `create --type question` asks for the seed it questions.
- **H. `seeds candidates` hides resolved seeds.** 89 of 110 seeds cited by closed beads in this store go to the already-resolved pile; 48 of the 89 were resolved before their last bead closed, which becomes the normal case under item 3. The reworked skill (item 4, append what shipped) would get no input. Smallest fix: a pile for terminal seeds whose citing bead closed after `resolved_at`.
- **E. The supersedes auto-resolve would overwrite an existing ruling.** `resolve -r` replaces `resolution` with no guard (demonstrated). 6 of 25 real superseded seeds with a resolution hold an original ruling that would be lost. Smallest fix: when the older seed is already terminal, append a dated SUPERSEDED note and leave `resolution` alone.
- **G (greenhouse owns). The greenhouse default board goes empty.** greenhouse commit 59c852b set the default view to {exploring, ripe}. Under the proposal neither exists, so the first visit shows "0 of N" with no error (demonstrated).
- **J (greenhouse owns the inference). The inbox test `updated_at == created_at` misses most untouched seeds.** 238 captured seeds are exactly equal and 615 are within 60 s (re-run). `seeds ask` writes a question seed twice (2 ms apart) and bumps its parent; `seeds link` and `seeds retype` bump every seed they touch. 51 hand edits in 5 stores changed a body without a stamp. A tolerance of 60 s in greenhouse, plus `touch=False` on the far end of a link, would fix most of it.

### Note (smaller or loud)

- **D. Version order.** A `supersedes` link or a new frontmatter key makes 0.7.3 refuse the whole store (demonstrated), and 23 repos run `seeds check` at commit. greenhouse's reader returns HTTP 500 on an unknown key. A reader without `exploring` would refuse 29 seeds in 5 stores. Order: a reader release that accepts the new values and keeps `exploring` readable, a pin bump on every host and greenhouse's key list, then the writer.
- **F. Retiring `exploring` removes the only reopen verb.** `seeds explore` is the only command that returns a deferred or resolved seed to an open status; winnow, tend, prime and the README teach it. Keep one reopen verb that sets `captured`.
- **M. The migration of the 29 exploring seeds must not touch `updated_at`.** Through any CLI path it would, and 5 of them would drop out of winnow's 180-day finding. Use `save(touch=False)`, as `rename_prefix` does; the gate accepts it (demonstrated).
- **C. Do not sweep "ruled" open seeds.** A hand read of 10 found 3 partial (about 30%), so a regex sweep would close about 80 of 279 seeds with an open question inside.
- **I (lineage half, greenhouse owns).** Only 37% to 54% of closed beads carry a `Source:` line. Matching seed IDs anywhere in bead text finds 63% and 88% of resolved seeds in the seeds and code_set_catalog repos.
- **K. `seeds update --tags` silently drops command-set markers** (demonstrated). About 15 real `--tags` uses appear in all transcripts, against 219 `--add-tag`, and 0 `trellis` tags have been lost. Smallest fix: refuse to drop a command-owned tag through `--tags`.

## 2026-12-02: round 3. Ryan's response to the Khan review

### Ruled by Ryan (relayed in conversation)

- Existing `exploring` seeds are remapped to `captured`.
- A reopen verb returns a seed to `captured`.
- The migration does not change `updated_at`.
- Greenhouse findings: Ryan is unconcerned about the empty default board (G) and greenhouse will adapt its inbox inference (J).
- Resolved seeds that are blocked by open questions or children must be detected and called out for review. Ryan: "I wonder if it's a matter that we've actually answered those questions and just haven't marked them as answered".

### Open, raised by Ryan

- Is weak use of question seeds a guidance problem, or a problem with the tool?
- An audit that brings a seeds store "up to spec": could `seeds check` give advice on what a store needs to conform to the new model?
- Command-owned tags: keep them in tags as a reserved set, or move them to a separate field ("flags") so that tags stay fully user-defined?

### Measured for this round

- Agent transcripts on titan (4,095 files): `seeds ask` 152 calls, `seeds answer` 191, `seeds create --type question` 43. Agents do use `ask`. But `seeds ask` takes only the question text, one line, with `--seed` as its only option, so a question cannot carry options or analysis. In the open seeds, "not ruled" appears in 59 bodies and "open question" in 81: agents write questions with their options as sections inside the parent instead.
- Six of the resolved-but-blocked seeds, read by hand:
  - csc-1zrz (resolved "DECIDED (Ryan, 2026-07-25): we launch AFTER scope") is blocked by csc-hqav ("Launch scope reopened: does v1 ship read-only…"). The parent's ruling answers the question, and nobody ran `seeds answer`.
  - csc-klk9 (resolved "SHIPPED as csc-q2hh: CodeGrammar…") is blocked by csc-cfc0 (search grammar). The shipped work probably answers it.
  - csc-49 (resolved "with a leaning, pending Mark's input") is blocked by csc-130, a check for Mark. That question is still open.
  - csc-230, seeds-74.1 and seeds-74.2 are blocked by questions that the parent's resolution does not address.
    So both cases occur: some questions were answered in the parent and never marked, and some are still open. Reopening every parent automatically would reopen seeds like csc-1zrz whose question is in fact answered.
- greenhouse today (main, 59c852b) is a filtered table over seed files. It does not read beads and infers nothing. Its reader refuses unknown frontmatter keys (`reader.py:88`).

## RULED 2026-12-02 (Ryan): questions live in the body; markers get their own field

Ryan, verbatim: "1. questions in body as they already do that 2. own field"

1. **Open questions are written in the seed's body,** as agents already do ("Not ruled: (a)… (b)…" sections; 140 open seeds hold such text). Question seeds are not the mechanism for splitting a multi-question seed. This replaces item 8 of the round 2 table.
2. **Command-set markers get their own frontmatter field,** separate from tags, so tags stay fully user-defined. `trellis` and "asks for work" are the first two markers. This replaces the tag form of item 5.

This records the direction. It does not authorize the build.

### Questions these rulings open (not ruled)

- **Body questions need a form a tool can find.** A resolve gate, the doctor audit and greenhouse's "rulings owed" view must find open questions in a body. Free text varies ("Not ruled", "Open questions", "STILL OPEN", "TBD"). A fixed heading, for example `## Open questions`, with one list item per question, would let a tool count them. How is one marked answered: deleted, struck, or moved under a RULED note?
- **The existing question seeds.** 307 open question seeds and the `seeds ask`, `seeds answer` and `seeds questions` commands exist. Options: keep them as they are, stop recommending them in prime, or convert open ones into the parent's body.
- **The resolve gate.** Khan finding A (resolve ignores the blocked rule) now applies to body questions: should `seeds resolve` refuse while the body lists an open question?
- **The marker field.** Its name (for example `marks`), whether its values are a closed set (trellis, asks-for-work), and the move of the 16 existing `trellis` tags into it. It is a format change, so it ships with the reader release that Khan finding D requires.

## RULED 2026-12-02 (Ryan): the agent's recommendations for round 4

Ryan, verbatim: "let's assume your recommendations and have kahn review it one more time"

Accepted: a fixed `## Open questions` heading with one list item per question, answered by moving the item under a dated RULED note; `seeds resolve` refuses while that list has an item, with an override flag; `seeds ask`, `answer` and `questions` stay but prime stops recommending them; old question seeds wait for the doctor audit; the marker field is named `marks` with a closed set (`trellis`, `asks-for-work`); the 16 `trellis` tags move into it without touching `updated_at`; it ships in the reader-first release.

## The complete proposal, as of 2026-12-02 (for the second Khan review)

**Statuses.** seeds stores deliberation states only: captured, deferred, resolved, abandoned. `exploring` is retired. Existing `exploring` seeds are remapped to `captured`, written with `save(touch=False)`.

**Meanings.** `resolved` = the discussion is over. Agents resolve in the turn the ruling arrives. Ripe, active, inbox and implemented are not stored. greenhouse infers them (from `updated_at`, git and beads) and adapts its own inference and default view.

**Reopen.** One verb returns a deferred or resolved seed to `captured` and appends a dated note. It replaces `seeds explore` in winnow, tend, prime and the README.

**Open questions.** Written in the seed's body under a fixed heading `## Open questions`, one list item per question. A question is answered by moving its item under a dated RULED note. `seeds resolve` refuses while the list has an item (override flag). `seeds ask`, `seeds answer` and `seeds questions` stay. Prime stops recommending them.

**Resolve gate.** `seeds resolve` and `seeds trellis` also refuse when `is_blocked` (an open child or an open question seed), with the same override.

**Markers.** A new frontmatter field `marks`, a closed set: `trellis` (set by `seeds trellis`) and `asks-for-work` (set by a new flag on `seeds resolve`). The 16 existing `trellis` tags move into it with `touch=False`. Markers are never removed by `seeds update --tags`.

**Supersedes.** A new link type `supersedes` (with its inverse). Linking resolves the older seed if it is open. If the older seed is already terminal, the command appends a dated SUPERSEDED note and leaves `resolution` alone.

**Defer.** `seeds defer` takes a reason, stored as a dated body line, that states the revisit condition.

**Guidance.** Prime and the skills give, for each status and marker, an example of when to set it and when not to.

**resolve-seeds-from-beads.** It no longer resolves. `seeds candidates` gains a pile of terminal seeds whose citing bead closed after `resolved_at`. The skill appends a dated "shipped as" note to those.

**Audit.** `seeds doctor` gains a conformance section with counts and a Fix command for each: resolved seeds that are blocked, unattached question seeds, `exploring` seeds to remap, open seeds whose body holds a ruling, `trellis` tags to move. It reports. It changes nothing.

**Release order.** (1) A reader release that accepts `marks`, the `supersedes` link and its inverse, and reads `exploring` as `captured`. greenhouse's `KNOWN_KEYS` updates at the same time. (2) The flake pin moves on every host. (3) The writer release: the new commands, the migrations and the guidance.

## 2026-12-02: second Khan review of the complete proposal

12 concerns were raised: 6 to fix, 6 to note, and 3 not pressing (in seeds-jyxt, deferred). The parent session re-ran three findings and they reproduced (`claude_stuff/khan2-phase4-20261202-144808.log`). Verifier logs: `claude_stuff/khan2-verify-{gate,migrate,plan}-20261202-1437*.log`.

### Fix

1. **"Answered = item moved under a RULED note" is the opposite of what agents do.** In the git history of all 73 seeds with the exact heading, an item was removed or moved 0 times. 10 of the 30 open seeds with the heading already have a RULED or Settled heading below the list (re-run). The tend skill teaches `seeds update --append` with `RULED YYYY-MM-DD:`, and `--append` cannot move an item. So the gate would refuse answered seeds, and the override would become routine. Smallest fix: an item counts as answered when a dated RULED heading follows the list, or the answer is marked on the item in a form `--append` can produce. Needs a ruling.
2. **The exact heading covers 23% of real open-question sections.** 30 of 133 open seeds with an open-question list use `## Open questions`. 103 use variants: `## Open question` 11, `## Not ruled. Directions` 6, `## Not ruled` 5, and 78 distinct headings in all (re-run). The gate cannot see the rest. The doctor pile "open seeds whose body holds a ruling", with `seeds resolve` as its Fix, would resolve 87 seeds that hold open items under a variant heading. Smallest fix: that pile prints `seeds show <id>`, not a resolve command. The gate matches case-insensitively and accepts the singular. A doctor pile lists variant headings to rename.
3. **Three resolve paths skip the gate.** `seeds answer` resolves a question seed with open children (demonstrated). `seeds trellis` writes the target file before it sets the status (demonstrated). The supersedes link names no gate. 13 terminal seeds are blocked today, and 15 terminal seeds hold items under the exact heading. Smallest fix: one gate helper, called before any file write, on resolve, trellis, answer and supersedes.
4. **"Read `exploring` as `captured`" silently migrates seeds during the release window.** In a patched copy, an ordinary `seeds update` rewrote `status: exploring` as `captured` with a new `updated_at`, and `seeds explore` wrote `exploring` back. 12 of 27 exploring seeds were edited in the last 30 days. Smallest fix: the reader release keeps `exploring` as a distinct status that round-trips unchanged and only filters treat it as captured. The remap happens only in the writer-release migration, with `touch=False`.
5. **The new candidates pile is mostly incidental mentions.** Seeds repo: 44 of 48 pile seeds are prose matches. code_set_catalog: 95 of 108. 4 are abandoned seeds. A hand check found 5 of 6 prose mentions incidental. The 2026-09-30 sweep already appended 4 notes from mention-only beads. Smallest fix: the pile uses `Source:` evidence only (4 and 13 seeds, all plausible), excludes abandoned seeds, and compares the bead's close date with a "shipped as" note already in the body rather than with `resolved_at`.
6. **The trellis migration must not key on the tag.** 4 of 16 `trellis`-tagged seeds are not trellises (habituate-26.1, .1.1, .1.2, habituate-ylw). Their bodies discuss trellis promotion. Re-run: 12 of 16 carry the command's "Recorded as a trellis in" resolution. Smallest fix: key the migration on that resolution text. The doctor lists the other 4.

### Note

- **Stale question seeds block 41 open parents.** Their 72 question seeds have a median age of 128 days. The doctor list does not name them. Add a doctor pile with `seeds answer` or `seeds abandon` as the Fix, and have the refusal print the blocking IDs.
- **Deferred children block a parent.** 8 parents are blocked only by deferred children (clc-1, csc-153, csc-3aog, csc-cs7p, habituate-26, icd10cm-1, ohdsi-supplemental-vocabs-16, csc-3aog.1). The proposal must say whether a deferred child blocks.
- **Reopen must move the old resolution into the dated note and clear the field.** Today 3 of 1,380 open seeds show a resolution that is no longer in force (hm-6tp is a real reopen).
- **More docs teach the old model.** `docs/storage-format.md:273`, `docs/working-with-seeds.md:176`, this repo's `CLAUDE.md:18,76`, and `~/.config/home-manager/docs/claude-md-reference.md:266`. Agents ran `seeds explore <id>` 20 times in the last 30 days. Keep `seeds explore` as a refusing stub that names the reopen verb.
- **`marks` must join 8 independent field lists** (FIELD_ORDER, the record class, the writer, `_COMPARED_FIELDS`, `record_to_dict`, and others). No test ties them together. Add one test that checks every field in FIELD_ORDER appears in export and in the compared fields.
- **greenhouse (owns it).** Its reader refuses unknown keys, so the first `marks` write in a store it reads turns every page into HTTP 500 (demonstrated). No greenhouse bead or seed covers this. A `supersedes` link is safe there.

## RULED 2026-12-02: the two decisions from the second Khan review

Ryan agreed to both recommendations.

1. **An item in a body question list counts as answered when a dated RULED heading follows the list.** Agents already work this way. Items are not moved under the ruling. The gate refuses only a list that has no dated RULED heading after it. This replaces the earlier rule "answered = item moved under RULED". The data behind the change: in 73 seeds with the exact heading, no item was ever moved. At least 10 of the 30 open seeds with that heading already have a RULED heading below the list.
2. **A deferred child does not block its parent.** Deferring is a decision ("not now"), so the parent's discussion can be over. The blocked rule counts only captured children (and exploring children until the migration). 8 parents are blocked today only by deferred children, and this ruling unblocks them.

Not yet authorized: filing beads for the six Fix items, and merging this branch. The branch stays unmerged until the next round of seeds feedback.

## RULED 2026-12-02 (Ryan): build the whole proposal now

The agent offered three ways to make the proposal smaller: delay the resolve gate until the headings conform, delay the `asks-for-work` marker until greenhouse needs it, or ship in two parts. Ryan, verbatim: "all this looks like stuff I'd like done now". The full proposal goes to beads, with the six Fix items from the second Khan review and the two rulings above applied.

## RULED 2026-12-02 (Ryan): names, override, defer reason, versions

Asked while the proposal was converted to beads. Ryan took each recommendation.

- **Names.** `seeds reopen <id>` returns a seed to `captured`. `seeds supersede <old> --by <new>` records the replacement, like `bd supersede`. It is a verb because it also changes the old seed's status. `seeds resolve <id> --asks-for-work` sets the `asks-for-work` marker.
- **Override flag.** `--allow-open`, on resolve, trellis, answer and supersede. It says what is overridden and matches `--allow-unknown-refs`. `--force` was rejected: glean already uses it with another meaning.
- **Defer reason.** Required: `seeds defer <id> -r "revisit when ..."`. A bare `seeds defer` fails loudly and prints the right form.
- **Versions.** The reader release is 0.7.4, a patch, because it only adds. The writer release is 0.8.0, a minor bump, because it breaks existing usage. The agent tags both locally. Ryan pushes the tags and moves the flake pin.

## RULED 2026-12-02 (Ryan): seeds list filters by marker

Ryan, verbatim: "seeds list should have filter for markers". `seeds list --mark <marker>` is part of the markers bead (seeds-5nl0). It includes terminal seeds without `--all`, because markers are set at resolution.

The proposal was filed as 13 beads on 2026-12-02 (0.7.4: seeds-8pfo, seeds-oy12, seeds-nd5n; 0.8.0: seeds-29ml, seeds-acae, seeds-0aa4, seeds-5nl0, seeds-ndem, seeds-a8sy, seeds-tgh2, seeds-7btb, seeds-a30f, seeds-zlco). Ryan asked to merge this branch and start the build.
