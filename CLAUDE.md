# seeds

> Git-backed deliberation capture for ideas that need time to grow.

## Critical: Don't Pollute the Design Database

The `.seeds/` directory in this project contains **real design data** used to develop and iterate on seeds. It is NOT a test database.

### What "polluting" means

Running mutating seeds commands as **smoke tests, experimentation, or self-validation against this project's database** is forbidden — that's what `SEEDS_DIR=/tmp/test-seeds` is for. Any seed, question, link, or state change you create against this project's `.seeds/` should be a real, intentional part of seeds' planning and design work.

### Forbidden: smoke testing or experimenting against this database

Don't run any of these against this project's `.seeds/` to "see what happens" or to test the CLI itself:

- `seeds create` / `seeds jot` / `seeds ask` - Creating throwaway seeds/questions
- `seeds update` / `seeds resolve` / `seeds defer` / `seeds abandon` / `seeds reopen` / `seeds supersede` - Pretend state changes
- `seeds answer` - Throwaway answers
- `seeds link` - Junk relationships
- `seeds init` - Re-initialization (would clobber)
- `seeds migrate` - Rewrites statuses across the whole store

Use a temp directory for any of that — see "How to Test seeds Commands" below.

### Allowed: genuine planning and design work

If you and the user are actually doing planning, design, or deliberation work on the seeds project itself, mutating the database is exactly what it's for. The user (or another collaborating agent) will be driving this work intentionally — you should follow their lead and use the mutating commands normally. When in doubt about whether a given mutation is "real work" vs "experimentation," ask.

### Always-safe commands (read-only)

These are safe to run regardless of context:

- `seeds list` / `seeds show` / `seeds tree` - View data
- `seeds ready` / `seeds questions` / `seeds deferred` / `seeds blocked` - Query status
- `seeds search` / `seeds export --json` / `seeds history` - Search, dump, and read the git history of the corpus
- `seeds check` / `seeds doctor` - Verify the store
- `seeds --help` / `seeds --version` - Help and version
- `seeds prime` / `seeds prime --full` - Context for agents (short / full reference)

### How to Test seeds Commands

Use the `SEEDS_DIR` environment variable to redirect to a test directory:

```bash
# Create a temp test directory and run commands there
SEEDS_DIR=/tmp/test-seeds seeds init
SEEDS_DIR=/tmp/test-seeds seeds jot "Test seed"
SEEDS_DIR=/tmp/test-seeds seeds list
```

### Running the Test Suite

The test suite uses its own isolated database and is safe to run:

```bash
uv run pytest
```

______________________________________________________________________

## Status

- **Active**
- Last meaningful work: 2026-12 (v0.7.4 released 2026-12-03; main is the integration branch)

## Tech Stack

- Language: Python 3.11+
- Framework: Click (CLI)
- Key dependencies: click>=8.1.0, pytest (dev)
- Package manager: uv
- Data storage: one markdown file per seed, `.seeds/seeds/<id>.md` (see `docs/storage-format.md`)

## Purpose

Captures thoughts, ideas, and questions with minimal friction ("jot") and tracks the discussion through four statuses: `captured` (open), `deferred` (a decision to wait), `resolved` (a ruling exists) and `abandoned` (dropped without a ruling). The 0.8.0 model retired `exploring`, and `seeds migrate` remaps it to `captured`. `seeds prime --full` says when to use each status. Supports hierarchical seeds (parent/child), attached questions, tagging, and relationships between seeds. Designed for AI-assisted workflows with a `prime` command for context injection.

## Key Entry Points

- `src/seeds/cli.py` - CLI commands via Click (entry point: `seeds`)
- `src/seeds/seedfile.py` - The ONE reader and writer of the seed-file format
- `src/seeds/store.py` - Set operations over the tree (list, children, blocking, links, prefix, search)
- `src/seeds/models.py` - Enums and text helpers (`Seed`/`Relationship` are legacy, conversion-path only)
- `src/seeds/check.py` - `seeds check`: the format's rules, verified after the fact
- `src/seeds/convert.py` + `src/seeds/legacy.py` - `seeds convert`, and the read-only pre-0.7 reader it needs
- `src/seeds/jsonexport.py` - `seeds export --json`
- `src/seeds/githistory.py` + `src/seeds/history.py` - git as a store: `seeds check --against-git`, and `seeds history`
- `src/seeds/prime.py` - AI context output: the short default the plugin hooks inject, and `--full`

## Commands

```bash
uv run seeds init                    # Initialize .seeds directory
uv run seeds jot "Quick thought"     # Minimal friction capture
uv run seeds create -t "Title"       # Full seed creation
uv run seeds list                    # List non-terminal seeds
uv run seeds show <id>               # Show seed details
uv run seeds resolve <id> -r "ruling"   # The discussion is over (--asks-for-work when beads follow)
uv run seeds defer <id> -r "revisit when ..."   # Wait until the condition holds (-r is required)
uv run seeds reopen <id> -r "new fact"   # Back to captured
uv run seeds migrate                 # Once per store after upgrading to 0.8.0
uv run seeds trellis <id> --to <file> --as "<principle>"   # Record a matured seed as a durable trellis
uv run seeds ask "?" --seed=<id>     # Attach question
uv run seeds answer <q-id> "answer"  # Answer question
uv run seeds update <id> --type <t>  # Change a seed's type (any string)
uv run seeds create -t "Title" --content-file <f>   # Create with a body from a file (or --content - for stdin)
uv run seeds update <id> --content-file <f>   # Replace a body from a file (or --content - for stdin)
uv run seeds retype --from X --to Y  # Bulk-remap one type to another
uv run seeds search "<regex>"        # ripgrep over the seed files
uv run seeds history <id>            # How a seed changed, commit by commit, across the conversion
uv run seeds glean                   # Candidates for capture from this session's transcript
uv run seeds check                   # Verify the files; exits non-zero on a violation
uv run seeds winnow                  # Audit the thinking: neglect, contradiction, staleness
bd list --status=closed --json | uv run seeds candidates -   # Seeds that recently-closed beads may have discharged
uv run seeds doctor                  # Store and installation health
uv run seeds export --json           # The whole corpus as JSONL on stdout
uv run seeds convert                 # One-time: pre-0.7 SQLite + JSONL -> .seeds/seeds/
uv run seeds rename-prefix <new>     # Rename the project prefix across every ID, edge and body reference
uv run seeds prime                   # Short AI context (what the plugin's SessionStart/PreCompact hooks inject)
uv run seeds prime --full            # Full reference: every command, recipes, project-state digest
uv run pytest                        # Run tests
```

## Deploy to Global CLI

How you refresh the global `seeds` command depends on how it got onto your PATH,
so check first:

```bash
which seeds
```

- **`~/.nix-profile/bin/seeds`** — nix installed it (this is the case on titan).
  The flake input in home-manager's `flake.nix` is **pinned to a release
  tag**: `git+https://github.com/outcomesinsights/seeds?ref=refs/tags/v0.7.4`
  (since 2026-10-12, seed seeds-sstq). So a deploy is exactly a release, and
  commits on main after the tag do not ship. To deploy a new release, push its
  tag, edit the tag in that URL, then `nix flake update seeds` and switch from
  `~/.config/home-manager`. A local commit or tag is invisible to nix until it
  is pushed. Don't bump it by editing `modules/packages.nix`.
- **`~/.local/bin/seeds`** — `uv tool` installed it. Refresh with
  `uv cache clean seeds && uv tool install --reinstall .`. `--reinstall` already
  implies `--refresh`, so no separate `uv tool uninstall` is needed.

The nix profile comes *before* `~/.local/bin` on PATH, so on a host with both, a
`uv tool install` is silently shadowed and `seeds --version` keeps reporting the
nix copy. home-manager's `modules/packages.nix` is authoritative on this and
documents the one-time fix: run `uv tool uninstall seeds` *after* a switch, to
drop a stale `~/.local/bin/seeds` left over from before the move to nix. That is
cleanup, not a step in a reinstall.

## Relationships

- **Depends on**: None
- **Feeds into**: None

## Domain Concepts

- **Seed**: An idea at any stage (captured/deferred/resolved/abandoned). `exploring` is legacy and read only.
- **Marker**: `asks-for-work` (set by `resolve --asks-for-work`) or `trellis` (set by `seeds trellis`). A marker is never removed.
- **SeedType**: an arbitrary string. idea, question, decision, exploration and concern are the standard set, but the vocabulary is open — only `question` carries behavior. `seeds doctor` lists non-standard types; `seeds retype` remaps them.
- **Open questions**: an `## Open questions` list in a seed's body, ruled by an appended dated `RULED YYYY-MM-DD (who): ...` line. Question seeds (`seeds ask`) still work.
- **Hierarchical IDs**: Children use `parent-id.N` format (e.g., `seed-a1b2.1`)
- **Blocked**: a `captured` child, a `captured` question seed, or an open-questions list with no RULED line after it holds a seed open, and `seeds resolve` refuses it (`src/seeds/gate.py`). A deferred child or question seed does not block.
- **Store**: `.seeds/seeds/<id>.md`, one file per seed, tracked by git. There is no database and nothing to sync — a command writes the file before it returns. `docs/storage-format.md` is normative.

## Principles

- Guidance an agent needs in order to use seeds correctly must ship IN the package — prime, --help, and error text — because a CLAUDE.md or memory file reaches exactly one machine and seeds runs on many. — seeds-gi9k, 2026-09-13
