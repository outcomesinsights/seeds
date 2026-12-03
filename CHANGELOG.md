# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.7.4] - 2026-12-03

0.7.4 is the reader release. It reads two new values in the seed files, but
no command writes them yet. The 0.8.0 writer release will write them. A 0.7.3
reader refuses the whole store when it finds an unknown key or link type. So
every host must pin 0.7.4 before any host runs 0.8.0. The `exploring` status
is unchanged: 0.7.4 reads it and writes it back as `exploring`.

### Added

- **seedfile:** The seed file accepts a `marks` field. A mark is a value that
  only a command sets, and the closed set is `trellis` and `asks-for-work`. An
  unknown mark is a read error, and the writer refuses one. `seeds show` prints
  the marks, and `seeds export --json` gives a `marks` list, which is empty
  when the file has none.
  ([cda7568](https://github.com/outcomesinsights/seeds/commit/cda7568df756d125b4be7dbbd7f5031ab47944fd))
- **seedfile:** The seed file accepts the `supersedes` and `superseded-by` link
  types. The newer seed holds `supersedes`, and the older seed holds
  `superseded-by`. `seeds show` prints both. `seeds link --type` does not
  offer them, because the 0.8.0 command `seeds supersede` is their only writer.
  ([553e4cb](https://github.com/outcomesinsights/seeds/commit/553e4cb60076625ab30e77203d9014c2e4f423e7))
- **plugin:** The `seeds:tend` skill now discusses each seed before it asks for
  a ruling. Each seed opens with prose context and the agent's recommendation.
  The agent asks the open questions in plain text and confirms each ruling
  before it writes. AskUserQuestion stays only for the trim gate and the
  end-of-topic choice. The installed plugin comes from the release that the
  host pins, so hosts get this change only through 0.7.4.
  ([7d4545a](https://github.com/outcomesinsights/seeds/commit/7d4545a28569f6652b78b7198a99a58ba7adc459))

## [0.7.3] - 2026-11-18

A project whose `.seeds/` was committed before its first seed now works in
every clone and worktree. git does not track an empty directory, so such a
commit holds `.seeds/config.yaml` but no `.seeds/seeds/`. Until now every
command there failed with "seeds not initialized", and the advised
`seeds init` rewrote the project prefix to the directory name.

### Fixed

- **store:** `.seeds/config.yaml` now marks an initialized store, and a missing
  `.seeds/seeds/` reads as an empty store. Reads report no seeds, the first
  write creates the directory, and `seeds init` stops at "already initialized"
  and keeps the prefix. `seeds check` reports "0 files, no violations" there,
  and `seeds export --json` prints nothing and exits 0. An unconverted pre-0.7
  store still names `seeds convert`.
  ([de463c6](https://github.com/outcomesinsights/seeds/commit/de463c63937d362438987fe52251d0b2d9f2afb0))

## [0.7.2] - 2026-11-06

`seeds search` now works without ripgrep, and a write that names an unknown
seed ID says what the ID probably is. Both come from issue #44. One exit
status changes: `seeds questions --seed <unknown-id>` now exits 1. It used to
print "No open questions." and exit 0, which read as an answer about a seed
that does not exist.

### Added

- **cli:** A refusal of an unknown seed ID now names a likely cause. If `bd`
  knows the ID, it says that the ID is a bead and names `bd show <id>`. If a
  fixed correction gives a real seed (a missing prefix, `~` for `-`, or a
  leading zero), it names that seed. If the prefix is not this store's, it
  says which prefix the store uses. There is no edit-distance guess, because
  on real refusals those guesses pointed at the wrong seed.
  ([8609100](https://github.com/outcomesinsights/seeds/commit/8609100147cc84e4cf884ebf2b7b066b0cc0c1db))
- **prime:** `seeds prime` tells agents not to send a write's stderr to
  `/dev/null`, because a refused write then fails without a message.
  ([a3960cc](https://github.com/outcomesinsights/seeds/commit/a3960cca7de11856b24a899341bfb13733d991e9))
- **plugin:** The `seeds:tend` skill takes a related set of seeds to rulings,
  one topic at a time, with a helper that clears the session between topics
  through herdr.
  ([b2f2d3b](https://github.com/outcomesinsights/seeds/commit/b2f2d3b4421bf0e0d836d651896b633d3f21a02a),
  [e62cc4d](https://github.com/outcomesinsights/seeds/commit/e62cc4d2c16a4a4322483b44a30ccc2860042734))

### Fixed

- **search:** `seeds search` falls back to Python's `re` when ripgrep is not
  on PATH. In Claude Code, `rg` is a shell function, so a subprocess cannot
  see it. Both engines return the same seeds.
  ([bf830c6](https://github.com/outcomesinsights/seeds/commit/bf830c643684564d7a82dbdd1882671945ca36f3))
- **search:** `seeds search` accepts `-i` and `--ignore-case`. Search was
  already case-insensitive.
  ([6f98fdd](https://github.com/outcomesinsights/seeds/commit/6f98fdd8e5b34db3368544f55426fc4ece95456e))
- **cli:** `seeds questions --seed` refuses an unknown seed ID with exit 1,
  and `seeds answer` gives the same hints as the other commands.
  ([21c53a8](https://github.com/outcomesinsights/seeds/commit/21c53a8df3a841fbacf0c999af0f8bf3b1cca7a2))
- **check:** `seeds check --gate` no longer audits `HEAD~1` when the store
  equals `HEAD`, so it no longer refuses an unrelated commit again.
  ([03d8243](https://github.com/outcomesinsights/seeds/commit/03d82434ace09e51bfff8013a34a1c1f8db6e0f0))

### Tooling

- Development pins Python 3.15.2. Python 3.11 and later is still supported,
  and CI tests 3.11, 3.12, 3.13, 3.14 and 3.15, each version on its own
  runner. pytest is 9.2.0 and mypy is 2.4.1. mise pins node for prettier.
  ([73592b2](https://github.com/outcomesinsights/seeds/commit/73592b2599aa44d95a3e69097dfa980927f7c93e),
  [992bbac](https://github.com/outcomesinsights/seeds/commit/992bbac091f411be41c5b332dba1748ee841f77a),
  [a81cab7](https://github.com/outcomesinsights/seeds/commit/a81cab7322c022d174b607d2b0176881facde186))
- The hooks are gator's standard `.githooks`. The prek config is deleted.

## [0.7.1] - 2026-10-27

Fixes to the commit gate's escape for an intended mass rewrite. Ordinary work
in a small store no longer trips the mass-rewrite check, and the gate's
messages now say where the escape works. If your pre-commit hook runs
`seeds check --against-git`, change it to `seeds check --gate`. Only `--gate`
reads `SEEDS_GATE_CONFIRM=1`.

### Fixed

- **check:** A changed `updated_at` no longer counts toward
  `mass-field-rewrite`. Every edit through seeds sets it, so 10 ordinary
  edits in a store of 40 seeds tripped the check. Title, body, status and the
  other fields are still scored, each on its own.
  ([5870dd3](https://github.com/outcomesinsights/seeds/commit/5870dd39bbefa2738f537b52510e55e819358bb8))
- **check:** `seeds check --help`, the gate's refusal and `seeds prime --full`
  say that only `seeds check --gate` reads `SEEDS_GATE_CONFIRM`. They said
  it worked however the gate was wired, but plain `--against-git` ignores it.
  ([82bf6a4](https://github.com/outcomesinsights/seeds/commit/82bf6a493f6e9761eae418e05d51d83d0f0733ce))
- **check:** The refusal names `SEEDS_GATE_CONFIRM=1 git push …` as well as
  `git commit …`. After a confirmed rewrite, a pre-push gate audits that
  commit again and refuses it, so the second confirmation can arrive at push.
  ([ff85f09](https://github.com/outcomesinsights/seeds/commit/ff85f09dfd434348cf068c7d9bf4ddb02be994fa))

### Tooling

- **hooks:** Take gator's pre-push that tests a tag only when CI would
  ([6916184](https://github.com/outcomesinsights/seeds/commit/6916184edda0a072b66d9d7f726b92f1da2ed32d))

## [0.7.0] - 2026-10-12

**The first public 0.7 release, and the one that replaces 0.6.x on `main`.**
0.7 drops the SQLite database and its tracked JSONL for one markdown file per
seed, `.seeds/seeds/<id>.md`. Git is the store and `seeds check` is the
verifier, so there is nothing to sync. `docs/storage-format.md` is the format's
normative spec.

The 0.7.0aN alphas below were internal and are the detailed record. Nothing
changed in this release beyond the alpha 9 soak build except the fix below and
the repo's own tooling.

### Upgrading from 0.6.x

- **Run `seeds convert` once in each repo with a store.** It writes
  `.seeds/seeds/*.md` from `seeds.db` and `seeds.jsonl` and leaves both legacy
  files in place, so reverting is `rm -rf .seeds/seeds/`. A re-run is
  additive-only and never overwrites a seed edited since the conversion.
- **Upgrade every checkout and host together.** A 0.6 client in a converted
  checkout writes seeds no 0.7 command can see. 0.7 warns when `seeds.jsonl`
  sits beside the tree, and `seeds check --gate` reports what the tree lacks.
- **Commands removed:** `sync`, `import`, `serve` and `suggest`. Each now says
  what replaced it.
- **Behaviour changes:** `seeds prime` prints the short form by default, and the
  full reference is under `--full`. `--content` refuses to replace a non-empty
  body without `--replace`. Free-text options refuse a value that is a seeds
  flag. The alpha sections list each with its commit.

### Fixed

- **check:** Flag an edge an id rewrite moved onto a different seed (seeds-6rb) ([b2fb61e](https://github.com/outcomesinsights/seeds/commit/b2fb61ea6655413fd88ac4a0ba9c96bee310dba8)). `seeds check --against-git`, and so the `--gate` commit hook, now reports `edge-repointed-onto-different-seed`. That is a relationship whose target id was rewritten onto an id another, unrelated seed already held. Both ends resolve, so no other rule could see it.

### Tooling

- **hooks:** Move to gator's githooks standard ([6417eb6](https://github.com/outcomesinsights/seeds/commit/6417eb6fc2f012f2de8cbd15eeb7ddecd3e71161))

## [0.7.0a9] - 2026-10-06

**Not a public release** — an internal alpha on the `0.7.0` branch, as every
0.7.0aN is. `main` is still the 0.6.x line and nothing is on PyPI.

0.7.0a8 was meant to be the soak build, with 0.7.0 final following it unchanged.
That stopped being true: 37 commits landed after the fleet's pin, including three
breaking changes, and a dry run of the conversion against the first store we do
not control (outcomesinsights/observatory, 411 seeds) found two upgrade hazards.
This alpha fixes both, and replaces a8 as the soak build.

- **Re-running `seeds convert` silently reverted every seed edited since the
  conversion.** `seeds.db` is never deleted, so the stale legacy store survives
  on every converted host, and convert treated it as authoritative. A re-run is
  now additive-only: it writes a seed only when the tree has no file for it,
  never overwrites one, reports any that differ, and exits non-zero. It reads
  legacy ids through a later `rename-prefix`, and its revert command undoes
  only what that run wrote.
- **A 0.6 client in a converted checkout split the store, and nothing noticed.**
  0.6 `seeds sync` recreated `seeds.jsonl` and `seeds create` wrote seeds no 0.7
  command could see. Every command now warns when `seeds.jsonl` sits beside the
  tree, and `doctor`, `check` and `check --gate` report legacy seeds the tree
  lacks or legacy edits made after conversion.
- **`seeds sync`, `import`, `serve` and `suggest` now say what replaced them**
  instead of failing with "No such command".

### Breaking changes

- Short hook-sized prime by default, full text under --full, plugin injects it (seeds-oiy) ([d7eabef](https://github.com/outcomesinsights/seeds/commit/d7eabeffd30f730c2f2a43b4ca9991dcf2e28245)): `seeds prime` without flags now prints the short form. Anything that read the full reference or its "## Current Seeds" digest from the default output must pass `--full`.
- Refuse a flag swallowed by any free-text option (seeds-7ib) ([989e78b](https://github.com/outcomesinsights/seeds/commit/989e78bafb619bfbb8ef97c6ab60689a0f64ee6a)): `-c/--content` on `create` and `update` now refuses a single-line argv body starting with "--"; pass it with `--content -` (stdin) or `--content-file PATH`. `--title`, `--resolution`, `--reason`, `--as` and `--section` now refuse a value exactly equal to a seeds flag name (e.g. "--force"); there is no route for such a value, and any other text starting with "--" is still accepted as written.
- Guard every non-empty body, including one written at create time (seeds-atw) ([1c7707a](https://github.com/outcomesinsights/seeds/commit/1c7707a7819065262cd4f2db7ac5f244fbe25fb7)): `seeds update --content`, `--content-file` and `--content -` now refuse any seed whose body is non-empty unless --replace is given, including a body written at `seeds create` time, which used to be replaced silently. Re-answering a question without --append or --replace is refused even when the answer was never edited.

### Added

- Tombstone the commands 0.7 removed (seeds-nera) ([86e447a](https://github.com/outcomesinsights/seeds/commit/86e447aa1e33a2c9bff379423e919c55dde9205f))
- Detect a pre-0.7 client writing beside a converted tree (seeds-mlc7) ([ff64749](https://github.com/outcomesinsights/seeds/commit/ff64749b2652b5f3944eb3140dc4d963ff74b106))
- Add `seeds setup claude`, with `skills install` kept as its alias (seeds-fuiz) ([5ddb26f](https://github.com/outcomesinsights/seeds/commit/5ddb26f567af0b51c947eb500f685d38f2d9d578))
- Report a missing, disabled or stale Claude Code plugin with its fix (seeds-p7ns) ([b0afd6c](https://github.com/outcomesinsights/seeds/commit/b0afd6c9203e57cdb32eadf1f2986676dd5bacdd))
- **Breaking:** Short hook-sized prime by default, full text under --full, plugin injects it (seeds-oiy) ([d7eabef](https://github.com/outcomesinsights/seeds/commit/d7eabeffd30f730c2f2a43b4ca9991dcf2e28245))
- --edit OLD NEW corrects one exact span of a body in place (seeds-5i1) ([8ab26d3](https://github.com/outcomesinsights/seeds/commit/8ab26d3f1416ff7f2e84213c445748bce2c2c9cf))
- Add seeds check --gate, the whole commit-path check (seeds-l80) ([d07a66d](https://github.com/outcomesinsights/seeds/commit/d07a66dedf82bee811fd698f5c5d5ed5691a82b8))

### Changed

- Drop the final-tags-only bump recipe; pre-release tags are dotted ([5560bb3](https://github.com/outcomesinsights/seeds/commit/5560bb3acee482b1255429176c44ed4a43c1807c))
- Make git-cliff's version bump work with PEP 440 pre-release tags ([7be539c](https://github.com/outcomesinsights/seeds/commit/7be539c4757749c81df497c4bd0c857ee745420e))
- Publish beads with the shared bd-publish command (seeds-iaz) ([9241560](https://github.com/outcomesinsights/seeds/commit/9241560db0aa50814f4ff02347986b4f7d4bbde6))
- Drop --smells from the seeds-check commit hook (seeds-7q8g) ([dd5d4b1](https://github.com/outcomesinsights/seeds/commit/dd5d4b1ab0de599f8c162af18eb9f59c63ae0c2a))
- Commit a root .mdformat.toml and pin the formatter through uv (seeds-mwf) ([f607eb5](https://github.com/outcomesinsights/seeds/commit/f607eb5b53d14f980e3a0d2fca42e481f5b7c249))
- Render breaking changes (seeds-e4q) ([8052f57](https://github.com/outcomesinsights/seeds/commit/8052f57dd637357d2c1938ba99b65866df1e095d))
- Run commit-stage hooks only at commit, not again at push (seeds-29i) ([f352b21](https://github.com/outcomesinsights/seeds/commit/f352b21aff4e1191ccc6f91007cd03b1fdbe0b60))
- Declare the pre-push stage: publish beads, then `just pre-push` (seeds-tkk, seeds-29i) ([47d7590](https://github.com/outcomesinsights/seeds/commit/47d7590d71646219d175b00267b228e722008b38))
- Run pre-push's four test suites concurrently (seeds-0o5) ([e530c18](https://github.com/outcomesinsights/seeds/commit/e530c18a5d25584f97dd51c2603bc922b7ed3eb2))
- Memoize mdformat and CommonMark renders in format_body (seeds-xoa) ([494d3b4](https://github.com/outcomesinsights/seeds/commit/494d3b41f90f17414d70ab36c36a4a0dbc00159f))
- Cut the commit stage to fast checks; make `just pre-push` all of ci.yml (seeds-29i) ([a0e7727](https://github.com/outcomesinsights/seeds/commit/a0e7727e9313bd4d1917923b2c79c2a594124d28))

### Documentation

- Correction guidance follows option C; retire unsuperseded-long-body (seeds-oq2) ([bffcd04](https://github.com/outcomesinsights/seeds/commit/bffcd04d0fe02fe3b51af276d2256b8d45b81f5e))
- An install section an agent can follow; seed seeds-n4m1 ([ab9d9f1](https://github.com/outcomesinsights/seeds/commit/ab9d9f1b801756f8f8ad68a8dc1d1d5f8689b1f5))
- State the correct-vs-supersede discipline where agents read it (seeds-2ya) ([76beb53](https://github.com/outcomesinsights/seeds/commit/76beb53ddbe1c37a2f69f247e13429dfc16d56be))
- The push gate is `just pre-push`, not a pre-commit hook ([37b2c1b](https://github.com/outcomesinsights/seeds/commit/37b2c1b5b4f6eea470c547442f55a9ab72a3bcc9))

### Fixed

- Read legacy ids through prefix renames; revert only this run (seeds-z46j, seeds-mlc7) ([20031f2](https://github.com/outcomesinsights/seeds/commit/20031f2d3920f01088c91accd705cb84c074709c))
- Never overwrite a seed file on re-run; report divergence (seeds-z46j) ([1c89c1a](https://github.com/outcomesinsights/seeds/commit/1c89c1a99202af0436a00e35412a4b4ed3ba03ba))
- **Breaking:** Refuse a flag swallowed by any free-text option (seeds-7ib) ([989e78b](https://github.com/outcomesinsights/seeds/commit/989e78bafb619bfbb8ef97c6ab60689a0f64ee6a))
- Give the body-rewritten-in-place remediation a command that runs ([de99038](https://github.com/outcomesinsights/seeds/commit/de9903875b51e5d2418125d24c4bebb514812464))
- **Breaking:** Guard every non-empty body, including one written at create time (seeds-atw) ([1c7707a](https://github.com/outcomesinsights/seeds/commit/1c7707a7819065262cd4f2db7ac5f244fbe25fb7))
- Refuse --append with a replacement or a swallowed flag (seeds-4s8) ([d024a03](https://github.com/outcomesinsights/seeds/commit/d024a03015a6d647750251acd7cc8b5a421c63c5))
- Validate lineage tokens with the one seed-ID grammar (seeds-nnp) ([efb08cb](https://github.com/outcomesinsights/seeds/commit/efb08cbcaa4f1171d653e7b990c974c0931f8641))
- Report malformed and misplaced lineage instead of going silent (seeds-nnp) ([6eb2a75](https://github.com/outcomesinsights/seeds/commit/6eb2a75a5a0bfed4744d79c9738afbfb4a7da98d))

## [0.7.0a8] - 2026-09-23

**Not a public release** — an internal alpha on the `0.7.0` branch, as every
0.7.0aN is. `main` is still the 0.6.x line and nothing is on PyPI. This is the
soak build for 0.7.0: if it holds up in normal use across the fleet, 0.7.0
final follows with no code change.

The code change is that seeds now asks `bd` for bead IDs and never reads
`.beads/issues.jsonl`. That export was retired on 2026-09-13 and nothing
maintains it, so where it survived it was frozen — measured here, 175 IDs
against `bd`'s 183 — and it failed in both directions. A bead created since
the freeze was missed, which was harmless because `bd` caught it. A bead
*deleted* since was still vouched for, so a dangling reference in a seed body
passed as valid. Worse, `winnow`'s outcome flavour read the file with no
fallback: on any clone without it, it reported nothing, cleanly, having
checked nothing. `bd show` answers the few unknown references in one body,
and `bd list --all` serves `winnow`.

`prime` also documents eight shipped commands it had never mentioned —
`glean`, `winnow`, `candidates`, `trellis`, `doctor`, `retype`, `normalize`,
`skills` — and says plainly that `glean` cannot see a sub-agent's transcript.
AGENTS.md no longer demands a push at the end of every session.

The seed-ID separator change (`seeds-k3n7` → `seeds~k3n7`) was developed
after 0.7.0a7 and is **not** in this release. It is parked for 0.8.0; the
reasons are recorded in seed seeds-1a0j.

### Documentation

- Correct stale guidance and close the gap between prime and the CLI ([41205fc](https://github.com/outcomesinsights/seeds/commit/41205fcb36722807157ca10dd620695e8463c99c))

### Fixed

- Read bead IDs from bd only; the frozen export is gone (seeds-dlq) ([90a8718](https://github.com/outcomesinsights/seeds/commit/90a87180659487e49a02d830a3d5aa585919ecb0))
- Cap click's floor at what nixpkgs ships, not what click releases ([f279f81](https://github.com/outcomesinsights/seeds/commit/f279f81c1f08c1cc55ecf228398cd66b8fa81c67))
- Run the linter, the type checker and the lock gate locally (seeds-6zi) ([0ecfb53](https://github.com/outcomesinsights/seeds/commit/0ecfb53deb484a0d4cc3422f2ca833f745578f54))
- Clear the two ruff findings that shipped in 0.7.0a7 ([6594314](https://github.com/outcomesinsights/seeds/commit/659431438283705f5ccab8e88abbc5960ddb6a2c))

### Tooling

- Update ruff requirement from >=0.16.5 to >=0.16.6 (#33) ([f318d89](https://github.com/outcomesinsights/seeds/commit/f318d89be6664e742be0a1e594267b48ac71b7df))
- Update click requirement from >=8.1.8 to >=8.5.0 (#32) ([fc48a59](https://github.com/outcomesinsights/seeds/commit/fc48a59ad4d220eb37a9a66ef57296a2053abd5d))
- Update ruff requirement from >=0.16.4 to >=0.16.5 (#31) ([8700509](https://github.com/outcomesinsights/seeds/commit/8700509b01fea04fae24153649c7c0557ca9eeb5))

## [0.7.0a7] - 2026-09-17

**Not a public release** — an internal alpha on the `0.7.0` branch, as every
0.7.0aN is. `main` is still the 0.6.x line and nothing is on PyPI.

The headline is that `glean` could not find a transcript in most of this fleet,
and had not been able to for as long as the convention has been current.
`project_slug` preserved underscores while Claude Code replaces them with
hyphens like any other separator, so every glean in `one_offs/*`,
`code_set_catalog`, `code_collector`, `ohdsi_supplemental_vocabs` and
`vocab_producers/loinc` resolved to a directory that does not exist. It failed
loudly on a named session — but `--all` reported "No transcripts for this
project", which reads as *nothing to glean* rather than *I looked in the wrong
place*, and that is the reading that let it sit.

Why it survived the convention change is the part worth keeping. The old rule
was asserted by a test, `test_project_slug_flattens_the_path_and_keeps_underscores`,
using `code_collector` as its fixture — which is the one directory on this
machine still spelled the old way, a leftover rather than evidence. Of 101
entries under `~/.claude/projects` exactly one contains an underscore, and its
hyphen spelling sits beside it. So the fixture agreed with the test and both
were wrong, the suite was green, and green proved nothing. `legacy_project_slug`
now keeps the old rule and `transcripts_dir` falls back to it only when the
current spelling is absent, so those leftovers stay gleanable.

Reported by another session that hit it in `one_offs/icd10cm`, worked around it
with a symlink, and wrote up the repro rather than fixing it in someone else's
repo.

Smaller, and in the same spirit: winnow's own documentation carried three
mutually inconsistent corpus measurements — 314/692 in the module and the help
text, 314/427 in the skill, against a live 333/444 — inside the flavour built to
catch a conclusion resting on a figure that has moved. Corrected, and the
load-bearing ones now carry the date they were measured, which makes the
staleness visible rather than impossible. Whether a measurement in prose should
be computed, asserted by a test, or merely dated is still open.

### Added

- Seeds candidates — the seeds recently-closed beads may have discharged ([a7cb076](https://github.com/outcomesinsights/seeds/commit/a7cb076264584dd424a8e1cde66aa26c8495a6fe))
- Give resolve-seeds-from-beads a sweep mode ([a620361](https://github.com/outcomesinsights/seeds/commit/a620361ec901756226f08cfd68a61c7040eb0432))

### Fixed

- Convert underscores in the project slug, as Claude Code does ([8c61e10](https://github.com/outcomesinsights/seeds/commit/8c61e10530f30a4181138066b9f1a4462ef7870e))
- Correct three stale, mutually inconsistent corpus measurements ([548b741](https://github.com/outcomesinsights/seeds/commit/548b7418a9ea6f47de3fa7da7b36ee040a756a90))
- Allow "shaped" as prose in the reference validator ([85539cd](https://github.com/outcomesinsights/seeds/commit/85539cd2c17af890dcf593a9cea9062a8c5b5475))
- Resolve the hooks dir from the git dir, not --git-path ([0106a93](https://github.com/outcomesinsights/seeds/commit/0106a933aa2c7b687547f8851e565af2af12edf1))

## [0.7.0a6] - 2026-09-13

**Not a public release** — an internal alpha on the `0.7.0` branch, as every
0.7.0aN is. `main` is still the 0.6.x line and nothing is on PyPI.

The headline is a refusal. Writing a seed body through a double-quoted shell
word silently corrupts it: every POSIX shell substitutes backticks and
`$expansions` before seeds runs, so a body reading `` Prefer the `echo X` verb ``
is stored as `Prefer the X verb`, with no error anywhere and no way for seeds
to tell. It is also arbitrary execution — a body quoting a destructive command
runs it. Six incidents over three months across four repos, two of them silent
content loss discovered later; 44% of the 1,904 seed bodies on the machine this
was measured on contain a backtick.

`--content-file`, `--content -` and a line in `prime` all existed already and it
kept happening, because each needed the agent to already know to choose the safe
route while the punishment for not choosing was silent. So `--content` now
REFUSES a body that spans lines and names the safe routes in the error, which
teaches at the moment of the mistake rather than in advance.

That fix is deliberately in the package rather than in anyone's configuration,
which is this repo's first recorded trellis: **guidance an agent needs in order
to use seeds correctly must ship in `prime`, `--help` and error text, because a
CLAUDE.md or memory file reaches exactly one machine and seeds runs on many.**
Fourteen trellises already exist in five repos that merely use seeds; the repo
that built the feature had none.

### Added

- Refuse a multi-line body through argv, and teach why in-package ([9c8bbd3](https://github.com/outcomesinsights/seeds/commit/9c8bbd3ab4d4b8add7b4026651940b12894cc420))
- Sync via the Dolt remote; stop tracking the JSONL ([166a562](https://github.com/outcomesinsights/seeds/commit/166a5623de62226377a2c934424d6152c5843f4d))

### Documentation

- The -F warning covers any code-shaped query, not just refs ([4cd68f5](https://github.com/outcomesinsights/seeds/commit/4cd68f501bd263b3a6f05de6234248d7e94d4ff1))

### Tooling

- Track the gate declaration so a fresh clone is not silent ([7c0f834](https://github.com/outcomesinsights/seeds/commit/7c0f8347cfa8a4449c7240413bbc0cdc25ba429c))
- Adopt the standard local gate recipes ([5779ed7](https://github.com/outcomesinsights/seeds/commit/5779ed748c0e5cac08cdffa1b05a6cb5ee173c64))

## [0.7.0a5] - 2026-09-11

**Not a public release.** Like every 0.7.0aN, this is an internal alpha on the
`0.7.0` branch: `main` is still the 0.6.x line, nothing here is on PyPI, and the
only consumers are this machine's own stores via a pinned flake input. The
format is still being exercised, which is the point.

Everything in a5 was found by USING a4 across 21 stores, and every one of the
four came from another session hitting it rather than from testing here.

Two are the store defending itself against its own tooling. `seeds normalize`
now refuses a dirty store and prints the exact path-scoped `git commit -- …`,
after three sessions each nearly swept somebody's uncommitted seed into a
commit labelled "reformat, not an edit" — and one of them showed that checking
the tree is clean at the START is not enough, because a stranger's seed landed
a minute into its run. And an unreadable seed is now a message naming the file
and pointing at `seeds check`, where five commands previously died with a
traceback on a single malformed file.

Two are routes that did not exist. `seeds update <id> --append -` reads a body
from stdin, which closes the mechanism behind the daily drift: agents built long
seeds with `seeds create` and then `cat >>` straight into the file, bypassing the
writer entirely, so a store normalized in the morning wanted a pass by evening
with no stale file involved. And `seeds search -F` matches a pasted reference
as literal text — the store holds `\[[clc-97e]\]`, which as a regex reads
`[clc-97e]` as a character class and returned two confident hits that mentioned
the reference nowhere.

### Added

- -F matches a reference as text, not as a regex ([7dc8210](https://github.com/outcomesinsights/seeds/commit/7dc821087a4d76df55c5b1614641b293d7cc04ca))
- --append reads stdin, and prime says to use it ([3a72c1e](https://github.com/outcomesinsights/seeds/commit/3a72c1e10ad3ade23236b54188a90787cf7c738d))

### Fixed

- An unreadable seed is a message, not a traceback ([f3dad23](https://github.com/outcomesinsights/seeds/commit/f3dad23aa6b271ac2f962e71cf385e1dad93bab9))
- Refuse a dirty store, and name the files to commit ([b34b922](https://github.com/outcomesinsights/seeds/commit/b34b922ab5de5ccbac64f972d1fa727c929f491a))

## [0.7.0a4] - 2026-09-10

**The store stops being able to hold a seed that a formatter rejects.** a2 made
the store a fixed point of mdformat and a3 corrected how it spells things; a4
removes the last exception, which was the writer opting a body out of formatting
altogether. That exception is now empty on every store measured — 0 bodies,
down from 4 reported and 3 genuine.

Both bodies it existed for are fenced at the source instead. A fork's git
conflict markers: `=======` is also a setext heading underline, so unfenced they
read as a heading and a formatter returns `# \<<\<<\<<< database`. And an
unfenced YAML sample — a label, a `---`, the sample, a `---` — parses as a
heading whose text is the whole sample, which formatting joins onto one `## …`
line. The tell there is the SPAN, not the content: markdown-it reports a
five-line heading, and nobody writes one of those.

The detector for that exception was also over-reporting. It fired on any body a
formatter would change, which includes one an older seeds wrote and nobody has
normalized — calling a merely stale file "stored exactly as it came, because
formatting would change what it means". Three quarters of the evidence that
prompted this release was that mislabel.

### Fixed

- Fence the fork block and the mislabelled setext block ([afbccb1](https://github.com/outcomesinsights/seeds/commit/afbccb1f11caaf9b7e69ea75415ffbd40d0c9f28))
- Body-kept-verbatim was naming files that are merely stale ([a3d43ea](https://github.com/outcomesinsights/seeds/commit/a3d43ea7437186a0a01baf3b4a0f0463b8a545e6))
- Sanitize the environment for the `bd` seam too ([1f4e9f0](https://github.com/outcomesinsights/seeds/commit/1f4e9f09f34bb40201391197c82a9e0f0ddd8183))
- Judge a numeric id reference like every other one ([6dceddd](https://github.com/outcomesinsights/seeds/commit/6dceddd8f38d1f1171f657011ae9ba275e7df205))

## [0.7.0a3] - 2026-09-09

**Everything a2 got wrong about agreeing with the ecosystem, found by using
it.** a2 made the store a fixed point of mdformat; a3 is what a day of running
it against real repos and a second machine turned up.

Three of the fixes are one shape: seeds writing a spelling no other tool
writes. Scalars were quoted where a YAML emitter leaves them plain, and
quoted the wrong way where it quotes — 16 of 49 shapes disagreed, and the
reader had to learn what the writer now emits or seeds would have written
files it could not read back. `seeds search` learned to read the formatter's
escapes rather than seeds undoing them, since undoing them only churns
against the next run.

The other two are data. `seeds check --smells` could not see a body the writer
had kept verbatim — the check compares a file against a render of itself, and
such a file renders to exactly its own bytes, so it was blind to the one case
it was documented as covering. And `seeds convert` dropped the legacy
`questions` table wholesale: fine wherever 0.6's `import` had run, silent data
loss for a store that never reached v2. Two such stores on this machine held
nine answered questions between them.

### Documentation

- The yes/no group, and the right reason for quoting it ([9c31bc3](https://github.com/outcomesinsights/seeds/commit/9c31bc3923f799869034eac0fe89f4a500324af3))
- Name the verification command, and scope it to the store ([0f73415](https://github.com/outcomesinsights/seeds/commit/0f73415c61f7321743ce96d51270136940c3cc8b))

### Fixed

- The v1 refusal now names a path that can actually be walked ([215819d](https://github.com/outcomesinsights/seeds/commit/215819d67924300b1722e00fc29c6dae092baf36))
- Translate the legacy questions table instead of dropping it ([4b112b5](https://github.com/outcomesinsights/seeds/commit/4b112b5e73419b8040635bc426c52fb6ee7cebd6))
- Stop over-quoting plain scalars, and read what that emits ([5fb8d50](https://github.com/outcomesinsights/seeds/commit/5fb8d5017fe3faf264db5856a7ff6e93a9b362df))
- Name a body the writer kept verbatim ([6b9999c](https://github.com/outcomesinsights/seeds/commit/6b9999cab12ce35635721a19e3c1fc628ad12d14))
- Emit the scalar quoting PyYAML does ([4582b43](https://github.com/outcomesinsights/seeds/commit/4582b430354e9c3c419018e9a85497e41399595c))
- Satisfy mypy on the formatter path, and reject a bad extensions key ([8d13ec1](https://github.com/outcomesinsights/seeds/commit/8d13ec1d08316177a803190701a0798435c17cfc))

## [0.7.0a2] - 2026-09-09

**An alpha, so the store's format can be exercised before it is frozen.**
0.7 replaces the SQLite database and its tracked JSONL with one markdown file
per seed — git is the store, `seeds check` is the verifier, and there is
nothing left to sync. a2 adds the half that 0.7 had not reckoned with: the
store now lives in the working tree, where every formatter in the repo can
reach it.

It reached it. A `prettier --write` over a repo left 54 of 1,324 seed files
across 13 stores unparseable, in two ways nobody had predicted — a body-less
file's trailing blank line stripped, and a `resolution:` scalar re-quoted from
double to single. Both are fixed in the WRITER rather than by loosening the
reader, because a store whose canonical form disagrees with the ecosystem's
default formatter re-dirties itself on every run. The writer now formats every
body with mdformat as it writes it, so a `mdformat .` over the repo is a no-op
on `.seeds/` instead of a churn of every file — verified over all 1,324.

Formatting a body reshapes unfenced literal text, so the writer fences its own:
agents write nearly every seed body and there is nobody standing by to be asked.
Where fencing cannot save a body, it is stored exactly as it came.

### Added

- Leave a converted store canonical, and cover two more escapes ([2ed3b03](https://github.com/outcomesinsights/seeds/commit/2ed3b038f6129f9620a77d4b555050d49d843b72))
- The writer fences its own literal text ([848609d](https://github.com/outcomesinsights/seeds/commit/848609d4c4a6babf0268b6d666cb52bc9f9f7fe4))
- Seeds normalize rewrites the store in canonical form ([d91fa23](https://github.com/outcomesinsights/seeds/commit/d91fa233df7457e1b826e09e6d7c18fd653251bc))
- Tell agents to fence anything that must stay verbatim ([435e82c](https://github.com/outcomesinsights/seeds/commit/435e82cd97c64a20e669fc9fd0ff089f3d7d8543))
- The writer formats every body with mdformat ([17c3c8c](https://github.com/outcomesinsights/seeds/commit/17c3c8c34de30b788e382560d4a94c68a2773b78))
- Give `seeds create` --content-file and --content - ([c63d487](https://github.com/outcomesinsights/seeds/commit/c63d4870a5dbf89d76d61603ab67dd63b1f4beb7))
- Add `winnow` — judge the verb's candidates and present findings ([355826a](https://github.com/outcomesinsights/seeds/commit/355826ab61d395e30b4e56684f0f67c41d65bfe0))
- Add the `glean` skill — judge and present what a session worked out ([4c12668](https://github.com/outcomesinsights/seeds/commit/4c126689b4e8bd0b03ece4ac5b8fa00294b4f8ce))
- Add the `cutting` skill for context-carrying topic capture ([d1558ae](https://github.com/outcomesinsights/seeds/commit/d1558ae545e7d5fb79ebdbf53b1c7afafe606805))
- Add the `seeds winnow` verb — corpus audit of the thinking ([bc24b17](https://github.com/outcomesinsights/seeds/commit/bc24b17cbcfa268ac5642265ac2b7dba9c921135))
- Add the `seeds glean` verb — candidates from a session transcript ([53d6a3f](https://github.com/outcomesinsights/seeds/commit/53d6a3f86dc1ed3c911d23d7820db094e6e1bb55))
- Flag a seed body rewritten in place with a frozen updated_at ([86c99e5](https://github.com/outcomesinsights/seeds/commit/86c99e5a06e2b9f4a7f807ffc2f673259e5ff480))
- Split a multi-line legacy title, and state the body's blank-line rule ([abb70fd](https://github.com/outcomesinsights/seeds/commit/abb70fdee1cc6f00f29daca4ab7c546908b79d56))
- Differential harness proving 0.7 storage costs no behaviour ([5422856](https://github.com/outcomesinsights/seeds/commit/54228561a1a5be6699eb4c17b651d7816995a93b))
- Gate flake.nix against pyproject.toml's dependency list ([725d613](https://github.com/outcomesinsights/seeds/commit/725d61372419bf238a6f2f2b68e65b9ee3030948))
- Three smells for the store's format rules and its tooling ([b550f92](https://github.com/outcomesinsights/seeds/commit/b550f92b3c9c328e3195f3053d09dc24869767cf))
- Make the unconverted-repo message the migration UX (seeds-4co.18) ([e71aef0](https://github.com/outcomesinsights/seeds/commit/e71aef0fafdf44b8803287a2440971f40794174d))
- Stage the retired seeds.jsonl for deletion (seeds-4co.19) ([9c0fb46](https://github.com/outcomesinsights/seeds/commit/9c0fb462cb79456ce9ac10eaccfcb2c8f80fc739))
- Convert the design database to the seed-file tree ([6694f84](https://github.com/outcomesinsights/seeds/commit/6694f84259a8f266ac5792bd8b8f0d340a0de5f5))
- Add `seeds history`, a seed's evolution read out of git ([119c504](https://github.com/outcomesinsights/seeds/commit/119c5048edbf7d3a06628bdbb7b471c8791d3151))
- Point every command at the tree and delete the SQLite layer ([9ff40ed](https://github.com/outcomesinsights/seeds/commit/9ff40ed873768d3955fd0d5ab9e5feb192b20b7f))
- Add the tree-backed store and a read-only legacy SQLite reader ([e133fc7](https://github.com/outcomesinsights/seeds/commit/e133fc744da536b8edfbe4ac34a91d7ab072bb99))
- Add `seeds export --json`, a stdout pipe for the corpus ([0960c77](https://github.com/outcomesinsights/seeds/commit/0960c770cb23eb942ecd335b74dfc408bcdb2d10))
- Gate commits on seeds check, including the mass-rewrite shape ([cc1ee22](https://github.com/outcomesinsights/seeds/commit/cc1ee2285b762dc3fe6300e53b24abe7cd8c8b10))
- Add the smells tier and the comparison against git ([487d97d](https://github.com/outcomesinsights/seeds/commit/487d97db67fedd069299c995f61813651c0b1db4))
- Add seeds convert, the union-input converter ([2c4a4ed](https://github.com/outcomesinsights/seeds/commit/2c4a4ed186f215775dee828412dcbb8fb69693e1))
- Add seeds check, the violations tier ([a603938](https://github.com/outcomesinsights/seeds/commit/a603938f0cfdd09efc7197b5833274b25d1307b8))
- Add the seed-file reader/writer, the single door to .seeds/seeds/ ([a438564](https://github.com/outcomesinsights/seeds/commit/a438564eda1e0055484801c86c34a451fc4aefab))
- Delete the web UI ([8b760e2](https://github.com/outcomesinsights/seeds/commit/8b760e2458148f7674b4924ca102694c2efd74c6))
- Gate the CHANGELOG artifact, not just the generator ([a8ef784](https://github.com/outcomesinsights/seeds/commit/a8ef784604bc76a1647714b7d988f7843fadec86))

### Changed

- Declare ripgrep, which seeds search now needs at runtime ([3174b89](https://github.com/outcomesinsights/seeds/commit/3174b8972a6ad02e1c8e4a5f6ae1486053def1e7))

### Documentation

- A config above the store is shared state, and say so ([a03086b](https://github.com/outcomesinsights/seeds/commit/a03086b62d65d4d005e74be52d13a06e07acc680))
- List all seven shipped skills, and gate the list ([a110418](https://github.com/outcomesinsights/seeds/commit/a1104188a29369608df1ec15fe2686123080865f))
- Make seeds-to-beads write structured Source: lineage ([4328ca4](https://github.com/outcomesinsights/seeds/commit/4328ca42c2f76e4a6c8859fd7c97f48ae19b4433))
- Teach the cross-repo rg recipe, stop export over-claiming (seeds-4co.20) ([f28c596](https://github.com/outcomesinsights/seeds/commit/f28c59655724870ac3e33ef525207818814f901f))
- Mark the storage overhaul built and converted ([404a6b4](https://github.com/outcomesinsights/seeds/commit/404a6b493a6738104bfe2987b867b4fab7c312b5))
- Stop naming a function that no longer exists ([3468390](https://github.com/outcomesinsights/seeds/commit/34683904a74f77db4aaa72364f8a108845df57be))
- Point the command reference at the seed-file store ([2b17db5](https://github.com/outcomesinsights/seeds/commit/2b17db5be253371770e17642d62101f880a1f0b6))
- Drop the vestigial 'answers' relation type, and the six fixtures ([694b142](https://github.com/outcomesinsights/seeds/commit/694b1420f76b17aa744eeb341d50d901a4a66550))
- Rule empty bodies a smell, and give the prefix a home ([50b7646](https://github.com/outcomesinsights/seeds/commit/50b7646ca2386abf56b35c2dedf7f2058b84dc00))
- Freeze the on-disk storage format ([98a56ae](https://github.com/outcomesinsights/seeds/commit/98a56ae8e85bb1c5638aa8fbeee57ae55f6dbfb7))
- Settle ranked search, and fold three deletions into phase 5 ([861e6ac](https://github.com/outcomesinsights/seeds/commit/861e6ac08f3dc88602e64fb6f0d77b21cc7b2f7e))
- The storage overhaul plan, and settle the last five open items ([139847b](https://github.com/outcomesinsights/seeds/commit/139847b044fe8140649784199198eb48019b6411))

### Fixed

- Inherit formatter options from above the store ([0537b19](https://github.com/outcomesinsights/seeds/commit/0537b1992fe2513e4cbd03516fea938130a10251))
- Scalar quoting picks whichever form needs no escapes ([81fb86e](https://github.com/outcomesinsights/seeds/commit/81fb86ea400acc71a54f632e87b6faabc7c2bb3d))
- A body-less seed file ends at the closing delimiter ([5f5b36c](https://github.com/outcomesinsights/seeds/commit/5f5b36c20a41b1d46399ccae905142692d27ec97))
- Verify resolve-seeds-from-beads candidates against shipped code ([ade43d9](https://github.com/outcomesinsights/seeds/commit/ade43d9c507e85829368fee40d7213ffb0916066))
- Name the refusal cause instead of printing 0.6's traceback ([83b2265](https://github.com/outcomesinsights/seeds/commit/83b2265439119640b6c7d159d3e794a6dfbdb1f9))
- Read a legacy store missing an optional table as empty ([70e057a](https://github.com/outcomesinsights/seeds/commit/70e057a4e62722c7250b5726e5dd46228fa1df44))
- Bead the seed-lineage over-claim found in seeds-187's first real run ([e92a57b](https://github.com/outcomesinsights/seeds/commit/e92a57b698046868b6c566a165078896dfc62dee))
- Drop legacy 'answers' edges instead of crashing on them ([21a2b9e](https://github.com/outcomesinsights/seeds/commit/21a2b9e24228bd9109e4ac53f125fe391ea986fa))
- Confirm unknown bead refs with bd before rejecting them ([218c279](https://github.com/outcomesinsights/seeds/commit/218c27966f2dc459af1c20426db9a5b1ac3d3d9c))
- Exclude the seed store, which ruff started formatting on conversion ([56fcac6](https://github.com/outcomesinsights/seeds/commit/56fcac63868f11b3b8d6ea7723bea377ce2d7156))
- Make the converter assert it converted anything ([b2798fc](https://github.com/outcomesinsights/seeds/commit/b2798fc3988a983e01d60b6aabee0c5a8b545e26))
- Convert seeds-sdhc.1's floating supersede marker to a correction ([aeab343](https://github.com/outcomesinsights/seeds/commit/aeab3437b863a0ccb8645d78f587d2a4659fc6c7))
- Gate uv.lock against pyproject, and let Dependabot update it ([866086d](https://github.com/outcomesinsights/seeds/commit/866086dd9c2ccb5a4c66b7c4da78e2b397e21494))
- Restore the 83 titles clobbered by the attribution sweep ([1afc51c](https://github.com/outcomesinsights/seeds/commit/1afc51cdc59a5183e000308e1792ff44367f85b9))
- Regenerate uv.lock, stale since the mypy floor bump ([6b62a37](https://github.com/outcomesinsights/seeds/commit/6b62a37ae4b48c6c26fd50d03b3d423cdcec446a))

### Tooling

- Bump to 0.7.0a1 for the shakedown, and accept PEP 440 alphas ([c5d1628](https://github.com/outcomesinsights/seeds/commit/c5d162894717d60035b94e9c6cfd6ba765108c5f))
- One-off conversion-era audit of every store against its git history ([dfedd07](https://github.com/outcomesinsights/seeds/commit/dfedd07685b101da45b6c1fe43b762b4b87c12e9))
- Close seeds-4co.16, and correct my overclaim about canonical bytes ([0658fb9](https://github.com/outcomesinsights/seeds/commit/0658fb98b5af34c5cec0d1fd3d6fb39f4a6a4ad9))
- Resolve seeds-183 — cross-repo search is grep, and markdown serves it better ([43f173d](https://github.com/outcomesinsights/seeds/commit/43f173de52d4db94c4d709eb1a890d695d245c89))
- File the flake.nix dependency-mirror gap, resolve the web-UI seed ([1b292cf](https://github.com/outcomesinsights/seeds/commit/1b292cf480dfc4bebc0be139cda950f8db86bf7c))
- Update mypy requirement from >=2.3.0 to >=2.3.1 (#30) ([e789ac8](https://github.com/outcomesinsights/seeds/commit/e789ac8c1ab76d36911708e9f8f828ad6d0528ef))

## [0.6.0] - 2026-08-31

**This release is about failing loudly.** 0.5.0 stopped seeds destroying
deliberation silently; 0.6.0 stops it *losing* deliberation silently — and the
difference was found the hard way, by the project's first external bug report.

A user's sync had been broken for five weeks. An agent had written a seed type
the CLI does not accept directly into the JSONL, and the import aborted on that
line — so every record filed *below* it never reached the database, while every
record above it did. Nothing said so. `seeds doctor` reported healthy the entire
time, because its sync check compared file mtimes and never read the file. The
tool you run to ask "is my sync healthy?" was answering from a proxy that is
*anti-correlated* with this exact failure: a failed import leaves the JSONL
newer than the database, which is precisely the state it was calling clean.

Both halves are fixed. A record the import cannot read is now refused
**individually** and named — record number, id, failing field, reason — while
every other record lands, and the command exits non-zero so a script notices.
`doctor` no longer compares mtimes; it runs the same divergence check `sync`
does, so it is green exactly when `sync` would succeed rather than when a
timestamp happens to look right.

The type vocabulary that started it is open now. `seed_type` accepts any
string, `seeds update --type` fixes one, and `seeds retype` sweeps a typo across
the corpus. `SeedStatus` deliberately stays closed — status drives lifecycle
behaviour, so an unrecognised value there would break `ready`, `blocked` and the
resolve/defer/abandon transitions quietly rather than loudly.

### Breaking

- **Python 3.10 is no longer supported; the floor is 3.11.** 3.10 reaches
  end-of-life in October 2026, and seeds already required 3.11 in practice — it
  imports `enum.StrEnum`, so on 3.10 it had become an ImportError at startup for
  every command. ([6a70429](https://github.com/outcomesinsights/seeds/commit/6a7042910ff31c0f1b4983a5831199336b19fba2))
- **`seeds sync` refuses to flush** when it would change `.seeds/seeds.jsonl`
  while unrelated files are staged, rather than folding seed-database changes
  into whatever commit fires next. `--allow-mixed-stage` overrides.
  ([00ed416](https://github.com/outcomesinsights/seeds/commit/00ed4165ec26ce5edcfc22053e2ba119f886715e))
- **`seeds answer` refuses to overwrite a prior answer** instead of silently
  replacing it. ([89e6db0](https://github.com/outcomesinsights/seeds/commit/89e6db04590a19308f46ded9bc8594bcede20395))

### Upgrading

`seeds import` and `seeds sync` now **exit non-zero when any record was
refused**, where previously an unreadable record raised a traceback and stopped
the file. Scripts that treated a zero exit as "everything imported" were already
wrong — they just could not tell. If a sync starts reporting refusals, the
records it names have never been in your database; fix them in the JSONL and
re-run. `seeds doctor` now surfaces the same records before an import is run.

### Added

- Accept `seeds update` content from a file or stdin — `--content-file PATH` and
  `--content -` — so a long body no longer has to be quoted through argv
  ([d842efc](https://github.com/outcomesinsights/seeds/commit/d842efcaa02d7a991ece88a57305714186da68d4))
- `seeds retype --from X --to Y` bulk-remaps one seed type to another
  ([d21f7ba](https://github.com/outcomesinsights/seeds/commit/d21f7badc41aefe63db5551dc9a6f1cc5f18cb68))
- `seeds update --type` — a seed's type is no longer write-once
  ([c00bed0](https://github.com/outcomesinsights/seeds/commit/c00bed0b2ddc3ccdbaa9aff4da24c61693709dc2))
- The `seed_type` vocabulary accepts arbitrary strings
  ([15d3a6c](https://github.com/outcomesinsights/seeds/commit/15d3a6c3abf06469362f217490ac067e226dbdae))
- The bundled seeds-to-beads skill consults you before writing a bead;
  `--autonomous` opts out
  ([83e5f3c](https://github.com/outcomesinsights/seeds/commit/83e5f3c200f3c3f6e9ecbbf5fff4935a82acbb9f))
- `just changelog-coverage` gates a release on per-commit coverage rather
  than a count: every commit in the range must either render in the notes or
  match a deliberate skip rule in `cliff.toml`, and it names the ones that do
  neither. Replaces the count-based `changelog-audit`
  ([ac1cdc9](https://github.com/outcomesinsights/seeds/commit/ac1cdc9618f3258fdf1bc8fcbb6a4ee1fa6e6cad))

### Changed

- Python floor raised to 3.11 — see Breaking
  ([6a70429](https://github.com/outcomesinsights/seeds/commit/6a7042910ff31c0f1b4983a5831199336b19fba2))

### Fixed

- A malformed record is refused individually instead of aborting the import, so
  records below a bad line still land
  ([0c58123](https://github.com/outcomesinsights/seeds/commit/0c58123f006788a64daa9540d0a7d87748e8a265))
- `seeds doctor` agrees with `seeds sync` by construction, and names the record
  that breaks an import
  ([55bf114](https://github.com/outcomesinsights/seeds/commit/55bf1142d5e4a127060755bc0797c6501baff73d))
- `doctor` compares JSONL against the database instead of mtimes, and fails on
  divergence ([1600c37](https://github.com/outcomesinsights/seeds/commit/1600c372592dfd2a52b20c6d98d5ce6781033743))
- The divergence refusal no longer asks for a whole seed body through argv
  ([ccee855](https://github.com/outcomesinsights/seeds/commit/ccee8555fb2557b498b5d09779bfcc355e64a906))
- The divergence guard's guidance can now actually satisfy the guard
  ([54057b1](https://github.com/outcomesinsights/seeds/commit/54057b1546fa8b9c81b364cd97b3ab7823b86723))
- The content guard prints remediation for the command that raised it
  ([f6f010f](https://github.com/outcomesinsights/seeds/commit/f6f010f8e0eae581cb9ff6611e81483bd74c7cbf))
- A fresh clone is pointed at `seeds import` instead of being sent in a circle
  ([5589268](https://github.com/outcomesinsights/seeds/commit/5589268c02c7fd0045aeac25a8d1854bc02d0c29))
- Hyphenated queries search — FTS5 syntax characters are quoted
  ([46c63b8](https://github.com/outcomesinsights/seeds/commit/46c63b8883a7186b47474a03ceec9c56ece69159))
- `cliff.toml` no longer silently drops unhandled commit types
  ([e8320d2](https://github.com/outcomesinsights/seeds/commit/e8320d20c98d92a4bf413767d17f4732d79187f8))
- `cliff.toml` skips `docs(seeds…)` alongside `chore(seeds…)`, so edits to
  this repo's own seed database stop rendering as user documentation
  ([841a4dc](https://github.com/outcomesinsights/seeds/commit/841a4dc637f2e9cd9f95a43d0c34a1a149ee70c6))
- The release changelog uses an explicit tag range instead of
  `git-cliff --unreleased`, which dropped commits after a merge
  ([7cad77f](https://github.com/outcomesinsights/seeds/commit/7cad77f2bd4b6223ab52aa81042e487d30a614ee))
- Git test fixtures are sandboxed so they cannot poison the real repository
  ([3919c00](https://github.com/outcomesinsights/seeds/commit/3919c006760adbd72fdbccf40f73984acabaf096))
- The test sandbox has git, and two tests no longer assume a git checkout
  ([859aacd](https://github.com/outcomesinsights/seeds/commit/859aacd1882a7caaee4abb2001e98dd3efe8c300))

### Documentation

- Document the new content inputs and per-record import refusals; repair the
  changelog link references, which stopped at v0.3.3
  ([827a028](https://github.com/outcomesinsights/seeds/commit/827a0284d7b1f970d2d96a99daac310060fb70bf))
- Point the release checklist at `just bump-version`, which covers the two
  plugin manifests the old wording omitted
  ([161622b](https://github.com/outcomesinsights/seeds/commit/161622b9985998e4667e26b8c73746cf13351702))
- Split the global-CLI refresh by install method — `which seeds` decides
  between the nix profile and a `uv tool` install, since the nix profile
  precedes `~/.local/bin` on PATH and silently shadows the other
  ([260bc53](https://github.com/outcomesinsights/seeds/commit/260bc53c16f27e8fda73f48b70ed7f089224349e))
- Document `seeds import`, round-trip sync, and the fresh-clone path
  ([6336416](https://github.com/outcomesinsights/seeds/commit/6336416760a31d1af3138c8735643f2d46049c1c))
- Document the open type vocabulary, `update --type`, and `retype`
  ([a72ab29](https://github.com/outcomesinsights/seeds/commit/a72ab29fd1c41df645bc0f320e8db64ca8adc2a3))

<!-- Deliberate omissions from this section, so the release gate can tell them
     apart from work that went missing. See `just changelog-section`. Entries
     git-cliff put under Documentation or Tooling are pruned freely and need no
     marker; everything else does. -->

<!-- changelog-omit: 194cd3e superseded inside this release — 6a70429 raised the
     Python floor to 3.11, which retires the py310 ruff target-version that
     commit set, so it describes a state no released version was ever in -->

## [0.5.0] - 2026-08-10

This release is about one thing: **seeds now refuses to destroy deliberation
rather than doing it silently.** Four commands that previously succeeded can
now exit non-zero — every one of them at a moment where the old behaviour lost
work without saying so. That is why the minor version moves.

The headline is `seeds sync`. It imports, then rewrote the JSONL wholesale from
the database **without ever reading the file it was about to overwrite**. So a
routine sync could erase deliberation that was on disk and never in any
database — no clock skew required. The clearest case: machine B appends and
pushes; machine A appends later without pulling; a human resolves the git
conflict *in B's favour*; A runs `sync`; the import correctly skips B's line
and the export then overwrites the file with A's version. B's text is gone and
the human's explicit resolution is reverted, reported as `1 skipped` — which is
what every *unchanged* seed prints. The export now reads the file first and
refuses on divergence.

Timestamps were the second half. Records carried their `updated_at` verbatim
from the file, so a future-dated record became **permanently** authoritative:
every later local edit stamps `now`, which is *earlier*, so the poisoned record
out-ranked real work forever and each import destroyed whatever had been typed
since. Records dated beyond a small skew tolerance are now refused outright, and
a timezone-naive timestamp no longer aborts an import mid-file.

`seeds update -c` got the same treatment at a smaller scale: one character from
`-a`, it replaced a seed's whole body with no warning. It now refuses once a
seed has accumulated deliberation, unless you mean it.

### Breaking

- **`seeds sync` / `sync --flush-only` refuse to overwrite divergent JSONL.** Pass `--allow-divergence` to discard the on-disk content deliberately ([bfb518e](https://github.com/outcomesinsights/seeds/commit/bfb518ec98804e9af3d197ebef601fc985ba64cf))
- **`seeds import` refuses records dated more than 5 minutes in the future.** They are reported, and the database is left unchanged ([0a867dd](https://github.com/outcomesinsights/seeds/commit/0a867dd01ef44d43602b94353497d66b5db607e7))
- **`seeds update -c` refuses on a seed that has been edited.** Use `-a` to append, or `--replace` to discard on purpose. Note `--replace` does not erase anything — the old body survives in git history ([03f3af3](https://github.com/outcomesinsights/seeds/commit/03f3af324be5acbef88200edad0dc5b5e8102327))
- **`seeds create` / `update` now reject unknown base36 ID references.** Hash-shaped references like `seeds-zq4x` were previously invisible to the hallucinated-ID check, which is the scheme every new ID uses. `--allow-unknown-refs` still overrides ([fd778ed](https://github.com/outcomesinsights/seeds/commit/fd778edd3632d058ef3a4556aa3e20c9eaab7b8a))

### Added

- `--add-tag` / `--remove-tag` on `seeds update`, both repeatable. Removing a tag a seed does not carry is a silent no-op reporting the count, so a typo shows as "0 removed" rather than failing mid-batch. Wholesale `--tags` is unchanged ([d7d678b](https://github.com/outcomesinsights/seeds/commit/d7d678b3d41751f19d5268ae9f34d3b03ea08c2c))

### Fixed

- Bead IDs count as known references in seed bodies. Beads share the `seeds-` prefix, so every legitimate bead citation previously failed seed creation and had to be worked around with `--allow-unknown-refs` ([e2f7b64](https://github.com/outcomesinsights/seeds/commit/e2f7b6472feac64ee0df4471d6c94421bddaf075))

### Changed

- `seeds suggest --json` emits compact JSON. The flag's purpose is agent piping, where indentation is tokens the model pays for — 21% smaller on a live query. Pipe through `jq` to read it ([c20d7db](https://github.com/outcomesinsights/seeds/commit/c20d7db32e5a84e093cad24e9f34265c83feff0f))

## [0.4.0] - 2026-07-27

This release makes seeds installable with **Nix**, and finishes the base36 ID
transition that 0.3.5 began by removing the one command that could undo it.

The minor version moves for the first time since 0.3.0. The 0.x convention
here is that features ship as patch bumps, so `0.4.0` is a deliberate signal
rather than a routine increment: a command has been **removed**, and anyone
scripting against `seeds migrate-ids` will break.

`flake.nix` means `nix run github:outcomesinsights/seeds` works with no
install at all, and Nix users can pin seeds as a flake input instead of
hand-writing a derivation. It also exposes an `overlays.default` for
home-manager configs, a `devShells.default` giving contributors a pinned
Python + uv + ruff toolchain, and a `checks.default` that runs the test
suite. Tests deliberately live in `checks` rather than gating the package,
so consumers building from source don't pay for a full pytest run. A CI job
builds the flake on every push — an untested flake is a broken promise.

The headline fix is a data-integrity bug in `rename-prefix`. It decided which
IDs to rename with a numeric-only shape test written when every ID was
sequential. Base36 includes `0-9`, so a hash like `seeds-060` parsed as a
number and was renamed while `seeds-k3n7` was skipped — same scheme, opposite
outcome, decided by the random content of the hash. On a real database that
left a **split-prefix state**: some seeds renamed, hash-ID seeds stranded
under the old prefix, while the configured prefix reported the new one. Both
schemes are now renamed, and body references were taught base36 too.

**Breaking:** `seeds migrate-ids` is gone, with no deprecation shim. It
migrated hash IDs *to* sequential — backwards since 0.3.5 made base36 hash
IDs the standard. Because it detected work by testing whether an ID parsed
as a number, every base36 ID read as un-migrated, and a single one was enough
to renumber an **entire** database from 1. The migration was one-time, that
transition has concluded, and the command could now only do harm.

### Added

- Add flake so seeds is installable via Nix ([fa8dbb8](https://github.com/outcomesinsights/seeds/commit/fa8dbb872ed69bb177d523ba7d66634e110b087d))

### Fixed

- Rename-prefix must rename base36 hash IDs, not just numeric ones ([16b814d](https://github.com/outcomesinsights/seeds/commit/16b814d5bdcbde5592e894e59c181376020e5901))
- Drop x86_64-darwin, which nixpkgs 26.11 removed ([86790ae](https://github.com/outcomesinsights/seeds/commit/86790aee13806184dad6ff7a2f4f21ee4501eedd))

### Removed

- **Breaking:** remove migrate-ids and migrate_to_sequential_ids ([5cab711](https://github.com/outcomesinsights/seeds/commit/5cab7115832e2c100b458ea152aef9f0d8b8e75c))

### Tooling

- Add nix job so the flake can't silently rot ([1426a9f](https://github.com/outcomesinsights/seeds/commit/1426a9f5e173e90067043475f82130e7906f9232))
- Don't let `--all-systems` attempt cross-arch builds ([70151c7](https://github.com/outcomesinsights/seeds/commit/70151c74e078eaff1dc8ffc3496f45d65ade4587))

## [0.3.5] - 2026-07-17

This release changes how new seed IDs are minted: from a sequential counter
(`seeds-1`, `seeds-2`, …) to short, collision-resistant **base36 hash IDs**
(`seeds-k3n`), adopted whole-cloth from beads. The sequential scheme derived
each next number by scanning the local store, so the same git-backed repo
worked from two machines could mint the same ID on each and collide when the
JSONL merged; hash IDs need no shared counter, so that whole class of
collision is gone. Existing IDs are **grandfathered** — nothing is renumbered
and there is no migration. Suffix length scales with store size (3 characters
in a fresh store, 4 once it grows), keeping IDs as short and typeable as the
sequential ones they replace.

### Added

- Switch next_id() to base36 hash IDs (seeds-mlj) ([5a8346a](https://github.com/outcomesinsights/seeds/commit/5a8346a3587cd673e87ff58b0e7237e09a52e9e4))
- Add base36 hash-ID generator module ([9e5ca96](https://github.com/outcomesinsights/seeds/commit/9e5ca9669229016cde716fdcf6ed7001e2860dd2))

### Fixed

- Recover_prefix_from_id handles base36 hash IDs (fresh-clone bootstrap) ([ca89711](https://github.com/outcomesinsights/seeds/commit/ca89711b4eaefcc29ac2d7c057137e76beb0a25a))

## [0.3.4] - 2026-07-16

This release adds a new output mode: turning a matured seed into a *trellis*.

`seeds trellis <id> --to <file> --as "<principle>"` distills a resolved seed's
deliberation into one crisp, bounded principle and writes it — with a two-way
provenance link — into durable, always-on project context such as `CLAUDE.md`
or `README`, then resolves the seed. A trellis is a load-bearing principle
you want every future session steered by; it lives in the context the agent
runtime injects each session, not in anything seeds surfaces internally. A
companion `seeds:trellis` skill supplies the language judgment — distilling the
one-line principle and advising the target file — and fires when you say
"promote this" or "make this a trellis". The verb's bookkeeping stays
deterministic (a provenance bullet under a `## Principles` section, a
`trellis` tag, and resolution), and README and CLAUDE.md explain when to
reach for it.

This release also **drops Python 3.9** (end-of-life; `requires-python` is now
`>=3.10`) and refreshes the dev toolchain — mypy 2.3, pytest 9.1, ruff 0.15.22,
and pre-commit 4.6.

## [0.3.3] - 2026-06-24

This release rounds out the seeds↔beads workflow and makes JSONL import a
first-class, round-trippable operation.

On the workflow side, the bundled skills now carry intent in both directions.
`seeds-to-beads` records the *why* behind each bead — locked decisions and their
rationale, verbatim stakeholder voice on subjective calls, and seed lineage —
and suggests a short efficacy note to capture when the work is done. A new
`resolve-seeds-from-beads` skill closes the loop: after an implementation
session it reconciles what actually shipped back into the originating seeds,
captures that efficacy note, and resolves them.

On the data side, `seeds import` lands with last-write-wins upsert semantics, a
fresh-clone bootstrap, and prefix recovery, so a seeds database can be rebuilt
from its JSONL export and synced round-trip without drift.

### Added

- **`seeds import [PATH|-]` with round-trip `seeds sync`.** Import seeds from a
  JSONL file or stdin; export and re-import are now lossless, enabling
  backup/restore and cross-clone sync.
- **Fresh-clone bootstrap + prefix recovery on import.** A freshly cloned repo
  with only its JSONL export can reconstruct a working database, recovering the
  project's seed-ID prefix.
- **Last-write-wins upsert for import.** Re-importing reconciles by `updated_at`
  and reports an `ImportResult` summary instead of duplicating or clobbering.
- **Executor intent in the `seeds-to-beads` skill.** Converted beads now record
  locked decisions + their rationale, verbatim stakeholder voice, and seed
  lineage — separating motivation from constraints.
- **Efficacy note suggested at seed resolution.** `seeds-to-beads` now proposes
  a short qualitative note (tweaking needed? planning-miss vs inherent unknown?)
  to capture when the originating seed is resolved.
- **New `resolve-seeds-from-beads` skill.** The symmetric bookend to
  `seeds-to-beads`: reconcile deliberation against what shipped, capture the
  efficacy note, and resolve the seeds.

### Documentation

- Added the intent-debt investigation and feedback-response notes under `docs/`.

### Tooling

- Beads now exports `issues.jsonl` on commit via a hook.
- Relocked ruff (0.15.14 → 0.15.16); raised the requirement floor to >=0.15.15.

## [0.3.2] - 2026-06-04

A correctness release for the Claude Code skills installer. `seeds skills install` now guarantees the plugin ends up *enabled*, so the bundled `seeds:*`
skills actually load in new Claude Code sessions — previously the plugin could
install but sit disabled, silently contributing nothing. Clean package builds
are restored, and the version is now single-sourced so the CLI and the plugin
manifests can no longer drift apart.

### Fixed

- **`seeds skills install` now enables the plugin.** The command registered the
  marketplace and installed the plugin but never enabled it, so it could remain
  `disabled` in `~/.claude/settings.json` and load none of its skills. It now
  runs `claude plugin enable` on every install/update. A new `--reinstall`
  (alias `--upgrade`) flag refreshes the marketplace from source and replaces a
  stale cached copy after the seeds CLI itself is upgraded.
- **Clean wheel builds.** A redundant hatchling `force-include` re-mapped the
  bundled plugin files to wheel paths already provided by `packages`, so any
  build from a clean cache failed with a "same path" collision. Removing it
  fixes `uv build` / `uv tool install`.
- **Beads pre-commit hook.** Set `BD_GIT_HOOK=1` in the pre-commit entry to
  avoid a `.git/index.lock` race during beads' auto-export.

### Tooling

- **Single-sourced the package version.** `pyproject.toml` now derives the
  version from `src/seeds/__init__.py` (hatchling dynamic version); the two
  plugin manifests are kept in lockstep by `just bump-version`, guarded by a
  test that fails the build on drift. Previously the version lived in four
  hand-edited places and had already drifted (plugin manifests at 0.2.0 while
  the CLI was 0.3.1).

## [0.3.1] - 2026-05-27

First Claude Code skills shipped with seeds. The new `seeds skills install`
command registers a bundled local marketplace and installs the `seeds` plugin
under the `seeds:*` namespace (mirroring the `beads:*` pattern). Two
prompt-macro skills ship in this release; see `seeds-152` and its sub-seeds in
the seed database for the deliberation that produced them.

### Added

- **`seeds skills install`** — registers the bundled Claude Code plugin
  marketplace and installs (or updates) the `seeds` plugin under the user
  scope. Idempotent; safe to re-run after `uv tool upgrade seeds`.
- **`seeds:feedback` skill** — prompt-macro that frames the next user message
  as feedback on the agent's prior turn, then has the agent invite further
  questions, comments, or criticisms exactly once. Per the deliberation that
  produced it, the closer's value comes from being user-initiated; the skill
  explicitly scopes the invitation to the single reply being generated rather
  than installing it as ongoing agent behavior.
- **`seeds:seeds-to-beads` skill** — prompt-macro for converting deliberated
  seeds into a set of beads suitable for execution by a Sonnet-based agent.
  Encodes principles for separating actionable scope from context, embedding
  content templates in bead descriptions, writing mechanical acceptance
  criteria, and setting explicit dependencies.
- **Claude Code plugin tree** under `src/seeds/plugin/` — `seeds-marketplace`
  - `seeds` plugin manifests for local distribution. Bundled with the Python
    package via Hatchling's `force-include`.

### Documentation

- README section describing the Claude Code skills and the install command.

## [0.3.0] - 2026-05-18

Discovery and dedup primitives aimed at the recurring transcript-incorporation
workflow (see `seeds-142` in the seed database for the use-case write-up).

### Added

- **`seeds prime` digest** — appends counts, recently-updated seeds, active
  exploration, open questions, and top tag clusters after the static workflow
  text. Bodies are intentionally omitted; agents `seeds show <id>` for detail.
  Flags: `--no-digest`, `--digest-limit=N`.
- **`seeds suggest "<text>"`** — natural-language dedup query. Ranks existing
  seeds by FTS5 BM25 over title/content/tags/resolution, with multiplicative
  tag-overlap and recency boosts and a dynamic noise floor (drops hits below
  half the top score). Includes resolved/abandoned by default — the question
  is "does this idea exist in our deliberation history?", not "what can I edit
  right now". Flags: `--limit=N`, `--open-only`, `--json`.
- **`seeds list --since=<date>` / `--sort=updated|created`** — surfaces "what
  changed since X" as a first-class CLI primitive instead of forcing agents to
  derive it from `updated_at` timestamps inside seed bodies. Accepts ISO dates
  (`2026-05-08`), relative shorthand (`7d`, `2w`, `3m`, `1y`), and
  `today`/`yesterday`.
- **`seeds recent`** — thin alias for `seeds list --since=7d --sort=updated`.
- **Cross-reference validation on `seeds create` / `seeds update`** —
  rejects bodies that reference unknown `<prefix>-N` IDs (catches the
  hallucinated-cross-reference failure mode). Pass `--allow-unknown-refs` to
  override.

### Changed

- `seeds prime` command help reorganised: `suggest`, `search`, `recent` now
  sit alongside `ready`/`questions`/`deferred`/`blocked` in "Finding Work".

### Tooling

- Pre-push hook wired via pre-commit framework: runs mypy, ruff check, ruff
  format --check, pytest, plus beads pre-push. Matches the GitHub Actions
  lint+test jobs so CI on remote becomes the last line of defense rather
  than the first.
- ruff-pre-commit pin bumped v0.4.0 → v0.15.13 to match the local `uv` ruff
  version (the older pin disagreed with current isort defaults).
- Dev deps migrated from the deprecated `[tool.uv] dev-dependencies` field
  to PEP 735 `[dependency-groups] dev`.
- 359 tests (was 300).

## [0.2.1] - 2026-05-14

Configurable project prefix for seed IDs and supporting `rename-prefix`
improvements. This version was bumped in code but not tagged as a GitHub
release; its features shipped to users as part of v0.3.0.

### Added

- **Configurable project prefix** (`seeds-5at`) — `seeds init --prefix` and
  `seeds rename-prefix <new>` to change the prefix used on seed IDs after
  the fact. `seeds prefix` prints the current value.
- **`seeds rename-prefix --dry-run`** (`seeds-d7o`) — preview ID renames
  and body-reference rewrites without writing.
- **Body-reference rewriting** during `rename-prefix` — IDs mentioned inside
  seed titles/content/resolution are updated alongside the structural rename.
  Use `--no-rewrite-bodies` to skip.

### Documentation

- Added `docs/working-with-seeds.md` — primer + blog workflow.
- Clarified the design-database protection rule in `CLAUDE.md`.

## [0.2.0] - 2026-04-28

### Added

- **Typed relationships** between seeds (Phases 1 + 2): infrastructure +
  CLI/export/web wiring.
- **Sequential IDs** replacing random hashes, with migration of existing
  seeds.
- **Resolution field** to capture what happened when a seed is resolved.
- **Full-text search (FTS5)** across seeds and questions.

### Removed

- Deprecated `Question` / `QuestionStatus` and legacy DB columns.

### Tooling

- ruff lint cleanup, pre-commit hook wiring, beads hook shims to v0.61.0.

### Dependencies

- `click>=8.1.8`
- `flask>=3.1.3`

## [0.1.0] - 2026-02-27

Initial public beta release.

### Added

- **Seed lifecycle**: captured → exploring → resolved/abandoned/deferred
- **Quick capture**: `seeds jot` for minimal-friction idea capture
- **Hierarchical seeds**: parent/child organization with dotted IDs (e.g., `seed-a1b2.1`)
- **Blocking semantics**: seeds with unresolved children cannot be resolved
- **Attached questions**: first-class question objects with open/answered/deferred lifecycle
- **Tagging**: comma-separated tags with filtering support
- **Relationships**: bidirectional `seeds link` for loose coupling between seeds
- **JSONL export**: git-trackable export via `seeds sync --flush-only`
- **AI context**: `seeds prime` command for agent workflow injection
- **Navigation commands**: `seeds ready`, `seeds blocked`, `seeds deferred`, `seeds questions`
- **Experimental web UI**: `seeds serve` for read-only browsing of seeds and questions
- **Doctor command**: `seeds doctor` for installation health checks

[0.1.0]: https://github.com/outcomesinsights/seeds/releases/tag/v0.1.0
[0.2.0]: https://github.com/outcomesinsights/seeds/releases/tag/v0.2.0
[0.2.1]: https://github.com/outcomesinsights/seeds/compare/v0.2.0...v0.3.0
[0.3.0]: https://github.com/outcomesinsights/seeds/compare/v0.2.0...v0.3.0
[0.3.1]: https://github.com/outcomesinsights/seeds/compare/v0.3.0...v0.3.1
[0.3.2]: https://github.com/outcomesinsights/seeds/compare/v0.3.1...v0.3.2
[0.3.3]: https://github.com/outcomesinsights/seeds/compare/v0.3.2...v0.3.3
[0.3.4]: https://github.com/outcomesinsights/seeds/compare/v0.3.3...v0.3.4
[0.3.5]: https://github.com/outcomesinsights/seeds/compare/v0.3.4...v0.3.5
[0.4.0]: https://github.com/outcomesinsights/seeds/compare/v0.3.5...v0.4.0
[0.5.0]: https://github.com/outcomesinsights/seeds/compare/v0.4.0...v0.5.0
[0.6.0]: https://github.com/outcomesinsights/seeds/compare/v0.5.0...v0.6.0
[0.7.0]: https://github.com/outcomesinsights/seeds/compare/v0.6.0...v0.7.0
[0.7.0a2]: https://github.com/outcomesinsights/seeds/compare/v0.6.0...v0.7.0a2
[0.7.0a3]: https://github.com/outcomesinsights/seeds/compare/v0.7.0a2...v0.7.0a3
[0.7.0a4]: https://github.com/outcomesinsights/seeds/compare/v0.7.0a3...v0.7.0a4
[0.7.0a5]: https://github.com/outcomesinsights/seeds/compare/v0.7.0a4...v0.7.0a5
[0.7.0a6]: https://github.com/outcomesinsights/seeds/compare/v0.7.0a5...v0.7.0a6
[0.7.0a7]: https://github.com/outcomesinsights/seeds/compare/v0.7.0a6...v0.7.0a7
[0.7.0a8]: https://github.com/outcomesinsights/seeds/compare/v0.7.0a7...v0.7.0a8
[0.7.1]: https://github.com/outcomesinsights/seeds/compare/v0.7.0...v0.7.1
[0.7.2]: https://github.com/outcomesinsights/seeds/compare/v0.7.1...v0.7.2
[0.7.3]: https://github.com/outcomesinsights/seeds/compare/v0.7.2...v0.7.3
[0.7.4]: https://github.com/outcomesinsights/seeds/compare/v0.7.3...v0.7.4
[unreleased]: https://github.com/outcomesinsights/seeds/compare/v0.7.4...HEAD
