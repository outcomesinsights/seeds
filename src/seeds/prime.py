"""seeds prime command output for AI context injection.

**The unconverted repo is a first-class case here** (bead seeds-4co.18).
Conversion is on-demand -- repos are converted the first time someone uses
seeds in them -- so there is no migration guide and no batch tool, and what an
agent is handed at first contact *is* the migration experience.

Every other data-touching command refuses and names ``seeds convert``. prime
could not: the static half of this document rendered perfectly, the live-state
block was silently absent, and nothing on screen said a block was missing. An
agent has no reason to suspect it and concludes the project has no seeds. The
one measured example had 29.

@aguynamedryan ruled that prime must NOT abort: aborting would be doubly wrong,
because the agent loses the verbs *and* stays uninformed. So the fix is in the
text, in two places, and the placement is the point:

* :data:`CONVERSION_BANNER` at the very top, because a long context is read
  top-down and is sometimes truncated before the end;
* :data:`CONVERSION_NOTICE` **where the state block would have been**, so the
  absence is explained at the point of absence rather than in a footnote after
  the reader has already formed a picture.

And prime keeps **exit 0**. It produced usable output, and it is consumed as
text through hooks, so the signal belongs in the text rather than in a status a
hook would trip over.

Deliberately NOT done: reading the legacy store to report how many seeds are
waiting. That was asked for and declined. This module imports no SQLite and no
legacy reader -- :mod:`seeds.convert` stays the only caller of
:mod:`seeds.legacy`. The notice says state is unavailable, says nothing is
lost, and names the command.
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from seeds.models import SeedStatus, SeedType
from seeds.store import is_terminal

if TYPE_CHECKING:
    from seeds.seedfile import SeedRecord
    from seeds.store import Store


PRIME_OUTPUT = """# seeds Workflow Context

> **Context Recovery**: this is the full reference (`seeds prime --full`). The short
> form (`seeds prime`) is what the seeds plugin injects at session start and
> before compaction.

# SESSION CLOSE PROTOCOL

**CRITICAL**: Before saying "done" or "complete", you MUST run:

```
[ ] seeds check                (verify the seed files you wrote)
```

There is no export step. A seed IS its file at `.seeds/seeds/<id>.md`, written
the moment the command returns — nothing is buffered and nothing needs
flushing. Commit those files like any other source change.

## Core Rules
- Use seeds to capture ideas, questions, and deliberation
- `seeds jot "..."` for quick capture during mind-racing
- Resolve a seed in the same turn its ruling arrives (see "Statuses and Markers" below)
- Write open questions in the body, under `## Open questions`, one list item each
- A seed is "blocked" while an open item holds it: a captured child, a captured
  question seed, or an `## Open questions` list with no RULED line after it.
  A deferred child or question seed does not block
- After upgrading to 0.8.0, run `seeds migrate` once in each store

## What to Capture (IMPORTANT)

Seeds should capture the **journey**, not just conclusions. When investigating:

**Capture DURING investigation, not just after:**
- Before running a query: jot what you're checking and why
- After findings: record what you found, with data/counts
- When user clarifies something: capture their insight verbatim

**Types of things worth capturing:**
- Data discoveries: "Checked X table, found Y has 3 records vs Z has 10M"
- Eliminated options: "Don't need feature X because data shows..."
- User insights: Direct quotes of user clarifications/decisions
- Queries/commands that revealed something important
- Assumptions that were validated or invalidated

**Bad capture:** "Decided to use CPT4/HCPCS/CDT only"
**Good capture:** "Analyzed WIDGETTYP distribution: CPT4 (13M), HCPCS (11M), CDT (121K), ICD9Proc (3 total). Found when WIDGETTYP is NULL, PROC1 is also NULL—no default needed. User clarified: 'WIDGETTYP governs generator choice, not a mapped value.'"

**Rule of thumb:** If you ran a query or the user said something insightful, capture it before moving on.

**FENCE anything that must stay verbatim** — logs, command output, tracebacks,
SQL, file listings, hand-aligned columns, YAML samples. Seeds formats every body
with mdformat as it writes it: a fenced block survives byte for byte, an unfenced
one silently does not. A pasted traceback loses its indentation and gains
escapes; a hand-aligned column block collapses to single spaces. Indentation and
alignment are not markdown constructs; a fence is.

## Essential Commands

### Quick Capture
- `seeds jot "Quick thought"` - Minimal friction capture
- `seeds update <id> --append -` - Add an open question to a seed's `## Open questions` list

### Finding Work
- `seeds ready` - Captured seeds: the open discussions
- `seeds questions` - Open question seeds needing answers
- `seeds deferred` - Review backlog
- `seeds blocked` - Seeds that an open child, question seed or body question list holds open
- `seeds recent [--since=7d]` - Recently touched (any status)
- `seeds search '<regex>'` - regex search over the seed files (case-insensitive; no stemming, so search for the stem: `merg` finds both `merge` and `merging`)

**Use `seeds search -F` for any query carrying a code, a wildcard, or a
reference.** QUERY is a regex, so anything code-shaped is regex-live:

- `[[clc-97e]]` — the formatter escapes brackets, so it is STORED
  `\\[[clc-97e]\\]`, and pasting that reads `[clc-97e]` as a character class.
  Measured: two confident hits, neither mentioning the reference at all.
- `I50.x` — `.` matches any character, so it also finds `I50Ax`. Measured on a
  two-seed store: 2 hits unflagged, 1 with `-F`.

Both return a small, plausible, entirely WRONG result set, which is worse than
an empty one — you conclude the code has two referrers and move on. `-F`
matches the text, and still finds a reference whichever way the formatter
spelled it. Leave the regex behaviour alone when you want it; it is a real
feature, not a bug.

### Searching Across Repos (use ripgrep directly — there is no seeds verb)

A seed is a markdown file, so searching *many* projects at once is one glob over
their stores. Use this recipe; do not invent a shell loop, and do not read
`.seeds/seeds.jsonl` — it is retired, and stale wherever it still exists.

```
rg -l "adjudicat" ~/projects/*/.seeds/seeds/          # which repos mention it
rg -i -C2 "immutable row" ~/projects/*/.seeds/seeds/  # with context lines
```

The seed id is in the file path and you get real context, which is strictly
better than the 120-character slice of one escaped line that grepping the
retired JSONL used to return. Substitute the directory that holds the projects
you mean (a habitat's root, `~/projects/<org>/`, or `..` from a sibling repo).

### Creating
- `seeds create --title="..." --type=idea --tags=foo,bar` - Full creation
- `seeds create --title="..." --parent=<id>` - Create child seed
- Bodies referencing unknown `<prefix>-...` IDs are rejected, base36 hash IDs included; existing seeds, beads and a short allowlist of prose terms all count as known; pass `--allow-unknown-refs` to override
- Bead IDs are confirmed with `bd` itself. A `.beads/issues.jsonl` is never read: that export was retired on 2026-09-13 and is frozen wherever it survives, so it vouched for beads deleted since

**NEVER PUT A SEED BODY IN A SHELL WORD.** This is the single most common way
deliberation gets corrupted, and it is silent. In a double-quoted argument
every POSIX shell substitutes `` `backticks` `` and `$expansions` BEFORE seeds
runs, so a body quoting a command is replaced by that command's OUTPUT and
seeds cannot tell the difference. It is also arbitrary execution: a body
quoting a destructive command runs it. Measured on one real corpus, 44% of
1,904 seed bodies contained a backtick.

Three safe routes, none of which passes the body through a shell word:

```
seeds create -t "Title" --content-file body.md      # write the file first
seeds update <id> --append - < more.md              # or redirect stdin
seeds create -t "Title" --content - <<'EOF'         # QUOTED heredoc
...body...
EOF
```

`<<'EOF'` with the quotes is what makes a heredoc safe — an unquoted `<<EOF`
still interpolates. Better still, write the file with your editor/file tool
rather than the shell, then pass `--content-file`. `--content TEXT` is fine
for a single short line and refuses a body that spans lines for this reason.

**A LONG BODY GOES THROUGH THE CLI, NEVER `cat >>`.** `seeds create -t "..."
--content-file body.md` takes a body from a file, and both `--content -` and
`--append -` read from stdin, so `seeds update <id> --append - < more.md`
appends a long passage without it ever touching argv. Appending raw text
to `.seeds/seeds/<id>.md` with a heredoc bypasses the writer, so the body is
never formatted and the file lands off the store's canonical form -- measured
on a real store, where the only four files wanting a reformat were the four
seeds written that day by exactly that route. `seeds check --smells` reports
such a file as `non-canonical-bytes`; `seeds check` alone will not, because
canonicality is a smell and never a violation.

**NEVER SEND A WRITE'S STDERR TO /dev/null.** A refused write exits 1 and
prints the reason on stderr. A refusal for an unknown ID also prints a hint
there. With stderr discarded, the refusal is invisible, and you believe the
write happened. Sending only stdout to /dev/null is fine. This form keeps a
refusal visible:

```
out=$(seeds <command> ... 2>&1) || echo "$out"
```

### Updating
- `seeds resolve <id> -r "the ruling"` - The discussion is over (add `--asks-for-work` when beads will follow)
- `seeds defer <id> -r "revisit when ..."` - Wait until the condition holds. `-r` is required and says when to revisit
- `seeds abandon <id> -r "why"` - Drop it without a ruling
- `seeds reopen <id> -r "the new fact"` - Return a deferred, resolved or abandoned seed to captured
- `seeds update <id> --append="..."` - Add to content
- `seeds update <id> --edit OLD NEW` - Correct one exact span in place (a fact that turned out false; see below)
- `seeds update <id> --content="..."` - REPLACES the whole body; refused whenever the seed already has a body (use `--append`, or `--replace` to discard deliberately)
- `seeds update <id> --add-tag=foo --remove-tag=bar` - Edit tags one at a time, leaving every other tag in place (both repeatable; removing a tag the seed lacks is a no-op reported as "0 removed")
- `seeds update <id> --tags=foo,bar` - REPLACES the whole tag set; cannot be combined with `--add-tag`/`--remove-tag`
- `seeds answer <seed-id> "..."` - Answer an existing question seed (`seeds ask` and `seeds answer` still work, but write new open questions in the body)

### Statuses and Markers: When to Use Each, and When Not
0.8.0 has four statuses and two markers. A status says where the discussion is.
It does not say whether anything was built, or who is working on it.

**`captured`: the discussion is open.**
- Use it for every new idea, question or report. `seeds jot` and `seeds create` set it.
- Example: "Should the export include deferred seeds?" with no answer yet.
- Not for "I am working on this now". Activity is not a status.

**`resolved`: the discussion is over, and a ruling exists.**
- Resolve in the SAME turn the ruling arrives, with `-r` stating the ruling.
  Resolve even if nothing is built yet.
- Example: the user rules "use option B". Run
  `seeds resolve <id> -r "Use option B: one file per seed (user, 2026-12-02)"`.
- Not while an `## Open questions` list in the body has no RULED line after it.
  `seeds resolve` refuses that case (`--allow-open` overrides it, rarely).
- Not to mean "shipped". Shipping is recorded later, as an appended
  `SHIPPED YYYY-MM-DD: <bead>` note on the resolved seed.

**`--asks-for-work` on `seeds resolve`: the ruling asks for something to be built.**
- Use it when beads will follow. Example: "Add a --json flag to winnow" is ruled.
- Not for a ruling that only records a position or a principle. Example:
  "We keep DuckDB on 1.5.x" asks for no work.

**`deferred`: a decision to wait.**
- Always give `-r` with the condition to revisit:
  `seeds defer <id> -r "revisit when bd 1.2 ships"`. Without `-r`, defer refuses.
- Not for "nobody looked at it yet". That seed is `captured`.

**`abandoned`: dropped without a ruling, or the idea is no longer wanted.**
- Example: `seeds abandon <id> -r "the vendor dropped the API"`.
- Not for "a newer seed replaces it". Use `seeds supersede <old> --by <new>`.
  It links both seeds and resolves the old one with a pointer to the new one.

**`trellis` marker: a resolved seed became a standing principle.**
- Only `seeds trellis` sets it. Never set it by hand.

**`seeds reopen <id>`: a new fact undoes a ruling or a deferral.**
- Example: the deferral said "revisit when bd 1.2 ships", and bd 1.2 shipped.
- Not to add detail to a resolved seed. Append a dated note instead
  (`seeds update <id> --append -`).

**Open questions live in the body.**
```
## Open questions

- Which store format? (a) one file per seed (b) SQLite

RULED 2026-12-02 (user): (a) one file per seed.
```
Write each question as one list item, with its options. Rule it with an
appended dated RULED line. Until that line exists, the list holds the seed open.

### Correcting vs. Superseding (classify BEFORE you edit)
When earlier text in a body is wrong, ask: **was it FALSE, or a position we MOVED PAST?**
- **A fact that turned out FALSE is corrected in place** with
  `seeds update <id> --edit OLD NEW` (OLD is one exact span, copied from
  `seeds show`). Add no note; the old value lives in git (`seeds history <id>`).
- **A position that was MOVED PAST is kept, and a labelled, dated note is
  appended** with `seeds update <id> --append`, labelled RULED, UPDATE or
  CORRECTION:

```
UPDATE YYYY-MM-DD: <what changed, and why the earlier position no longer holds>
```

Never rewrite or delete the old position: it is what stops the question being
re-litigated. The known failure is misfiling: a false fact left standing above
its correction, or a moved-past position rewritten as if never held. The
`> [!SUPERSEDED] YYYY-MM-DD — <reason>` marker, as the first line under a
heading, is still valid but optional; `seeds check` refuses a misplaced or
reasonless one.

### Viewing
- `seeds list` - All non-terminal seeds
- `seeds show <id>` - Detailed view; the body renders live content, with superseded text dropped and its heading + marker line kept
- `seeds show <id> --full` - Detailed view including superseded text
- `seeds tree <id>` - Hierarchy and relationships
- `seeds history <id>` - How the seed changed, one line per commit: date, author, changed fields, subject. Structures and labels; never summarises, so the reading is yours
- `seeds export --json` - The whole corpus as JSONL on stdout, for STRUCTURED extraction (pipe it into DuckDB and query it as a table). For text search across repos, use the rg recipe above instead

### Displaying Seeds to User
Claude Code CLI truncates bash output, so users can't see full seed content from `seeds show`.

**When to display**: If user asks to see a seed, or you're about to discuss a seed together, paste the seed content in your response text so the user can see it.

**When NOT to display**: If reading seeds for your own context/understanding, no need to show the user.

**How**: Run `seeds show <id>`, then paste the output in your response. The bash output comes to you fully even if truncated on user's screen.

### Relationships
- `seeds link <id> --relates-to <other-id>` - Link seeds (default: relates-to)
- `seeds link <id> --relates-to <other-id> --type=questions` - Typed relationship
- `seeds supersede <old> --by <new>` - Record that a newer seed replaces an older one: links both, resolves an open <old> (resolve gate applies; `--allow-open` overrides), or appends a dated SUPERSEDED line to a closed <old> and keeps its ruling

### Recovering What A Session Worked Out
- `seeds glean` - Reads THIS session's Claude Code transcript, extracts the
  questions raised, decisions with their rationale, figures somebody measured
  and corrections the user made, subtracts everything a seed already says, and
  prints what is left. Nothing here judges a candidate and nothing calls a
  model; deciding which are worth keeping is yours

**`glean` cannot see a sub-agent's transcript.** It globs one level of the
project's transcript directory, and a dispatched agent writes into a
`subagents/` subdirectory, so everything worked out inside one is invisible to
it — including under `--all`. If you fan work out to sub-agents, whatever they
established survives only as what you chose to relay. Capture it yourself
before the handoff closes, or extract their text deliberately; do not assume a
later `glean` will catch it.

**Do not glean from your own context.** Run the verb. Post-compaction context
is summarised, and what summarisation drops is exact figures, verbatim user
quotes, and things mentioned but never acted on — precisely the set glean
exists to recover. The failure is silent and shape-dependent: it looks fine in
a short session and fails in the long ones that need it most.

### Auditing The Thinking (not the files)
Three different questions, and it is worth keeping them apart:
- `seeds check` - are the FILES valid? Gates; exits non-zero on a violation
- `seeds doctor` - is the STORE healthy? Dangling edges, prefix, a corpus that reads
- `seeds winnow` - is the THINKING still sound? A deferral nobody came back to,
  a resolution resting on a figure that has moved, two resolved seeds that
  cannot both be right. Read-only, always exits 0 — a semantic finding that can
  fail a build is one people learn to bypass
- `bd list --status=closed --json | seeds candidates -` - which seeds did
  recently-closed beads claim to discharge? Closes the loop back from work to
  the deliberation that produced it

`winnow` separates FACTS (no judgment needed, fully testable) from CANDIDATES
(the verb narrowing, allowed to be wrong) and the separation is the design: one
soft false positive in a single undifferentiated list discredits the factual
half, and then the whole report stops being read.

### Durable Principles
- `seeds trellis <id> --to <file> --as "<principle>"` - Promote a matured seed
  into always-on project context (CLAUDE.md / AGENTS.md / README), so future
  work is trained along it instead of rediscovering it

### One-Time and Housekeeping
- `seeds migrate` - Run once in each store after upgrading to 0.8.0: the retired status `exploring` becomes `captured`, and a trellis tag becomes the `trellis` marker
- `seeds retype --from X --to Y` - Bulk-remap one seed type to another
- `seeds normalize` - Rewrite every file in the store's current canonical form
- `seeds skills` - Manage the Claude Code skills shipped with seeds

### Session End
- `seeds check` - Verify the seed files; exits non-zero on a violation

### Gating Commits (one line, the same in every repo)
The commit-path check is `seeds check --gate`. Wire it as exactly this
justfile recipe, reached from the repo's pre-commit hook — do not write a
wrapper script or a variant:

```
seeds-check:
    @command -v seeds >/dev/null 2>&1 || exit 0; seeds check --gate
```

`--gate` runs the violations tier plus `--against-git` (never `--smells`), and
passes silently in a repo with no seed store. When it refuses an intended mass
rewrite, confirm with `SEEDS_GATE_CONFIRM=1 git commit …` — never
`--no-verify`, which skips every other hook too. One rewrite is confirmed
once, on its commit: when the store equals HEAD, `--gate` compares nothing
and passes, so a later commit or a clean-tree push gate does not refuse it
again. Only `--gate` reads
`SEEDS_GATE_CONFIRM`: a hook that runs plain `seeds check --against-git`
ignores it, so wire the hook to `--gate`. A `seeds rename-prefix` needs no
confirmation: the gate reads it as a rename.

### Project Prefix
Every seed ID carries a project prefix (e.g., `myproj-7`), recorded in
`.seeds/config.yaml`. `seeds init` defaults the prefix to the project
directory name; `seeds rename-prefix` changes it later.

- `seeds prefix` - Show the current project prefix
- `seeds rename-prefix <new>` - Rewrite all IDs (including children +
  relationships), rename the seed files, and rewrite ID references inside
  seed bodies to use a new prefix
- `seeds rename-prefix <new> --dry-run` - Preview the rename without
  writing; lists ID renames and snippet pairs for each body reference
- `seeds rename-prefix <new> --no-rewrite-bodies` - Skip rewriting ID
  references inside title/body/resolution
"""


PRIME_SHORT_OUTPUT = """# seeds Workflow Context

> **Context Recovery**: this is the short form, injected at session start and after compaction.
> Run `seeds prime --full` for the full reference: capture examples, every command, current seeds.

## Seed or bead? (decide BEFORE you file anything)
- **Unruled → seed.** A question, an option list, a "Not ruled. Directions: (a)… (b)…", a design fork inside a bug report. The person rules; the seed holds the argument.
- **Ruled → bead.** Work with a decision behind it. A bead's `--design` field holds only decisions already made.
- A report that is part defect, part design question is BOTH: a bead for the defect, a seed for the fork.
- Confirming a decision records it in the seed; it does not authorize building it.

## Capture the journey, not just the conclusion
- Capture DURING the work: what you checked and why, what you found (with counts), what the user said (verbatim).
- Eliminated options and invalidated assumptions are worth a line each.
- **Fence** anything that must stay verbatim (logs, output, SQL, tracebacks). Bodies are formatted on write; unfenced literals get mangled.

## Essential Commands
- `seeds jot "thought"`: capture in one line, title only
- `seeds create -t "Title" --type idea|question|decision|exploration --content-file F`: a seed with a body; keep multi-paragraph bodies out of argv
- `seeds ready` · `seeds list` · `seeds show <id>` · `seeds search "<regex>"`: find and read
- `seeds update <id> --append -` (body on stdin): add to a seed's deliberation, the normal way to write to an existing seed
- **WARNING**: `-c/--content` REPLACES a body and is refused on any non-empty one. Never use it to add.
- **Never send a write's stderr to /dev/null.** A refused write exits 1 and prints the reason and any hint on stderr. Sending only stdout there is fine.
- To keep a refusal visible: `out=$(seeds <command> ... 2>&1) || echo "$out"`

## Statuses (`seeds prime --full` has examples)
- `captured`: the discussion is open. Use it for every new idea. Activity is not a status.
- `resolved`: a ruling exists. Resolve in the SAME turn it arrives: `seeds resolve <id> -r "<ruling>"`. Not to mean "shipped".
- `--asks-for-work` on resolve: the ruling asks for beads. Not for a position or a principle.
- `deferred`: a decision to wait: `seeds defer <id> -r "revisit when ..."`. Not for "nobody looked yet".
- `abandoned`: dropped without a ruling (`abandon -r "why"`). A newer seed replaces it? `seeds supersede <old> --by <new>`.
- `seeds reopen <id>`: a new fact undoes a ruling or a deferral.
- Open questions: list them under `## Open questions`. Rule them with an appended `RULED YYYY-MM-DD (who): ...` line.

## Correcting what a seed says
- A fact that turned out **false**: fix it in place with `seeds update <id> --edit OLD NEW`.
- A position we **moved past**: append a dated note (`RULED YYYY-MM-DD: …`, `UPDATE …`). Do not delete the old position.

## Session end
- `seeds check`, then commit `.seeds/seeds/*.md` like any source file. There is no export step.
- Commit new seed files BEFORE starting implementation, so they don't get swept into the implementation's commits.
"""
"""The default ``seeds prime``: hook-sized, injected at every session start and
compaction by the plugin's hooks (bead seeds-oiy, ruled on seed seeds-i9y6.1).

It is sized against ``bd prime`` (~3,300 characters), which the beads plugin
injects the same way; a test pins a budget so it cannot quietly grow back into
the ~6,000-token document that nothing could afford to inject. Everything else
lives in :data:`PRIME_OUTPUT`, printed by ``seeds prime --full``. "Seed or
bead?" leads because putting deliberation into beads is the failure this form
exists to stop (seed seeds-i9y6)."""


CONVERSION_BANNER = """\
> **⚠ THIS PROJECT'S SEED STORE IS OUT OF DATE — run `seeds convert` first.**
> `.seeds/` still holds the pre-0.7 `seeds.jsonl` and no `.seeds/seeds/` tree.
> Every command below that reads or writes seed data will refuse until the
> conversion is run. **Existing seeds are NOT lost**, and the project-state
> section at the end of this document is missing for that reason and no other."""

CONVERSION_NOTICE = """\
## Current Seeds

**Unavailable — this project has not been converted to the seed-file store.**

`.seeds/seeds.jsonl` is present and `.seeds/seeds/` is not, so the block that
normally goes here — counts, recently updated, open questions, tag
clusters — could not be built.

**Do not read that absence as "this project has no seeds."** Nothing has been
lost and nothing has been read: this command deliberately does not open the
pre-0.7 store, so it cannot even tell you how many seeds are waiting.

Recovery, once, in this repo:

```
seeds convert    # then re-run `seeds prime`
```"""


_STATUS_ICONS = {
    SeedStatus.CAPTURED: "○",
    SeedStatus.EXPLORING: "◐",
    SeedStatus.DEFERRED: "◌",
    SeedStatus.RESOLVED: "●",
    SeedStatus.ABANDONED: "✗",
}


def _format_line(record: SeedRecord) -> str:
    """Render a seed as a compact one-liner for the digest."""
    icon = _STATUS_ICONS.get(record.status, "?")
    tags = f" [{', '.join(record.tags)}]" if record.tags else ""
    return f"- {icon} {record.id}: {record.title}{tags}"


def build_digest(
    store: Store,
    *,
    limit_recent: int = 20,
    limit_tag_clusters: int = 15,
) -> str:
    """Build the project-state digest section appended to the prime output.

    Surfaces what the agent would otherwise need 3-6 discovery commands to
    rebuild: counts, recently-updated seeds, open questions, and the
    tag-cluster shape of the project. An unmigrated ``exploring`` seed is
    counted as captured, and a notice names ``seeds migrate``. Body content is
    intentionally omitted — agents can ``seeds show <id>`` for detail.
    """
    all_seeds = store.list_seeds(include_terminal=True)
    if not all_seeds:
        return (
            "\n## Current Seeds\n\n"
            '_Project is empty. Start with `seeds jot "first idea"`._\n'
        )

    open_seeds = [s for s in all_seeds if not is_terminal(s)]
    status_counts = Counter(s.status for s in open_seeds)

    lines: list[str] = []
    lines.append("")
    lines.append("## Current Seeds")
    lines.append("")
    exploring = status_counts[SeedStatus.EXPLORING]
    lines.append(
        f"**Counts:** {len(all_seeds)} total · {len(open_seeds)} open "
        f"({status_counts[SeedStatus.CAPTURED] + exploring} captured, "
        f"{status_counts[SeedStatus.DEFERRED]} deferred)"
    )
    if exploring:
        lines.append("")
        lines.append(_migrate_notice(exploring))

    # Recently updated (any status) — only show meaningful section if there's data
    recent_seeds = store.list_seeds(include_terminal=True, sort_by="updated")[
        :limit_recent
    ]
    if recent_seeds:
        lines.append("")
        lines.append(f"### Recently Updated (top {len(recent_seeds)})")
        for seed in recent_seeds:
            lines.append(_format_line(seed))

    # Open questions (question-type, not terminal)
    open_questions = store.list_seeds(
        seed_type=SeedType.QUESTION.value, include_terminal=False
    )
    if open_questions:
        lines.append("")
        lines.append(f"### Open Questions ({len(open_questions)})")
        for seed in open_questions:
            lines.append(_format_line(seed))

    # Tag cluster summary
    tag_counts: Counter[str] = Counter()
    for seed in open_seeds:
        for tag in seed.tags:
            tag_counts[tag] += 1
    if tag_counts:
        lines.append("")
        top_tags = tag_counts.most_common(limit_tag_clusters)
        rendered = ", ".join(f"{tag} ({count})" for tag, count in top_tags)
        lines.append(f"### Top Tag Clusters\n{rendered}")

    lines.append("")
    return "\n".join(lines)


def build_store_line(store: Store) -> str:
    """The short form's whole digest: one computed count line.

    The lists (recent, questions, tags) live in ``--full``. The short form only
    says how much is there and where to look next. A store that still holds the
    retired status ``exploring`` gets one more sentence that names
    ``seeds migrate``, because the store has not been migrated to 0.8.0.
    """
    all_seeds = store.list_seeds(include_terminal=True)
    questions = store.list_seeds(
        seed_type=SeedType.QUESTION.value, include_terminal=False
    )
    line = (
        f"**Store:** {len(all_seeds)} seeds · {len(questions)} open questions. "
        "`seeds ready` shows what needs attention."
    )
    exploring = sum(1 for s in all_seeds if s.status == SeedStatus.EXPLORING)
    if exploring:
        line += f" {_migrate_notice(exploring)}"
    return line


def _migrate_notice(count: int) -> str:
    """One sentence: the store has not been migrated to 0.8.0."""
    return (
        f"{count} seed(s) still have the retired status `exploring`: "
        "run `seeds migrate` once."
    )


def get_prime_output(
    store: Store | None = None,
    *,
    full: bool = False,
    include_digest: bool = True,
    digest_limit: int = 20,
    unconverted: bool = False,
) -> str:
    """Get the prime output for AI context injection.

    ``full`` picks the whole reference (:data:`PRIME_OUTPUT`) over the short,
    hook-sized default (:data:`PRIME_SHORT_OUTPUT`).

    If ``store`` is supplied and ``include_digest`` is true, appends project
    state after the static text: the full digest (counts, recent activity,
    questions, tag clusters) for ``full``, the one count line for
    the short form. ``digest_limit`` caps the full digest's "Recently Updated"
    entries and has nothing to cap in the short form.

    ``unconverted`` wraps the static text in the two-part conversion notice
    instead, in either form — see the module docstring on why it is two parts
    and why this still returns a usable document.
    """
    body = (PRIME_OUTPUT if full else PRIME_SHORT_OUTPUT).strip()
    if unconverted:
        return f"{CONVERSION_BANNER}\n\n{body}\n\n{CONVERSION_NOTICE}"
    if store is None or not include_digest:
        return body
    if not full:
        return body + "\n\n" + build_store_line(store)
    return body + "\n\n" + build_digest(store, limit_recent=digest_limit).lstrip("\n")
