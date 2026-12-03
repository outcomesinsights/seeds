---
id: seeds-vea5
title: 'Khan review 2026-12-02: seed-state proposal (seeds-txeg): concerns not substantiated'
status: deferred
type: concern
created_at: 2026-12-02T20:47:19.834572+00:00
updated_at: 2026-12-02T20:47:20.237061+00:00
tags:
  - khan
  - status
  - lifecycle
---

Khan review of the seed-state proposal in seeds-txeg (round 2) and seeds-g885, 2026-12-02. 13 concerns were raised and 2 were not substantiated or only partly resolved. They are recorded here so the record shows they were considered. Logs: `claude_stuff/khan-verify-mechanics-20261202-123449.log`, `claude_stuff/khan-verify-data-20261202-123449.log` in the seeds worktree (titan, not committed).

## L. A defer reason has no safe place to live

Claim: item 7 (`seeds defer` takes a revisit-condition reason) must store the reason in `resolution` (which trips a check smell) or in a new frontmatter key (which 0.7.3 refuses).

Verdict: NOT SUBSTANTIATED. A dated body append is safe and readable by 0.7.3:

```
$ uv run seeds update t-gwo --append "DEFERRED 2026-12-02: revisit when upstream ships 2.x"
$ seeds show t-gwo   (installed 0.7.3)   -> Content: DEFERRED 2026-12-02: revisit when ... rc=0
```

The `resolution-on-non-terminal` smell is report-only (rc=0). A new frontmatter key does make 0.7.3 refuse the whole store, so the bead for item 7 must use the body. 0 of 127 deferred seeds carry a resolution today. 30 of 127 already state a revisit condition in the body.

What would change it: a bead for item 7 that adds a frontmatter key without a reader release first (see finding D in seeds-txeg).

## I (flag half). Agents will not use an asks-for-work flag

Claim: a flag on `seeds resolve` will rarely be set, so greenhouse's "ripe" view has little input.

Verdict: UNRESOLVED. The flag does not exist, so its use cannot be measured. A proxy: 16 seeds carry the command-set `trellis` tag and 20 carry the free `trellis-candidate` tag, so agents reach a command-set marker about as often as a free tag. Also, `seeds answer` resolves question seeds with no resolution text (55 of 314 resolutions in the last 60 days) and would never set the flag. That is correct for question seeds.

What would settle it: ship the flag, then count after 30 days how many resolved decision seeds carry it, against a hand-read of how many asked for work.

## Not tested

The private store of the other known seeds user. molt's seeds version (boost and titan run 0.7.3). greenhouse's ripe/active inference, which does not exist yet.
