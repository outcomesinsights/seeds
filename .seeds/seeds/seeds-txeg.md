---
id: seeds-txeg
title: 'Seed state has more than one dimension: what agents reach for with tags, what seeds provides, and what stays unaddressed'
status: captured
type: exploration
created_at: 2026-12-02T19:10:38.974277+00:00
updated_at: 2026-12-02T19:10:39.490173+00:00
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
