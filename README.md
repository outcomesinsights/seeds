# seeds

> Git-backed deliberation capture for ideas that need time to grow.

Seeds is a CLI tool for capturing thoughts, ideas, and questions with minimal friction, then tracking them through a deliberation lifecycle. Designed for developers and AI-assisted workflows where ideas need time to mature before becoming decisions.

## Quick Demo

```
$ seeds jot "What if we used event sourcing instead of CRUD?"
seed-nbe: What if we used event sourcing instead of CRUD?

$ seeds update seed-nbe --append - <<'EOF'
## Open questions

- How does this affect the migration? (a) run both in parallel (b) wait
EOF
Updated seed-nbe

$ seeds resolve seed-nbe -r "..."
Error: seed-nbe cannot be resolved: 1 open item still holds it open.
  ¶ body line 1: ## Open questions (no dated RULED line follows the list)
...

$ echo 'RULED 2026-12-03 (Ryan): (a) run both in parallel.' | seeds update seed-nbe --append -
Updated seed-nbe

$ seeds resolve seed-nbe --asks-for-work -r "Use event sourcing for new writes; run the migration in parallel"
● seed-nbe: Resolved
  Resolution: Use event sourcing for new writes; run the migration in parallel
  Marks: asks-for-work

$ seeds jot "Event-source the reporting tables too"
seed-lrd: Event-source the reporting tables too

$ seeds defer seed-lrd -r "revisit when the audit log has run for a quarter"
◌ seed-lrd: Deferred to backlog
  Revisit: revisit when the audit log has run for a quarter
```

## Installation

Installing seeds is three steps. Do all three: the CLI alone gives you the
commands, but an AI agent only learns how to use seeds if step 2 is done.

**1. Install the CLI.** Pick one:

```bash
# uv (recommended): installs the `seeds` command on your PATH
uv tool install git+https://github.com/outcomesinsights/seeds.git

# pip
pip install git+https://github.com/outcomesinsights/seeds.git

# Nix
nix profile install github:outcomesinsights/seeds
```

These install the latest release, from the `main` branch. To try a
pre-release branch, append `@<branch>` to the git URL.

Requires Python 3.11+. `seeds search` uses
[ripgrep](https://github.com/BurntSushi/ripgrep) (`rg`) when it is on `PATH`,
and an in-process Python search otherwise. Both return the same seeds.

**2. Install the Claude Code integration** (skip if you don't use
[Claude Code](https://claude.com/claude-code)):

```bash
seeds setup claude
```

This installs and enables the `seeds` Claude Code plugin at user scope. The
plugin provides the `seeds:*` skills (see [Claude Code Skills](#claude-code-skills))
and the SessionStart and PreCompact hooks that run `seeds prime`, so every
session starts, and every compaction resumes, with the seeds primer in context.
It uses Claude Code's own `claude plugin` commands and changes nothing else in
your Claude Code settings. It is idempotent, so re-running it is safe.
`seeds skills install` is the older name for the same command.

**After every upgrade of the CLI**, refresh the plugin. Claude Code keeps a
cached copy, and it does not change until you do:

```bash
seeds setup claude --reinstall
```

**3. In each project that should hold seeds**, once:

```bash
seeds init
```

Safe to re-run: on a project that already has a `.seeds/` store, `init` leaves
it untouched and says so.

**Upgrading to 0.8.0:** run `seeds migrate` once in each store, and commit the
result. It changes the retired status `exploring` to `captured`, and it moves a
trellis tag to the `trellis` marker. `seeds check` names any seed that still
needs it.

**Check it worked:**

```bash
seeds --version                     # the CLI is on PATH
seeds doctor                        # store health, and the Claude Code plugin
```

`seeds doctor` asks Claude Code whether the seeds plugin is installed, enabled
and the same version as the CLI, and for each that is not it prints the exact
command that fixes it. Those are warnings, not failures: seeds works without
Claude Code, and without `claude` on `PATH` doctor says so in one line.

> **If you are an AI agent asked to install seeds:** do steps 1 and 2 above,
> in order, then run the two checks and report their output. Do not
> hand-edit `~/.claude/settings.json` to add seeds hooks or skills; step 2 is
> the supported route, and a hand edit is lost when the settings file is
> regenerated. Run step 3 only if the user asked for seeds in a specific
> project.

## Usage

### Initialize

```bash
seeds init                              # Creates .seeds/ directory
```

### Capture

```bash
seeds jot "Quick thought"               # Minimal friction capture
seeds create -t "Title" --type idea      # Full seed creation with metadata
seeds create -t "Sub-idea" --parent <id> # Create a child seed
seeds create -t "Title" --content-file <path>  # Body from a file, not argv
cmd | seeds create -t "Title" --content -      # Body from stdin
```

`create` and `update` spell the three routes to a body identically: `-c TEXT`,
`--content-file PATH`, and `--content -` for stdin. See [Evolve](#evolve) for
why a long body should not travel through argv.

### Track

```bash
seeds list                               # List active seeds
seeds show <id>                          # Show seed details with questions
seeds show <id> --full                   # ...including superseded text
seeds tree                               # Hierarchical view
seeds ready                              # Seeds ready for attention
seeds blocked                            # Seeds that open items hold open
seeds search "<regex>"                   # regex search over the seed files
seeds history <id>                       # How this seed changed, commit by commit
```

`seeds show` renders **live** content: text inside a superseded scope is
dropped, while the retired heading and its `> [!SUPERSEDED]` marker line stay,
so you can see that a position was moved past and why. `--full` prints
everything. Nothing is removed from the file either way — the render is what is
selective.

The marker is optional. A *fact that turned out false* is corrected in place
with `seeds update <id> --edit OLD NEW`, with the old value left to git. A
*position that was moved past* is kept, and a labelled, dated note is appended
after it (`UPDATE YYYY-MM-DD: …`, or RULED / CORRECTION) with
`seeds update <id> --append`; marking it `> [!SUPERSEDED]` under its heading is
still valid, but no longer asked for. `seeds prime` and `seeds update --help`
state the rule for agents, because misfiling one as the other is the observed
failure.

`seeds history` reads a seed's evolution out of git: one line per commit in
which the seed actually changed, giving the date, the author, the fields that
differ from the previous revision, and the commit subject. It **structures and
labels; it never summarises** — naming which fields changed is deterministic and
every line is checkable against `git show`, while saying what a change *meant*
is a reading, and that one is yours to make.

A seed older than the conversion to the seed-file store has its history in two
places, and both are walked as one chain: its own `.seeds/seeds/<id>.md` back to
the conversion commit, and `.seeds/seeds.jsonl` before it. **That file stops
being written on conversion day, but its git history stays load-bearing forever
— never filter it out of the repository as cleanup.**

`seeds search` is a regex search over `.seeds/seeds/`, case-insensitive, with
the resolved/abandoned filter inline (`--all` includes them). The query is an
ordinary regular expression, so hyphens, quotes and punctuation are literal.
There is no stemmer, so search for the stem: `merg` finds both `merge` and
`merging`.

### Evolve

```bash
seeds resolve <id> -r "the ruling"       # The discussion is over
seeds resolve <id> --asks-for-work -r "the ruling"   # ...and the ruling asks for work
seeds defer <id> -r "revisit when ..."   # Wait until a condition holds (-r is required)
seeds abandon <id> -r "why"              # Drop it without a ruling
seeds reopen <id> -r "the new fact"      # Return a closed or deferred seed to captured
seeds update <id> --type <type>          # Change a seed's type
seeds update <id> --content-file <path>  # Replace the body from a file
cmd | seeds update <id> --content -      # Replace the body from stdin
```

A body can get long, and passing one through `-c TEXT` means quoting a
multi-paragraph string on the command line — easy to truncate or mangle, and
expensive for an agent, which has to re-emit the whole body verbatim as a shell
argument. `--content-file` and `--content -` take the same body without argv,
on `create` as well as on `update`.
All three are mutually exclusive, and on `update` all three respect the guard that refuses
to replace any non-empty body, including one written at create time
(`--replace` overrides it; `--append` adds to the body instead).

### Statuses: when to use each, and when not

A status says where the discussion is. It does not say whether anything was
built, or who is working on it.

| Status or marker  | Use it when                                                                                                       | Do not use it when                                                                                                 |
| ----------------- | ----------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `captured`        | The discussion is open. Every new idea, question or report starts here.                                           | You only mean "I am working on this now". Activity is not a status.                                                |
| `resolved`        | A ruling exists. Resolve in the same turn the ruling arrives, with `-r` stating it, even if nothing is built yet. | An `## Open questions` list has no RULED line after it. Or you mean "shipped": shipping is a later `SHIPPED` note. |
| `--asks-for-work` | The ruling asks for something to be built, and beads will follow.                                                 | The ruling only records a position or a principle.                                                                 |
| `deferred`        | You decided to wait. Give `-r` with the condition: "revisit when bd 1.2 ships".                                   | Nobody has looked at the seed yet. That seed stays `captured`.                                                     |
| `abandoned`       | The seed is dropped without a ruling, or the idea is no longer wanted.                                            | A newer seed replaces it. Run `seeds supersede <old> --by <new>`.                                                  |
| `trellis` marker  | `seeds trellis` sets it when a resolved seed becomes a standing principle.                                        | Never set it by hand.                                                                                              |
| `seeds reopen`    | A new fact undoes a ruling or a deferral.                                                                         | You want to add detail to a resolved seed. Append a dated note instead.                                            |

**Open questions live in the body.** Write them under an `## Open questions`
heading, one list item each, with their options. Rule them with an appended
dated line, `RULED YYYY-MM-DD (who): ...`. `seeds resolve` refuses a seed while
such a list has no RULED line after it (`--allow-open` overrides it, rarely).
A `captured` child or question seed also holds a seed open. A deferred one
does not.

### Types

A seed's type is an arbitrary string. Seeds ships five — `idea`, `question`,
`decision`, `exploration`, `concern` — but they are a suggestion, not a
constraint: use your project's own vocabulary if it fits better. Only
`question` carries behavior (`seeds ask` / `seeds questions`).

The trade-off is that a typo becomes a new type rather than an error, so
`seeds doctor` lists any type outside the standard five, and `seeds retype`
sweeps them up:

```bash
seeds retype --from ideea --to idea      # Clean up a typo
seeds retype --from concern --to risk    # Or evolve the vocabulary
seeds retype --from x --to y --dry-run   # Preview before applying
```

### Trellis

```bash
seeds trellis <id> --to <file> --as "<principle>"   # Distill a resolved seed into a durable trellis
```

### Question Seeds

```bash
seeds ask "Question?" --seed <id>        # Attach a question seed to a seed
seeds answer <q-id> "The answer"         # Answer a question seed
seeds questions                          # List open question seeds
```

These commands still work. For a new open question, prefer an
`## Open questions` list in the seed's body (see
[Statuses](#statuses-when-to-use-each-and-when-not)).

### Connect

```bash
seeds link <id1> <id2>                   # Create bidirectional relationship
seeds supersede <old> --by <new>         # <new> replaces <old>: link both, close <old>
```

### Close the loop back from beads

When work shipped weeks ago, nobody remembers which seeds it came from. `seeds candidates` reads closed beads and names the still-open seeds they cite, and the resolved seeds that still need a note on what shipped:

```bash
bd list --status=closed --json | seeds candidates -        # last 30 days
bd list --status=closed --json | seeds candidates - --since 90d
bd list --status=closed --json | seeds candidates - --json
```

Nothing here shells out to `bd` — records arrive as JSON on stdin, so seeds
keeps no dependency on any tracker and the same input can come from a file.
Pipe the **full** set rather than a pre-narrowed one: bead IDs and seed IDs are
shaped identically, and the only thing that tells them apart is whether an ID
resolves to a seed file and *not* to a bead, which needs the bead IDs present.

Every candidate carries its evidence class. A `[source]` candidate came from a
bead's structured `Source:` field, recorded by whoever converted the seed; a
`[prose]` candidate was text-matched out of a description, which is a **much**
weaker claim — a bead that *mentions* a seed is indistinguishable here from one
that implemented it. Seeds on a `Context:` line are cited rather than
discharged, and are never offered. A resolved seed named on a closed bead's
`Source:` line goes to a second pile until its body or resolution names that
bead: `resolved` means the discussion is over, not that code shipped. The
window is stateless and always printed, because a gap longer than it will
quietly miss its early span.

The command is read-only. It finds things to verify; the `seeds:resolve-seeds-from-beads`
skill is what verifies them against shipped code before it appends a SHIPPED note.

### Audit the thinking

`seeds check` asks whether the files are valid and `seeds doctor` whether the
store is healthy. `seeds winnow` asks the third question: is the *deliberation*
still sound?

```bash
seeds winnow                             # every flavor
seeds winnow --flavor neglect            # just one (repeatable)
seeds winnow --since 6m                  # move every age cutoff to one point
seeds winnow --json                      # for a reviewing skill to consume
```

It reports two tiers and never mixes them. **Facts** need no judgment: a
deferral nobody came back to, an open seed that nothing holds open any more,
a captured seed nobody touched for half a year. **Candidates** are the command
narrowing and then stopping — a pair of linked seeds that assert opposite
things, a resolved seed resting on a version or a measurement somebody could go
and re-check, a resolved seed with downstream beads worth asking about. Every
candidate line names the judgment still to be made, because the command does not
make it.

Contradictions live inside clusters, so the search walks **the edge set, not the
cross product**: on this project's store that is 427 edges rather than 49,141
pairs. `winnow` is read-only, calls no model, and always exits 0 — a semantic
finding that can fail a build is one people learn to bypass.

### Glean a session

`seeds glean` reads the Claude Code transcript for a session and offers what was
worked out in it that the corpus does not already hold: questions raised,
decisions with their rationale, figures somebody measured, corrections you made,
and question→answer→decision chains.

```bash
seeds glean                          # the current session ($CLAUDE_CODE_SESSION_ID)
seeds glean --session <id>           # a specific one
seeds glean --all --since 30d        # a bounded historical pass
seeds glean --force                  # re-glean one already recorded
```

**The filtering is the point.** Measured on this project's own transcript:
5.3MB and 251 turns in, 96 candidates and 13KB out. The caller gets a candidate
list, never the transcript — which is why this is a command and not a prompt.
Nothing here judges a candidate or calls a model; you decide what is worth a
seed, and `seeds jot` it.

The session is resolved from `$CLAUDE_CODE_SESSION_ID`, never by picking the
most recently modified file — on a host running several agents that is
routinely somebody else's session. Gleaned transcripts are recorded in
`.seeds/gleaned.jsonl` and skipped on a repeat run unless `--force`.

`--auto` files every candidate without review, tagged `auto-gleaned` so a bulk
pass can be audited with `seeds list --tag auto-gleaned` or reverted wholesale.
It is for historical sweeps; the default is suggest-and-review.

### Storage

**A seed is a file.** Each one lives at `.seeds/seeds/<id>.md` — YAML
frontmatter, then a markdown body — and those files are tracked by git like any
other source. The filename stem is the id verbatim, so `seeds show` is one path
computation and one file read. The project prefix lives beside them in a tracked
`.seeds/config.yaml`. The full normative description is
[docs/storage-format.md](docs/storage-format.md).

There is nothing to sync, export, or flush. A command writes the file before it
returns; commit it like a code change.

```bash
seeds check                              # Verify the files (exits non-zero on a violation)
seeds check --smells                     # ...plus advisory findings that never gate
seeds doctor                             # Installation and store health
seeds export --json                      # The whole corpus as JSONL on stdout
```

`seeds export --json` serves **structured extraction** — pipe it into DuckDB and
query it as a table. It is a pipe rather than a tracked file, one JSON object
per line, so several repos' output concatenates into one stream:

```bash
seeds export --json | duckdb -c "SELECT status, count(*)
  FROM read_json_auto('/dev/stdin') GROUP BY 1"
```

#### Searching across many repos

Full-text search across projects is **ripgrep's job, not a seeds command**. A
seed is a markdown file, so the whole recipe is a glob over the stores:

```bash
rg -l  "adjudicat"      ~/projects/*/.seeds/seeds/   # which repos mention it
rg -i -C2 "immutable row" ~/projects/*/.seeds/seeds/ # with context
```

This is strictly better than what it replaces. Grepping the retired
`.seeds/seeds.jsonl` returned a 120-character slice of one escaped line; rg over
the tree puts the seed id in the file path and gives real context lines. There
is no verb for it and there does not need to be — but write the glob, not a
shell loop.

#### Converting a pre-0.7 project

Projects created before 0.7 hold a gitignored `.seeds/seeds.db` and a tracked
`.seeds/seeds.jsonl`. Run `seeds convert` once:

```bash
seeds convert                            # SQLite + JSONL -> .seeds/seeds/*.md
```

It reads the UNION of the two stores, per id and per field, and writes the tree
alongside them without rewriting either. Where the two stores genuinely
disagree, the seed lands with git conflict markers for ordinary merge tooling,
and the command exits non-zero until a human resolves it.

`.seeds/seeds.jsonl` stops being written on conversion day, so the conversion
**stages its deletion** — but only where git can put it back: inside a work
tree, tracked, and with no uncommitted changes. Fail any one of those three and
the file is left alone and the command says which. The file is disposable; its
**git history must never be rewritten or filtered out of the repository**,
because that history is the only source for anything before a seed's
`converted_at` (`seeds history` reads it). `.seeds/seeds.db` is never deleted
for the opposite reason: `.seeds/.gitignore` excludes `*.db`, so git holds no
copy of it.

Every run prints the exact command that reverts the state it just created.

### AI Context

```bash
seeds prime                              # Short context for AI agents (what the plugin hooks inject)
seeds prime --full                       # The full reference: every command, recipes, project-state digest
```

## Trellises

A **trellis** is a durable principle that future work is *trained along* — a load-bearing but gentle guide (one crisp, bounded line) that stays in front of every future session. `seeds trellis` distills a matured or resolved seed into such a principle and writes it, with a two-way provenance link, into always-on project context (`CLAUDE.md`, `AGENTS.md`, or the README), then resolves the seed. The point is *placement*: a trellis lands in the context your agent runtime injects every session, so it shapes what grows next without anyone re-explaining it.

```bash
seeds trellis <id> --to CLAUDE.md --as "a code set has exactly one vocabulary ID"
```

Under the hood this appends a provenance-stamped bullet under a managed `## Principles` section of the target file, sets the `trellis` marker on the seed, records the back-link in the seed's resolution, and resolves it (pass `--no-resolve` to keep deliberating). Reach for this **sparingly** — only when a deliberation has settled into a genuinely load-bearing, *bounded* principle, not for everyday seeds. Keep the line scoped ("a code set has exactly one vocabulary ID"), never an open-ended imperative ("respect deprecations and move forward"), because a trellis line is read as a hard rule every session. In [Claude Code](https://claude.com/claude-code), saying **"trellis this"** or **"make this a trellis"** fires the bundled `seeds:trellis` skill, which walks the deliberation, helps you distill the one line, and runs `seeds trellis` for you.

## Status

**Beta.** Seeds is under active development. The core workflow (capture, discuss, resolve) is stable. The CLI interface may evolve.

## Claude Code Skills

Seeds ships a small set of skills for use with [Claude Code](https://claude.com/claude-code), distributed as a local plugin. Installing them is step 2 of [Installation](#installation): `seeds setup claude`, and `seeds setup claude --reinstall` after each CLI upgrade (`seeds skills install` is the older name for the same command). It registers the bundled marketplace and installs the `seeds` plugin under the `seeds:*` namespace. The plugin also runs `seeds prime` (the short form) at every session start and before compaction, as the beads plugin does with `bd prime`.

### Available skills

- **`seeds:cutting`** — fires when you say "take a cutting", "set that aside" or "park that for later"; sets a live side-topic aside as a seed carrying the topic *plus* enough of the surrounding deliberation, excerpted into the body, that a later session can resume it cold.
- **`seeds:feedback`** — frames the next user message as feedback on the agent's prior turn and invites the agent to follow up with its own questions, comments, or criticisms. Useful during deliberation when you want the agent to push back rather than just execute.
- **`seeds:glean`** — fires at the end of a working session, or when you ask "what did we miss?"; runs `seeds glean` over the session transcript, judges which of its candidates are real deliberation, and offers the survivors for review one at a time.
- **`seeds:resolve-seeds-from-beads`** — closes the seeds→beads loop after an implementation session: reconciles what actually shipped against the deliberation, then appends a dated SHIPPED note, the learnings and an efficacy note to the originating seeds. It does not resolve them: a seed is resolved when its ruling arrives. Every SHIPPED note is verified against shipped code before it is written.
- **`seeds:seeds-to-beads`** — frames the user's request as "convert these seeds into beads" and applies the agreed seeds-to-beads conversion principles (separating action from context, mechanically checkable acceptance criteria, etc.) for that one reply. By default it stops and asks you about decisions the deliberation left open before writing the bead that depends on them; pass `--autonomous` to convert in one pass, with each such call recorded in the bead as an explicit assumption.
- **`seeds:tend`** — fires when you want to rule on a related set of seeds one topic at a time ("tend these seeds", "walk me through the seeds"); shows each seed with full context, discusses each one in prose with a recommendation, confirms each ruling before it writes, writes the reasoning back, and clears the session between topics. Inside a [herdr](https://herdr.dev) pane a detached helper types `/clear` and `/seeds:tend next` for you; elsewhere you type them.
- **`seeds:trellis`** — fires when you say "trellis this" or "make this a trellis"; distills the seed's deliberation into one bounded principle and writes it into durable context via `seeds trellis`.
- **`seeds:winnow`** — health-checks the *thinking* in the corpus rather than its files ("winnow the seeds", "is our deliberation still sound?") — resolved seeds that contradict each other, resolutions resting on a premise that has since moved, deferrals nobody came back to; runs `seeds winnow`, judges the candidates it scopes, and presents findings for you to rule on.

Run `seeds setup claude --reinstall` after upgrading the seeds CLI to pick up updated skills and session hooks. `seeds doctor` reports a missing, disabled or stale plugin, with the command that fixes it.

## Acknowledgments

Seeds was inspired by Steve Yegge's [beads](https://github.com/steveyegge/beads) project and its core insight: giving AI agents structured tools improves how agents work, bridges AI-human communication, and unlocks AI potential not accessible through unstructured conversation alone.

## Contributing

Issues and pull requests are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## License

[MIT](LICENSE)
