---
id: seeds-oq62
title: seeds doctor, run in a worktree of the seeds repo, advises renaming the prefix to the worktree's name
status: deferred
type: concern
created_at: 2026-12-02T21:10:00.420384+00:00
updated_at: 2026-12-02T21:10:00.835939+00:00
tags:
  - doctor
  - prefix
  - worktree
---

Seen 2026-12-02 in worktree seeds-resolve-sweep-2026-12-02:

```
⚠ Prefix: Default prefix 'seeds' doesn't match project dir; run 'seeds rename-prefix seeds-resolve-sweep-2026-12-02' to customize
```

Cause: `src/seeds/cli.py:2472` derives the expected prefix from `store.seeds_dir.parent.name`. It warns only when the store uses the default prefix `seeds`, which in practice is the seeds repo itself, so it fires in every worktree of this repo and never in the primary checkout. Same class as bead seeds-dn8a (init in a worktree rewrote the prefix to the directory name).

Measured in titan transcripts: the warning appeared 2 times (this session) and was followed 0 times. Following it would rename all 359 IDs, and `seeds check --gate` recognizes a rename and passes it. Deferred because it has never happened. Revisit if any agent runs the suggested rename.
