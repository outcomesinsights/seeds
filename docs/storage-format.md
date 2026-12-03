# The seeds on-disk storage format

**Status: frozen.** This is the normative description of `.seeds/seeds/<id>.md`,
the only store after the 0.7 storage overhaul.

It is frozen because phases 2, 3 and 4 of `plans/storage-overhaul.md` — the
reader/writer, `seeds check`, and the converter — are each an *independent*
implementation of this format. If they disagree, the converter writes files the
checker calls clean and the reader misreads. Nothing below is a suggestion, and
nothing below may be changed by a single implementation noticing it would be
convenient.

The deliberation is not repeated here. `plans/storage-overhaul.md` is the build
plan and carries the phase ordering and what is deliberately not being done;
`seeds-sdhc` and its children carry the arguments. This document is their
normative form.

## 1. Layout

```
.seeds/
  seeds/
    seeds-sdhc.md
    seeds-sdhc.3.md
    seeds-lcfa.6.1.md
    …
  seeds.jsonl        # frozen after conversion; see §11
```

Every seed is exactly one file. There is no index, no database, no manifest, and
no second copy of anything. The directory listing *is* the seed set.

**`.seeds/config.yaml` marks an initialized store** (§9), and so does a
`.seeds/seeds/` directory. **A missing `.seeds/seeds/` in an initialized store
is an empty store**, not an error. git does not track an empty directory, so a
store committed before its first seed has no `seeds/` in any clone or worktree
made from that commit. Readers treat the missing directory as zero files. The
first write creates it. `seeds init` still creates it, and never rewrites an
existing `config.yaml`.

One state overrides both markers: a `.seeds/seeds.jsonl` with no `seeds/` is an
unconverted pre-0.7 store. It is never an empty store, and every command names
`seeds convert` there (§11).

### 1.1 The path rule

```
.seeds/seeds/<id>.md
```

The filename stem is the id **verbatim, dots included** — `seeds-lcfa.6.1` is
stored at `.seeds/seeds/seeds-lcfa.6.1.md`. There is no escaping, no directory
nesting per level, and no transformation of any kind.

This is load-bearing. `seeds show <id>` computes the path by string
concatenation and performs a single file read; that property is the reason this
layout was chosen over every alternative, and any change that makes the path a
search instead of a computation breaks it.

Ids match `^[a-z][a-z0-9-]*-[0-9a-z]+(\.[0-9]+)*$` — a lowercase prefix, a
base36 token (or a grandfathered decimal one), and an optional dotted child
path. All-lowercase means the format is safe on case-insensitive filesystems.

**The filename carries identity and nothing else** (`seeds-sdhc.4`). Every other
structural fact — hierarchy, relationships, status — is stored in frontmatter
and cross-checked by `seeds check`. Deriving structure from a path is what sank
directory-as-state, and it fails the same way here: `seeds-lcfa.*.md` also
matches grandchildren, and excluding them means counting dots, which is parsing
structure back out of a name.

## 2. File anatomy

A seed file is YAML frontmatter followed by a markdown body:

```markdown
---
id: seeds-sdhc.4
title: Filenames carry identity only
status: resolved
type: decision
parent: seeds-sdhc
created_at: 2026-08-28T14:02:11.481293+00:00
updated_at: 2026-08-31T09:41:07.220118+00:00
resolved_at: 2026-08-31T09:41:07.220118+00:00
tags:
  - storage
  - format
relationships:
  - target_id: seeds-sdhc
    rel_type: relates-to
    created_at: 2026-08-28T14:02:11.481293+00:00
---

Settles seeds-sdhc's open items #3 and #4…
```

Mechanically:

- **UTF-8**, no BOM. **LF** line endings. The file ends with exactly one newline.

- Byte 0 is the first `-` of the opening `---`. Nothing precedes it — no blank
  line, no comment, no shebang.

- The frontmatter is delimited by a line containing exactly `---` to open and a
  line containing exactly `---` to close. No `...` document terminator.

- Exactly one blank line separates the closing `---` from the body. **A file
  whose body is empty ends at the closing `---` line's newline** — there is no
  trailing blank line, because every markdown formatter strips one and a store
  whose canonical form disagrees with the ecosystem's default formatter
  re-dirties itself on every run. The earlier `---\n\n` spelling still parses,
  and is reported as `non-canonical-bytes`.

- Everything after that blank line, verbatim, is the body.

- **The body is stored formatted.** Every write runs it through
  [mdformat](https://mdformat.rtfd.io/) — pinned, because the formatter's
  output *is* the canonical form, so a version whose style changed would make
  every file non-canonical at once. Bodies are written by agents, and this
  fixes malformed markdown before it is persisted; more importantly it makes
  the store a **fixed point** of the formatter, so a repo-wide `mdformat .` is
  a no-op on `.seeds/` rather than a churn of every seed. Verified over all
  1,324 seed files on this machine: zero changed.

  The options live in **`.seeds/.mdformat.toml`**, which the writer reads and
  which mdformat itself discovers — it searches upward from each file's own
  directory, so the config is scoped to the store and the repo's other
  markdown keeps mdformat's defaults. **A store carrying no config of its own
  inherits from above**, because the writer walks the same path mdformat
  would; nearest wins. That makes a `~/.mdformat.toml` shared state between
  seeds and every other markdown tool on the machine — one decision living in
  two repos. Changing `number` or `extensions` there rewrites seed bodies in
  every store that has not been normalized yet. That is the design working,
  not a leak: the alternative is seeds writing under one set of options while
  a plain `mdformat` run rewrites under another. The two therefore run the same
  formatter by construction rather than by being configured alike. Its
  `extensions` allowlist is load-bearing twice over: it neutralizes a plugin
  the operator happens to have installed, and it must name `frontmatter`,
  without which mdformat reads a seed's opening `---` as a thematic break and
  destroys the frontmatter.

  A fenced block survives this byte for byte. An **unfenced** literal does
  not — a pasted traceback loses its indentation and gains escapes, and
  hand-aligned columns collapse. So **the writer fences literal text itself**,
  because agents write nearly every body and there is nobody standing by to be
  asked. Three tiers, all silent:

  1. Each top-level paragraph whose rendering formatting would change is
     scanned for its *literal run* — lines carrying column alignment, or
     indented past the paragraph's own margin — and that run alone is fenced.
     The run, not the paragraph: a prose lead-in above a table would otherwise
     be set in monospace. The transformation is purely **additive** — two fence
     lines, indentation kept, not one character removed — which is what lets
     `seeds convert` go on verifying that a pre-0.7 body landed verbatim.
  2. Where what remains differs only in spacing, the body is formatted anyway.
     Those are hand-indented quotations; every word survives, and a fence would
     be the wrong answer because they are prose.
  3. Where formatting would still change what the body *means*, the body is
     stored exactly as it came. Lossless, and reported by `check --smells` as
     **`body-kept-verbatim`** — the visible end of a decision made silently.
     Note it is *not* `non-canonical-bytes`: that check compares a file against
     a render of itself, and the render of a body kept this way reproduces the
     file exactly, so it is blind to precisely this case. `body-kept-verbatim`
     exists because it was blind to it, on a real store, undetected.

  Measured over 1,293 non-empty bodies: 64 gained a fence, 2 were stored
  verbatim.

  **To verify the no-op property, run `mdformat --check .seeds`** — scoped to
  the store, and `--check` so it reports rather than writes. Do NOT point a
  formatter at the repo root to test this: the claim is about `.seeds/`, and a
  `prettify <repo-root>` in one repo reformatted 217 markdown files outside the
  store that nobody had asked it to touch.

  A store carrying a body in the third tier is deliberately **not** a fixed
  point of a bare formatter run — seeds is refusing to let it be reshaped — and
  `check --smells` names those files as `body-kept-verbatim`.

  **The formatter's escapes are kept, and `seeds search` reads them.** mdformat
  escapes `*`, `_`, `` ` ``, `[`, `]` and `<` in prose, so a `[[clc-97e]]`
  reference is stored `\[[clc-97e]\]` — 870 of them across 164 files. Seeds
  does not undo that: it is not the only thing formatting these files, and
  unescaping on write would churn against the next `mdformat` run forever.
  Instead every literal in a search pattern gains an optional backslash, so a
  search matches either spelling.

- **The body carries no leading and no trailing blank lines.** One blank line
  separates the frontmatter from the body and the file ends in exactly one
  newline, so a body of `"\n\ntext\n\n\n"` is stored as `"text\n"`. Both ends
  are the same rule, and it is a *normalization*, not a loss: only blank lines
  go, never text. Five of `code_collector`'s pre-0.7 bodies began with a
  newline and converting them stripped it — verified character by character as
  the only difference — and 282 of this repo's 314 lacked the trailing one.
  Deliberation is words; a blank line above the first of them is an artifact of
  how the text was pasted, and keeping it would mean two files with identical
  content are not the same file.

**Canonicality is a `check` question, not a parse question.** The reader
normalizes leading and trailing blank lines, so a file can be readable and
still not be the bytes `render_seed_file` would emit. That gap is reported by
`seeds check --smells` as `non-canonical-bytes`, and it is a **smell, never a
violation**: 282 of this repo's 314 pre-conversion records differed from
canonical form by a trailing newline alone, so gating on it would have failed
on a healthy corpus. Post-conversion the standing count is zero, which is what
makes a single line of it worth reading — see §9.1.

## 3. Frontmatter fields

| key             | YAML type                  | required                      |
| --------------- | -------------------------- | ----------------------------- |
| `id`            | string                     | always                        |
| `title`         | string                     | always                        |
| `status`        | string, closed set         | always                        |
| `type`          | string, open vocabulary    | always                        |
| `parent`        | string                     | iff the id is dotted          |
| `created_at`    | timestamp                  | always                        |
| `updated_at`    | timestamp                  | always                        |
| `resolved_at`   | timestamp                  | iff `status` is terminal      |
| `resolution`    | string                     | optional                      |
| `tags`          | block sequence of strings  | optional                      |
| `marks`         | block sequence, closed set | optional, set by commands     |
| `relationships` | block sequence of mappings | optional                      |
| `converted_at`  | timestamp                  | written by the converter only |

Keys are emitted in exactly that order. Order is not semantic — a reader must
not depend on it — but a *writer* must produce it, so that re-writing an
unchanged seed is a byte-level no-op and a real edit shows as a small diff.

**Optional fields are omitted when empty.** A writer never emits `tags: []`,
`marks: []`, `resolution: ""`, or an empty block sequence. Absent and empty are the same
state, and having one representation for it is what makes the format
byte-idempotent.

**Unknown keys are an error**, not something to preserve or ignore. See §7.

**Scalar quoting: whichever form needs no backslash escapes.** A value that is
unambiguously plain is written plain. Otherwise it is quoted, and the quoting is
chosen, not fixed:

- **single-quoted**, with a literal apostrophe doubled as `''`, when the value
  contains a `"` and nothing that needs a backslash — no control characters, no
  backslash of its own;
- **double-quoted** otherwise, produced by `json.dumps`, whose output is a valid
  YAML 1.2 double-quoted scalar.

Both forms are read; exactly one is written for a given value, so the canonical
spelling stays a function of the value and reads stay strict (§7).

The rule is not a style preference. `resolution:` values quote people verbatim
and are therefore full of double quotes, and `"he said \"yes\""` is precisely
the spelling a YAML-aware formatter rewrites to the single-quoted form —
measured on 10 files across the corpus, every one a hard parse error afterwards.
Emitting the form the ecosystem already agrees on removes the class.

### `id` (string, required)

The seed's identifier. Must equal the filename stem. A file whose `id`
disagrees with its name is a violation, not a rename to be inferred.

### `title` (string, required)

One line, non-empty, plain text. Not a path, not a URL — those are the
plausibility checks `seeds check` exists for (`seeds-wurl` clobbered 83 titles
into filesystem paths, and every one of them parsed perfectly).

The title lives here and **only** here. The body must not repeat it as a
heading; `seeds show` prints the title from frontmatter, and a duplicate H1
prints it twice.

### `status` (string, required)

A **closed** set. Exactly one of:

`captured` · `exploring` (legacy, read only: see below) · `deferred` ·
`resolved` · `abandoned`

`resolved` and `abandoned` are the terminal states.

`exploring` is **legacy and read only** from 0.8.0 (@aguynamedryan, ruled
2026-12-02 in `seeds-txeg`). No command writes it. A command that saves an
exploring seed for another reason leaves the status as it is. `seeds list` and
`seeds ready` treat an exploring seed as `captured`, and `seeds check` names
each one in a notice that never fails. `seeds migrate` remaps every exploring
seed to `captured` and does not change `updated_at`.

The reason: a status should record an event, not a condition. An event state
is set at one moment and stays true, such as created, ruled, dropped or
deferred. A condition state, such as "being worked on now", is true only while
it lasts, and somebody must remove it when it ends. Nobody did: 17 of 30
exploring seeds on titan had not been updated in 45 days. Activity is visible
in `updated_at`, so seeds infers it and does not store it.

The vocabulary is closed and stays closed. This asymmetry with `type` is
deliberate: `status` values drive `list`, `ready`, `blocked`, and every
lifecycle transition, where `type` drives almost nothing. Recorded in
`seeds-ebg1` so the proposal is not made a third time.

### `type` (string, required)

An **open** vocabulary. The five standard values are `idea`, `question`,
`decision`, `exploration`, `concern`; any string round-trips. Only `question`
carries behaviour (`seeds ask`/`answer`, `seeds questions`, prime's
open-questions section). `seeds doctor` reports non-standard values and
`seeds retype` remaps them; neither rejects one.

The frontmatter key is `type`, mapping to `Seed.seed_type` in `models.py` and to
`seed_type` in the legacy JSONL. The reader and writer own that translation;
nothing else may guess at it.

### `parent` (string)

**Required when the id is dotted, forbidden when it is not.** `seeds-sdhc.4`
carries `parent: seeds-sdhc`; `seeds-sdhc` carries no `parent` key at all.

The redundancy with the dotted id is deliberate, and it is cheap because it is
checked. It exists so `get_children` is a frontmatter read rather than a glob
that has to count dots to exclude grandchildren. `seeds check` verifies three
things: the `parent` value agrees with the dotted id, the parent file exists,
and no cycle exists.

### `created_at`, `updated_at`, `resolved_at`, `converted_at` (timestamps)

ISO 8601, **always timezone-aware, always normalized to UTC**, as
`datetime.isoformat()` emits it:

```
2026-08-31T09:41:07.220118+00:00
```

A naive timestamp — no offset — is a **read error**. The JSONL importer
interprets naive input as UTC to avoid losing a third-party record; that
leniency does not carry into this format, because there is no third party
writing it. The converter normalizes naive values once, on the way in.

- `created_at` — when the seed was first written. Never changes.
- `updated_at` — the last write. Must be `>= created_at`. A freshly created
  seed mirrors `created_at` exactly rather than taking a second clock reading,
  so `updated_at == created_at` means "never edited" and is a meaningful test.
- `resolved_at` — **required iff `status` is `resolved` or `abandoned`;
  forbidden otherwise.** Re-resolving re-stamps it.
- `converted_at` — stamped **once, by the converter**, on the file it emits from
  the pre-0.7 store. It is never written by an ordinary edit and never updated.
  It is what lets `seeds history` know where to switch sources: the seed's own
  file history back to `converted_at`, then the JSONL's history before it. A
  file created after conversion has no `converted_at` and its whole history is
  in its own file.

### `resolution` (string, optional)

Free text recording *why* a seed reached its terminal state. Omitted when
empty. Only meaningful alongside a terminal `status`, but carrying one on a
non-terminal seed is a smell rather than a violation — it is usually a seed
someone reopened, and then the resolution is the previous conclusion and is
worth keeping. `seeds check --smells` reports it as
`resolution-on-non-terminal`.

### `tags` (block sequence of strings, optional)

See §4. Omitted entirely when the seed has no tags.

### `marks` (block sequence of strings, closed set, optional)

Markers that a **command** sets, kept in their own field so that `tags` stay
fully user-defined (@aguynamedryan, ruled 2026-12-02 in `seeds-txeg`). The
shape is the shape of `tags` (§4): a block sequence of strings, omitted entirely
when the seed has none.

The set of values is **closed**. Exactly these values are legal:

`trellis` · `asks-for-work`

An unknown value is a **read error**, like an unknown `status`.

- `trellis` is set by `seeds trellis`. `seeds migrate` also sets it, and
  removes a `trellis` tag, on a seed whose `resolution` starts with
  `Recorded as a trellis in`. A `trellis` tag on any other seed stays a tag.
- `asks-for-work` is set by `seeds resolve --asks-for-work`.

Both commands set their mark from 0.8.0. The 0.7.4 reader accepts the field
before any writer sets it, because a 0.7.3 reader refuses the whole store on an
unknown key (§7). A tag edit (`seeds update --tags`, `--add-tag`,
`--remove-tag`) never changes `marks`.

### `relationships` (block sequence of mappings, optional)

See §5. Omitted entirely when the seed has no edges.

## 4. Block sequences, always

**Every multi-value field is a YAML block sequence — one value per line. The
flow form is never written and is a read error.**

```yaml
tags:
  - storage
  - format
```

not

```yaml
tags: [storage, format]
```

Two independent reasons, and both were required for the rule to be worth
freezing:

1. @aguynamedryan ruled on it 2026-08-28 — *"inline doesn't read better to my
   eyes — blocks for frontmatter"*.
2. It merges better. One value per line means two hosts adding different tags
   touch different lines and git merges them cleanly. The inline form puts both
   edits on one line and collides, which is the entire class of pain this
   storage change exists to remove.

Sequence order is preserved as written and is not otherwise meaningful. A writer
emits `tags` in the order it holds them. It does not sort, and it does not
de-duplicate. `seeds check` has no rule for a duplicate tag, so a duplicate
stays in the file as written.

## 5. Relationships

An edge is stored as a mapping in the `relationships` sequence:

```yaml
relationships:
  - target_id: seeds-sdhc
    rel_type: relates-to
    created_at: 2026-08-28T14:02:11.481293+00:00
```

| key          | type               | required |
| ------------ | ------------------ | -------- |
| `target_id`  | string (a seed id) | yes      |
| `rel_type`   | string, closed set | yes      |
| `created_at` | timestamp          | yes      |

`created_at` is the edge's own creation time, not either seed's, and it is the
same value at both ends.

### 5.1 Both ends, always

**Every edge is written at both ends.** A `relates-to` between A and B appears
in A's file naming B *and* in B's file naming A.

The alternative — store each edge once and derive the inverse — was rejected.
`seeds show <id>` is the most common read, "what relates to this" is part of its
answer, and deriving it means a corpus scan on every invocation. That forfeits
the one-file-read property the whole format was chosen for.

The cost is real and is accepted knowingly: two writes with no transaction can
leave a half-edge that renders from A and not from B. That is *mechanically
verifiable*, which is the trade this architecture makes everywhere else — SQLite
mitigated it with a transaction, files mitigate it with detection. `seeds link`
writes both ends and re-reads both files to confirm symmetry before returning,
so the window is one process, and a one-sided edge is a `check` violation.

### 5.2 Only symmetric types may be stored at both ends

Writing an edge at both ends is only unambiguous when the far end can say what
it holds. **A symmetric type stores itself at both ends. A directional type
stores a named inverse at the far end.** Without a named inverse, symmetry
checking cannot tell which of the two files is the wrong one.

| stored at the near end | stored at the far end | direction   |
| ---------------------- | --------------------- | ----------- |
| `relates-to`           | `relates-to`          | symmetric   |
| `questions`            | `questioned-by`       | directional |
| `supersedes`           | `superseded-by`       | directional |

Those five strings are the closed set of legal `rel_type` values.
`questioned-by` is a storage-side name introduced by this document to satisfy the
both-ends rule. `RelationType.QUESTIONED_BY` in `models.py` holds it, and the
writer stores it at the far end of every `questions` edge. Adding a further type in future means
adding its inverse in the same change — a directional type with no inverse cannot
be stored in this format at all.

**`supersedes` is a replacement link** (@aguynamedryan, ruled 2026-12-02 in
`seeds-txeg`). A ruling that reverses an earlier ruling is common, and 20 seeds
carried a `superseded` tag with no command behind it. The NEWER seed stores
`supersedes`, naming the older seed. The older seed stores `superseded-by`,
naming the newer seed. The 0.7.4 reader accepts both types. Their only writer is
the 0.8.0 verb `seeds supersede <old> --by <new>`, because it also changes the
older seed's status, so `seeds link --type` does not offer either type.

`seeds supersede` writes the edge at both ends through the same writer as
`seeds link`. An open older seed is resolved with the resolution
`Superseded by <new>: <new title>`, after the resolve gate passes. A resolved or
abandoned older seed keeps its status and its resolution, because 6 of 25 real
superseded seeds held an original ruling there. It gets a dated body line
`SUPERSEDED YYYY-MM-DD by <new>: <new title>` instead. Every check runs before
the first write. A second run on the same pair completes any step that a crash
left out: an edge end, the resolution of a still-open older seed (gate
included), or the `SUPERSEDED` line. When every step is done, it changes nothing
and exits 0.

**`answers` is dropped** (@aguynamedryan, ruled 2026-08-31). An earlier draft of
this document listed `answers`/`answered-by` as a fourth and fifth string. The
type is vestigial: `seeds answer` (cli.py:1269) stores an answer as the
question-seed's own **content** and re-stamps `resolved_at` — it has never
created an edge. Nothing else does either; the only route to one is a hand-run
`seeds link --type answers`, and the corpus holds **zero** of them against 534
`relates-to` and 57 `questions`. An edge-based answering model was designed, then
superseded by the content-field approach before anyone used it, and the enum
member was left behind. Phase 2 removed `RelationType.ANSWERS` and the `answers`
choice on `seeds link --type`. This does not touch `seeds answer`, which never
depended on it.

That "zero" was measured on this repo alone, and it does not hold everywhere.
Re-measured 2026-09-01 across the 13 unconverted repos on titan: **5 `answers`
rows survive in three of them** (code_set_catalog 3, code_collector 1,
habituate 1) against 2,384 edges in total — someone did hand-run
`seeds link --type answers`. Ruled the same day (@aguynamedryan): `seeds convert`
**drops those rows and reports the count**, the way it already drops the legacy
`questions` table. Translating them would preserve five edges by inventing a
direction nobody chose, for a relation already ruled vestigial. Any *other*
unreadable `rel_type` is a hard error naming the store, the edge and this
section — not a silent drop, and never the bare `ValueError` that reading the
old SQLite store used to raise.

**A store with no `relationships` table at all** converts with an empty edge set
(@aguynamedryan, ruled 2026-09-01). Two repos on titan — `mani` and `beads` —
stopped at a schema predating the table entirely, keeping edges in a `related_to`
JSON column on the seed row, and `seeds convert` used to meet them with a bare
`sqlite3.OperationalError: no such table: relationships`. Their seeds are intact
and readable, so stranding them over a table that carries nothing would be the
worse answer; measured the same day, no absent table anywhere on titan hides an
edge (`related_to` holds 100 rows across all 15 stores and **zero** whose two
ends both still exist). The rule is general, not a carve-out for
`relationships`: `seeds` is the only legacy table the converter cannot do
without, and `relationships`, `questions` and `config` each read as empty when
absent and are named in the report. A missing `seeds` table is a
`ConversionError` naming the store and the table — again, never a raw sqlite3
error.

The symmetry rule `seeds check` enforces: for every edge in A naming B with type
`T`, B's file contains an edge naming A with type `inverse(T)` and an identical
`created_at`. `seeds check` additionally verifies that `target_id` names a file
that exists — the foreign key SQLite used to enforce becomes a file-existence
test.

## 6. The body, and the supersede marker

The body is ordinary markdown. The format imposes exactly one piece of structure
on it.

### 6.1 The marker

A position that has been moved past **may be marked in place**, immediately
after the heading it retires. The marker is optional (option C, seed
`seeds-zxq8`, ruled 2026-09-30): the usual record of a moved-past position is an
appended, labelled, dated note (`UPDATE YYYY-MM-DD: …`), which the format treats
as ordinary body text. When a marker is written, it must follow this grammar:

```markdown
## Dolt would give us cell-level merge
> [!SUPERSEDED] 2026-08-28 — ordinary git line-merge surfaces same-field
> collisions too, so the 120 MB dependency bought nothing.

…original section text, untouched…
```

Grammar:

- The marker is a blockquote line matching `^> \[!SUPERSEDED\] ` — GitHub alert
  syntax, which renders as a blockquote in every markdown viewer, needs no
  extension, and greps cleanly.
- It must be **the first non-blank line after the heading it retires**. A marker
  anywhere else is a violation; there is no floating supersession.
- Then a date, `YYYY-MM-DD` — the day the position was retired.
- Then `—` (space, em dash, space).
- Then the **reason clause, which is mandatory** and non-empty. `seeds check`
  enforces its presence. A bare marker loses the *why*, and a conclusion without
  its reason invites re-litigation — a heading saying "Python" invites an agent
  to propose Go next month.
- The marker may wrap onto further `> ` blockquote lines; the reason clause is
  everything from the em dash to the end of the blockquote.

### 6.2 The scope rule

**Scope runs from the marker to the next heading of the same or higher level.**

That is the entire parse rule. Concretely: given a marker under an `h2`, the
superseded scope ends at the next `h1` or `h2`, or at end of file. Deeper
subsections (`h3`, `h4`) fall *inside* the scope along with their text.

Only ATX headings (`#` … `######` followed by a space, at the start of a line)
count. A `#` inside a fenced code block is not a heading and does not close a
scope; a parser that ignores fences will truncate scopes at the first shell
comment in an example.

### 6.3 Why in place, and not a fold

Relocating superseded text to a `## Superseded` section at the bottom was
rejected. It is a large diff for a semantic no-op, it destroys narrative order,
it forces an ordering decision among superseded chunks, and it makes `git log -p`
on that region unreadable — the very command the history story depends on.

It is also worse for the naive reader, which was the fold's own argument. A grep
hit inside a fold lands with no indication it is dead text. With an in-place
marker, the retiring line sits a few lines above every hit in the section, so
context arrives with the match.

Supersession, marked or appended as a dated note, is recorded by the agent that
learned the old claim was wrong, in the same session — not by a later review
pass. That agent has the context to write the reason in one line; a reviewer
three weeks later has to reconstruct it and will write something vaguer. This is
why there is no `tend` verb: with recording at write time there is nothing
editorial left for it to do. (`check --smells` once flagged a long, much-edited
body with no marker as `unsuperseded-long-body`; with the marker optional that
shape is the norm, and bead `seeds-oq2` retired the smell.)

### 6.4 Body emptiness

The format permits an empty body — structurally, the body region simply has no
bytes. Whether that is acceptable is a `check` question, not a parse question,
and it is ruled: an empty body is a **smell, not a violation** (@aguynamedryan,
2026-08-31; `plans/storage-overhaul.md` phase 3). `seeds jot` creates a
title-only seed by design, and 31 of this repo's 312 seeds had no body at the
time of the ruling, so as a violation it would fail on the output of the primary
capture verb. `seeds check --smells` reports it as `empty-body`; it never fails
`check`.

## 7. Locked decisions

These are settled. They are stated here so a later reader does not reopen them.

### Reads are strict

A read that cannot fully understand a file **fails loudly and names the file**.
It does not skip a field, coerce a value, guess at an unknown key, or return a
partial seed.

Files-as-truth makes every command a parser. A lenient read therefore
reintroduces exactly the silent wrongness this whole change exists to escape —
the store looking fine while carrying something wrong. Strictness is survivable
only because `seeds check` exists: a strict read blowing up on the first bad file
is not the operator's only feedback channel, because `check` names every bad file
in one pass with a remediation per finding.

### Corrections replace in place; reasoning accumulates

Two different things, two different treatments, and confusing them is how a
store becomes either a lie or an unreadable pile.

- **A fact that turned out false is fixed in place**, with `--edit OLD NEW` on
  `seeds update`. The prior value is in git. Carrying a wrong number forward
  costs context and risks an agent acting on it.
- **A position that was moved past is kept, never deleted**, and the move is
  recorded as an appended, dated note; the §6.1 marker is optional. It is what
  stops the question being re-litigated. Deleting the losing argument means
  someone makes it again next month.

### Nothing is destroyed; the RENDER is what is selective

No command removes text from a seed file to tidy it. There is no compaction pass,
no archival fold, no summarising rewrite.

Selectivity lives entirely in the reader:

- `seeds show <id>` renders **live** content — the whole body except the text
  inside superseded scopes, with each retired heading and its marker line still
  shown, so the reader can see that something was retired and why.
- `seeds show <id> --full` renders everything, marker scopes included.

### Writes are atomic

Write to a temp file **in `.seeds/seeds/` itself**, then `os.replace()` it into
position. Same directory means same filesystem, which is what makes the replace
atomic; a temp file in `/tmp` silently degrades to a copy. Never open the real
path for writing.

A reader therefore always sees either the whole previous file or the whole new
one, never a truncated one — including a reader in another process, and including
the case where the writer is killed mid-write.

## 8. What is deliberately not in this format

- **No `format_version` field.** The frozen format is the format; the tracked
  tree and its git history are the compatibility story. A future format change is
  a converter's job — the same job phase 4 is doing now — not a discriminator
  every reader has to branch on forever.
- **No derived or cached anything.** No index file, no `.seeds/` manifest, no
  counts. The defect this replaces was precisely a derived store authorized to
  overwrite a durable one; reintroducing any derived artifact reintroduces the
  question of which one is right.
- **No per-seed directory, and no entry files.** Git is already the append-only
  store. Building a second one in the working tree pays for the history twice, on
  every read, forever.
- **No open `status` vocabulary.** See §3.

## 9. Repo-level configuration

The project prefix lives in a small tracked **`.seeds/config.yaml`**, alongside any
future repo-level settings:

```
prefix: seeds
```

Ruled by @aguynamedryan, 2026-08-31. Until then it lived in the SQLite `config`
table (`db.get_prefix`, db.py:316), which phase 5 deletes.

It is **not** a frontmatter field, because it is a property of the project rather
than of any seed — 312 copies of one value would only drift. And it is **not**
derived from seed filenames, tempting though that is: a repo with no seeds yet has
no prefix to read, so `seeds init` would have nothing to record and the first
`seeds jot` would not know what to name its file.

**`config.yaml` is the marker of an initialized store** (§1). It is tracked, and
git keeps it where it drops an empty `seeds/` directory. So a project that holds
`.seeds/config.yaml` and no `.seeds/seeds/` is initialized and empty. `seeds init` there reports "already initialized" and leaves the prefix alone. The
exception is an unconverted pre-0.7 store (`seeds.jsonl` with no `seeds/`),
which needs `seeds convert` whether or not `config.yaml` exists.

### 9.1 The store is data, not source

Every repo-wide formatter, linter and spell-checker in a project sees the store
as a few hundred markdown files. **Each one must be configured to exclude
`.seeds/`**, and `seeds check --smells` asserts it: `tool-config-includes-store`
names any tool it finds configured here — ruff, prettier, markdownlint, cspell,
codespell, EditorConfig — with nothing excluding the store.

Measured, not hypothetical. Within minutes of this repo's own conversion,
`ruff format --check` went red on `.seeds/seeds/seeds-154.md`: ruff ≥0.16
formats Python code blocks inside markdown, seed bodies quote code, and ruff's
file count went 65 → 385 the moment the converted tree landed. With `--fix`
instead of `--check` it would have rewritten somebody's deliberation silently.

Two layers, deliberately. This one covers the tools that can be named; the
`non-canonical-bytes` smell of §2 is the positive assertion that covers the
tool nobody predicted, because a rewritten file no longer matches the render of
itself. Neither gates: the fix to both lives in another tool's config file, and
a check that fails a commit over a file it does not own is a check people learn
to bypass.

## 10. Why the checker matters to this document

Almost every rule above is stated as "X is a violation". That is not decoration:
this format buys its simplicity by moving guarantees that SQLite enforced
structurally — foreign keys, transactions, a closed status column — into
verification after the fact. `seeds check` is where those guarantees now live,
and a rule here with no corresponding check is not enforced by anything.

The checker is itself code that can be silently wrong, so it is tested on
hand-built bad inputs with hand-computed expectations.

## 11. The JSONL after conversion

`.seeds/seeds.jsonl` stops being written on conversion day. **Its git history
stays load-bearing forever and must never be rewritten or filtered out of the
repository.** `seeds history` reads it for everything before `converted_at`, and
`seeds-wurl` proved that git was the only source that held the truth when both
live stores agreed and both were wrong.

The **file** is the opposite: disposable from that same moment, and a hazard if
kept. Nothing writes it again, so it drifts from the store with every seed
written while still looking authoritative — measured six hours after this
repo's own conversion, the leftover file held 314 records to the tree's 309 and
was missing a seed created since. So `seeds convert` **stages its deletion**,
under three conditions that are all required, because failing any one of them
means the bytes exist nowhere else:

1. the repo is a git work tree;
2. `.seeds/seeds.jsonl` is tracked;
3. it has no uncommitted changes.

Failing any one, the file is left in place and the conversion says which
condition failed and that the leftover is now stale. Deleting the file is safe
*because* git holds it; `.seeds/seeds.db` is never deleted for exactly the
opposite reason — `.seeds/.gitignore` excludes `*.db`, so git holds no copy to
restore from.

Machine consumers are served by `seeds export --json`, a pipe to stdout, not a
tracked file — and it serves **structured extraction** (pipe it into DuckDB),
not search. Full-text search across many repos is ripgrep's, and one glob:
`rg -l "adjudicat" ~/projects/*/.seeds/seeds/`. That is an upgrade on grepping
the JSONL, which returned a 120-character slice of one escaped line where rg
puts the seed id in the path and gives real context.
