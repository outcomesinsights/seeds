"""seeds CLI entry point."""

from __future__ import annotations

import dataclasses
import functools
import json
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import IO, Any, NamedTuple, NoReturn

import click

from seeds import __version__, claude_plugin
from seeds.beads import (
    beads_in_use,
    query_bead_ids,
)
from seeds.candidates import (
    DEFAULT_SINCE_DAYS,
    CandidatesError,
    find_candidates,
    load_bead_records,
)
from seeds.candidates import format_report as format_candidates_report
from seeds.candidates import report_as_dict as candidates_as_dict
from seeds.check import (
    Finding,
    GitComparison,
    GitUnavailable,
    check_against_git,
    check_smells,
    check_violations,
    exploring_ids,
    format_findings,
)
from seeds.conformance import CONFORMANCE_CAP, Pile, conformance_piles
from seeds.convert import (
    LEGACY_EDIT_RECOVERY,
    LEGACY_RECOVERY,
    ConversionError,
    LegacyActivity,
    convert,
    legacy_activity,
    legacy_findings,
    preview_ids,
)
from seeds.convert import format_report as format_conversion_report
from seeds.gate import ALLOW_OPEN_FLAG, refusal_lines, resolution_blockers
from seeds.gitstage import git_text
from seeds.glean import (
    AUTO_TAG,
    GleanError,
    auto_create,
    format_report,
    glean_transcript,
    list_transcripts,
    mark_gleaned,
    read_gleaned,
    resolve_session_id,
    transcript_path,
    transcripts_dir,
)
from seeds.history import format_history, seed_history
from seeds.jsonexport import ExportError, export_json
from seeds.legacy import DB_FILE, JSONL_FILE
from seeds.migrate import TRELLIS_RESOLUTION_PREFIX, migrate_store
from seeds.models import (
    DEFAULT_PREFIX,
    RelationType,
    SeedMark,
    SeedStatus,
    SeedType,
    find_id_ref_candidates,
    is_allowlisted_prose,
    now_utc,
    parse_since,
    sanitize_prefix,
)
from seeds.seedfile import (
    MDFORMAT_CONFIG,
    SeedFileError,
    SeedRecord,
    read_seed_file,
    render_body,
    render_seed_file,
    seed_files_dir,
    write_mdformat_config,
    write_seed_file,
)
from seeds.store import (
    CONFIG_FILE,
    SEEDS_DIR,
    Store,
    StoreError,
    find_seeds_dir,
    is_terminal,
    legacy_jsonl_beside_tree,
    needs_conversion,
    new_record,
    questions_asked_about,
    relates_to,
)
from seeds.winnow import (
    FLAVORS,
    report_as_dict,
    winnow,
)
from seeds.winnow import format_report as format_winnow_report


def _uninitialized_error(seeds_dir: Path) -> str:
    """The right recovery to name when there is no store.

    Three states hide behind "no seed files", and sending all of them to
    `seeds init` is wrong for the one that matters most. A repo that has not
    converted yet still carries the pre-0.7 `.seeds/seeds.jsonl`, and `seeds
    init` refuses there, reporting the directory as already initialized -- the
    same closed loop bead seeds-1j3 broke for the database, in its new shape.
    That repo needs `seeds convert`, not `seeds init`.
    """
    if not seeds_dir.exists():
        return "Error: seeds not initialized. Run 'seeds init' first."

    if needs_conversion(seeds_dir):
        return (
            f"Error: no seed files in {seed_files_dir(seeds_dir)}, but "
            f"{seeds_dir / JSONL_FILE} is present.\n"
            "This project has not been converted to the seed-file store yet. "
            "Run 'seeds convert'."
        )
    return "Error: seeds not initialized. Run 'seeds init' first."


def _resolve_seeds_dir() -> Path:
    """The ``.seeds`` this invocation is about, whether or not it is usable."""
    return find_seeds_dir() or Path.cwd() / SEEDS_DIR


class Context:
    """CLI context object holding the seed-file store."""

    def __init__(self) -> None:
        self.store: Store | None = None

    def get_store(self) -> Store:
        """The store for the nearest ``.seeds`` directory.

        Exits with an error naming the right recovery when there is no store
        to read -- see :func:`_uninitialized_error`.
        """
        if self.store is None:
            seeds_dir = _resolve_seeds_dir()
            store = Store(seeds_dir)
            if not store.is_initialized():
                click.echo(_uninitialized_error(seeds_dir), err=True)
                sys.exit(1)
            self.store = store
        return self.store

    def ensure_init(self) -> Store:
        """Ensure the store exists, error if not."""
        return self.get_store()


pass_context = click.make_pass_decorator(Context, ensure=True)


def _validate_id_refs(
    store: Store, texts: list[str | None], allow_unknown: bool
) -> None:
    """Verify every project-prefixed token in ``texts`` names something real.

    Catches the common failure where an agent drafts a body like
    ``see seeds-117`` — or, now that IDs are base36, ``see seeds-zq4x`` — with
    an ID that never existed. Each ``<prefix>-…`` token is a candidate, checked
    in turn against:

    1. **seed IDs** — the store;
    2. **prose** — :data:`~seeds.models.PROSE_REF_ALLOWLIST`, because
       ``<prefix>-<word>`` is ordinary English ("a seeds-native workflow") and
       no rule of shape separates it from a base36 hash;
    3. **bead IDs** — ``bd`` itself, asked only about the tokens still
       unmatched, since beads share the project prefix and recording bead
       lineage in a seed is a supported workflow, not a hallucination. Asking
       only about leftovers keeps the subprocess off the happy path and out of
       projects with no beads (see :mod:`seeds.beads`).

    There used to be a step between 1 and 3: a sibling ``.beads/issues.jsonl``
    read as a cheap export. It was retired with JSONL on 2026-09-13 and frozen
    wherever it survived, so it vouched for beads deleted since and
    ``bd`` never got the chance to deny them (bead seeds-dlq).

    Anything still unmatched is a hallucination: exit with an error listing it,
    unless ``allow_unknown`` is true. When beads is in use but could not be
    consulted, the error says so rather than implying the check was complete.
    """
    if allow_unknown:
        return
    prefix = store.get_prefix()
    candidates: set[str] = set()
    for text in texts:
        if not text:
            continue
        candidates.update(find_id_ref_candidates(text, prefix))
    if not candidates:
        return
    unknown = sorted(
        ref
        for ref in candidates
        if not store.exists(ref) and not is_allowlisted_prose(ref, prefix)
    )
    if not unknown:
        return

    live_bead_ids = query_bead_ids(store.seeds_dir, unknown)
    if live_bead_ids is not None:
        unknown = [ref for ref in unknown if ref not in live_bead_ids]
        if not unknown:
            return

    click.echo(
        "Error: seed body references unknown IDs: " + ", ".join(unknown),
        err=True,
    )
    if live_bead_ids is None and beads_in_use(store.seeds_dir):
        click.echo(
            "  Note: `bd` could not be consulted, so any of these that name"
            " beads could not be checked. Run `bd show <id>` to confirm one.",
            err=True,
        )
    click.echo(
        "  Fix the references, or pass --allow-unknown-refs to override.",
        err=True,
    )
    click.echo(
        "  If one is prose rather than an ID, add its suffix to"
        " PROSE_REF_ALLOWLIST in seeds/models.py.",
        err=True,
    )
    sys.exit(1)


class GuardCopy(NamedTuple):
    """The caller-specific half of :func:`_guard_content_replacement`'s refusal.

    Every field is required and there is deliberately **no default**. The
    defect this type exists to prevent was a second caller silently inheriting
    the first caller's prose: ``answer`` reused the guard and was handed
    ``update``'s remediation, which told the user to pass a ``--content`` flag
    that ``answer`` does not have. A default set to either caller's wording
    would reintroduce exactly that, and the next caller would ship the same bug
    again -- so adding a caller has to mean stating its own remediation.

    The rule the two shipped instances of this bug share: **the remediation a
    command prints must be a command that works for THAT command.** Assert it.
    """

    reason: str
    """Why the seed is protected, as a predicate: "has already been answered"."""

    subject: str
    """What would do the discarding: ``--content``, or "answering again"."""

    append_cmd: str
    """A ready-to-paste command that adds to the body instead of replacing it."""

    replace_cmd: str
    """A ready-to-paste command that discards the body on purpose."""


def _guard_content_replacement(record: SeedRecord, copy: GuardCopy) -> None:
    """Refuse a wholesale body replacement that would discard accumulated thinking.

    ``-c`` sits one keystroke from ``-a`` and replaces the whole body without
    warning, which for a deliberation store is a sharp edge pointed at the
    thing being kept. The gate is whether deliberation *exists*, never how much
    of it there is: a short seed refined over a week deserves more protection
    than a long one mispasted ten seconds ago.

    So the test is only "a non-empty body exists". A seed with an empty body
    takes the replacement silently, because there is nothing to lose; any
    other body is refused non-zero, and ``--replace`` is the one deliberate
    override. That includes a body never touched since ``seeds create``: whole
    deliberations are written at create time (``--content-file``, the cutting
    and glean skills), and exempting a never-edited body is how one of those
    was lost (seeds-3iqb). A botched capture is fixed with ``--replace``.

    The *decision* above is shared by every caller; the *prose* is not, and
    arrives in ``copy``. See :class:`GuardCopy` for why that is mandatory
    rather than defaulted.
    """
    if not record.body.strip():
        return

    first_line = record.body.strip().splitlines()[0]
    if len(first_line) > 72:
        first_line = first_line[:69] + "..."

    click.echo(
        f"Error: {record.id} {copy.reason} -- {copy.subject} "
        f"would discard {len(record.body)} characters of deliberation.",
        err=True,
    )
    click.echo(f"  Would discard: {first_line}", err=True)
    click.echo(f"  Add to it instead:      {copy.append_cmd}", err=True)
    click.echo(f"  Discard it on purpose:  {copy.replace_cmd}", err=True)
    click.echo(
        "  --replace does not erase anything: the old body survives in the "
        "seed file's git history and needs separate scrubbing.",
        err=True,
    )
    sys.exit(1)


def _clean_tags(raw: Sequence[str]) -> list[str]:
    """Strip and de-duplicate requested tags, preserving the order given.

    Blanks are dropped rather than rejected: ``--add-tag ''`` then shows up as
    "0 added" like any other request that changed nothing.
    """
    return list(dict.fromkeys(t.strip() for t in raw if t.strip()))


def _reject_ambiguous_tag_flags(
    tags: str | None, add: Sequence[str], remove: Sequence[str]
) -> None:
    """Refuse tag flag combinations whose intent cannot be read off the command.

    Two shapes are ambiguous and both exit non-zero before anything is written:
    ``--tags`` (which replaces the whole set) alongside either additive flag,
    and the same tag passed to both ``--add-tag`` and ``--remove-tag``. Picking
    a precedence order for either would just make the surprise silent, which is
    the failure this pair of flags exists to remove.
    """
    if tags is not None and (add or remove):
        click.echo(
            "Error: --tags replaces the whole tag set, so combining it with "
            "--add-tag/--remove-tag is ambiguous.",
            err=True,
        )
        click.echo("  Reset the set, or edit it -- run them as two commands.", err=True)
        sys.exit(1)

    both = [t for t in _clean_tags(add) if t in set(_clean_tags(remove))]
    if both:
        click.echo(
            "Error: tag(s) passed to both --add-tag and --remove-tag: "
            + ", ".join(both),
            err=True,
        )
        sys.exit(1)


STDIN_SENTINEL = "-"
"""``--content -``: read the new body from stdin rather than from argv."""


def _resolve_content(content: str | None, content_file: str | None) -> str | None:
    """Collapse ``--content``/``--content-file`` into the single body to store.

    Shared by ``create`` and ``update``, which spell the three routes to a body
    identically on purpose: an agent that learned ``--content-file`` on one
    should not discover the other refuses it (seeds-3mt -- two sub-agents
    assumed ``create`` had it within the same hour, and both shipped a
    create-then-update workaround).

    A body worth protecting is a body nobody wants in argv. Folding a
    divergence means reproducing the whole existing text verbatim as one shell
    word -- for an agent, reading it into context and re-emitting it, roughly
    twice the body in tokens, where a truncation or a mangled quote corrupts
    deliberation without saying so. So the same text can arrive from a file, or
    on stdin.

    Stdin is the sentinel ``-`` on the EXISTING ``--content`` option rather
    than a third flag: where the body came from is not a different kind of
    update. ``--content-file -`` is refused for the same reason -- one spelling
    for stdin, not two.

    Combining the two options is refused rather than resolved by a precedence
    rule, matching :func:`_reject_ambiguous_tag_flags`: a silent winner is the
    surprise, not the error.

    A trailing newline is dropped, because every editor and ``>`` redirect adds
    one and ``-c TEXT`` never carries one -- keeping it would make the same
    body differ by its delivery route. Returns ``None`` when neither option was
    passed -- which ``update`` reads as "leave the body alone" and ``create``
    as an empty body; an empty file or empty stdin returns ``""``, a deliberate
    blanking that on ``update`` still has to clear the guard.
    """
    if content is not None and content_file is not None:
        click.echo(
            "Error: --content and --content-file both supply the new body, so "
            "passing both is ambiguous.",
            err=True,
        )
        click.echo(
            "  Pick one: -c TEXT, --content-file PATH, or --content - for stdin.",
            err=True,
        )
        sys.exit(1)

    if content_file == STDIN_SENTINEL:
        click.echo(
            "Error: --content-file takes a path; read stdin with --content -.",
            err=True,
        )
        sys.exit(1)

    if content_file is not None:
        path = Path(content_file)
        if not path.is_file():
            click.echo(
                f"Error: --content-file: not a readable file: {content_file}",
                err=True,
            )
            sys.exit(1)
        return path.read_text(encoding="utf-8").rstrip("\n")

    if content == STDIN_SENTINEL:
        return sys.stdin.read().rstrip("\n")

    if content is not None and "\n" in content:
        # A body that spans lines does not come through argv. Not a length
        # rule and not a taste rule -- argv is where the shell has already had
        # its turn. In a double-quoted word every POSIX shell substitutes
        # `backticks` and $expansions BEFORE the command runs, so a body
        # quoting a command is silently replaced by that command's OUTPUT, and
        # seeds receives text it cannot tell from what the author meant. It is
        # also arbitrary execution: a body quoting `rm -rf ...` runs it.
        #
        # Measured on the corpus this was written against: 44% of 1,904 seed
        # bodies contain a backtick, and 87% span lines. Six incidents in three
        # months, two of them silent content loss discovered later.
        #
        # Single-line content is still accepted: it is one short shell word an
        # author can see, and 2 of 230 single-line bodies carried a backtick.
        # The routes below never touch a shell word at all.
        click.echo(
            "Error: --content took a body that spans lines, and argv is not a "
            "safe way to carry one.",
            err=True,
        )
        click.echo(
            "  Every POSIX shell substitutes `backticks` and $expansions "
            "inside a double-quoted word before seeds ever runs, so a body "
            "quoting a command is replaced by that command's output -- "
            "silently, and seeds cannot tell.",
            err=True,
        )
        click.echo("  Use one of these instead:", err=True)
        click.echo("    --content-file PATH        read the body from a file", err=True)
        click.echo("    --content -                read it from stdin", err=True)
        click.echo(
            "    ... < body.md              or a QUOTED heredoc, <<'EOF' -- "
            "unquoted <<EOF still interpolates",
            err=True,
        )
        sys.exit(1)

    return content


def _flags_meant(append_text: str | None, allow_unknown_refs: bool) -> str:
    """The trailing flags a corrected ``update`` command should carry.

    A flag-shaped ``--append`` value is almost always a flag the author meant
    to pass, so a suggestion that dropped it would just trade one wrong command
    for another (seeds-4s8's report swallowed ``--allow-unknown-refs``).
    """
    flags = []
    if append_text is not None and append_text.startswith("--"):
        flags.append(append_text)
    if allow_unknown_refs and "--allow-unknown-refs" not in flags:
        flags.append("--allow-unknown-refs")
    return "".join(f" {shlex.quote(f)}" for f in flags)


def _reject_append_with_replacement(
    seed_id: str,
    append_text: str | None,
    content: str | None,
    content_file: str | None,
    allow_unknown_refs: bool,
) -> None:
    """Refuse ``--append`` alongside any route that replaces the body.

    Appending adds to the body and ``-c``/``--content-file``/``--content -``
    replace it, so a command carrying both cannot mean both. Applying them in
    sequence -- the old behaviour -- replaced the deliberation and appended to
    the replacement, silently, exit 0 (seeds-4s8: it wiped a real seed's
    measured deliberation). Refused rather than ranked, for the same reason as
    :func:`_reject_ambiguous_tag_flags`.
    """
    if append_text is None or (content is None and content_file is None):
        return

    replacing = []
    if content == STDIN_SENTINEL:
        replacing.append("--content -")
    elif content is not None:
        replacing.append("--content")
    if content_file is not None:
        replacing.append("--content-file")

    click.echo(
        f"Error: --append adds to the body and {' / '.join(replacing)} "
        "replaces it, so passing both is contradictory. Nothing was changed.",
        err=True,
    )
    flags = _flags_meant(append_text, allow_unknown_refs)
    # Suggest both commands in the route the author already chose -- a file,
    # stdin, or argv -- so either can be run as printed.
    pipe = ""
    if content_file not in (None, STDIN_SENTINEL):
        path = shlex.quote(str(content_file))
        add = f"--append -{flags} < {path}"
        replace = f"--content-file {path}{flags}"
    elif content == STDIN_SENTINEL:
        add = f"--append -{flags}"
        replace = f"--content -{flags}"
        pipe = "... | "
    else:
        add = f'--append "..."{flags}'
        replace = f'--content "..."{flags}'
    click.echo("  Pick one, as its own command:", err=True)
    click.echo(f"    Add to the body:   {pipe}seeds update {seed_id} {add}", err=True)
    click.echo(
        f"    Replace the body:  {pipe}seeds update {seed_id} {replace}", err=True
    )
    sys.exit(1)


def _reject_edit_with_body_route(
    edit: tuple[str, str] | None,
    append_text: str | None,
    content: str | None,
    content_file: str | None,
) -> None:
    """Refuse ``--edit`` alongside any other route that writes the body.

    ``--edit`` changes one span of the body; ``-c``/``--content-file``/
    ``--content -`` replace all of it and ``--append`` adds to it. A command
    carrying ``--edit`` and one of those cannot mean both, so it is refused
    rather than ranked -- the same shape as
    :func:`_reject_append_with_replacement` (seeds-4s8).
    """
    if edit is None:
        return
    others = []
    if content == STDIN_SENTINEL:
        others.append("--content -")
    elif content is not None:
        others.append("--content")
    if content_file is not None:
        others.append("--content-file")
    if append_text is not None:
        others.append("--append")
    if not others:
        return
    click.echo(
        f"Error: --edit changes one span of the body and {' / '.join(others)} "
        "also writes it, so passing both is contradictory. Nothing was changed.",
        err=True,
    )
    click.echo("  Run them as separate commands.", err=True)
    sys.exit(1)


def _apply_edit(record: SeedRecord, old: str, new: str) -> None:
    """Replace the one occurrence of ``old`` in the body with ``new``.

    ``old`` is matched against the body as stored, which is also what
    ``seeds show`` prints (show drops superseded scopes, but never rewrites a
    line), so text copied from ``show`` matches. It must occur exactly once:
    zero means the text is not there, two or more means the edit cannot say
    which one it means. Both exit non-zero, name the count, and write nothing.
    """
    if not old:
        click.echo(
            "Error: --edit OLD is empty, so it names no span of the body. "
            "Nothing was changed.",
            err=True,
        )
        sys.exit(1)
    count = record.body.count(old)
    if count != 1:
        click.echo(
            f"Error: --edit OLD occurs {count} times in {record.id}'s body; it "
            "must occur exactly once. Nothing was changed.",
            err=True,
        )
        if count == 0:
            click.echo(
                f"  Copy OLD from the body as `seeds show {record.id}` prints it.",
                err=True,
            )
        else:
            click.echo(
                "  Widen OLD with surrounding text until it names one span.",
                err=True,
            )
        sys.exit(1)
    record.body = record.body.replace(old, new, 1)


def _seeds_flag_names() -> frozenset[str]:
    """Every long option name any seeds command accepts, read off the Click tree.

    Walked at runtime rather than kept as a list, so a flag added to any
    command is covered by :func:`_reject_swallowed_flag` the moment it exists.
    ``--help`` is added by hand because Click builds the help option per
    invocation instead of storing it in ``params``.
    """
    names = {"--help"}
    pending: list[click.Command] = [main]
    while pending:
        command = pending.pop()
        for param in command.params:
            if isinstance(param, click.Option):
                names.update(
                    o
                    for o in (*param.opts, *param.secondary_opts)
                    if o.startswith("--")
                )
        if isinstance(command, click.Group):
            pending.extend(command.commands.values())
    return frozenset(names)


class SwallowCopy(NamedTuple):
    """How :func:`_reject_swallowed_flag` words its refusal for one option.

    ``stdin_purpose`` is set only for an option with a stdin route (``OPTION
    -``), and names what that route is for ("append text", "write a body").
    ``file_route`` is an extra working command for an option that can also
    read a file.
    """

    option: str
    takes: str
    command: str
    outcome: str = "Nothing was changed."
    stdin_purpose: str | None = None
    file_route: str | None = None
    placeholder: str = '"..."'
    """What stands in for the option's text in the corrected command: one
    ``"..."`` per value, so a two-value option (``--edit OLD NEW``) prints a
    command that can actually be run."""


def _reject_swallowed_flag(value: str | None, copy: SwallowCopy) -> None:
    """Refuse a free-text option value that is really the next flag.

    A value-taking option gets whatever token follows it, so ``--append
    --allow-unknown-refs`` appended the literal text "--allow-unknown-refs"
    and dropped the flag (seeds-4s8), and ``create -c --allow-unknown-refs`` and
    ``resolve ID --resolution --force`` did the same, exit 0 (seeds-7ib).

    What counts as swallowed depends on whether the option has another way in:

    * With a stdin route (``--append -``, ``--content -``), any argv value
      starting with "--" is refused, and the refusal names that route -- text
      that really starts with dashes arrives that way, where nothing can have
      been swallowed.
    * Without one (``--title``, ``--resolution``, ``--reason``, ``--as``,
      ``--section``), refusing every "--" value would make such text
      impossible, so only a value exactly equal to a seeds flag name -- any
      command's, see :func:`_seeds_flag_names` -- is refused. Other text
      starting with "--" is taken as written.

    Runs before anything is read from a file or stdin, or written anywhere.
    """
    if value is None or not value.startswith("--"):
        return
    if copy.stdin_purpose is None and value not in _seeds_flag_names():
        return

    quoted = shlex.quote(value)
    click.echo(
        f"Error: {copy.option} took {quoted} as {copy.takes}. That looks like "
        f"the next flag, swallowed because {copy.option} takes a value. "
        f"{copy.outcome}",
        err=True,
    )
    click.echo(
        f"  If it is a flag, give {copy.option} its text first:  {copy.command} "
        f"{copy.option} {copy.placeholder} {quoted}",
        err=True,
    )
    if copy.stdin_purpose is None:
        click.echo(
            '  Other text starting with "--" is taken as written. Only a value '
            f"that is exactly a seeds flag name is refused, and there is no way "
            f"to pass one as {copy.takes}.",
            err=True,
        )
    else:
        click.echo(
            f'  To {copy.stdin_purpose} that really starts with "--", pipe it '
            f"in:  printf '%s\\n' {quoted} | {copy.command} {copy.option} -",
            err=True,
        )
    if copy.file_route is not None:
        click.echo(f"  Or read it from a file:  {copy.file_route}", err=True)
    sys.exit(1)


def _reject_swallowed_content(
    content: str | None, command: str, outcome: str = "Nothing was changed."
) -> None:
    """``-c/--content`` on ``create`` and ``update``: the stdin-route rule."""
    _reject_swallowed_flag(
        content,
        SwallowCopy(
            option="--content",
            takes="the body",
            command=command,
            outcome=outcome,
            stdin_purpose="write a body",
            file_route=f"{command} --content-file PATH",
        ),
    )


def _apply_tag_edits(
    record: SeedRecord, add: Sequence[str], remove: Sequence[str]
) -> str:
    """Add/remove individual tags in place; return a report of what happened.

    Removals run first and additions append to the tail, so tags the command
    did not name keep their authored positions -- re-sorting would churn the
    diff of every touched seed file for no reason.

    Naming a tag the seed does not carry (or one it already has) is a silent
    no-op, per the locked decision on this command: with an agent driving a
    batch, erroring mid-loop is worse than finishing. The counts are what
    actually happened, so a typo lands as "0 removed" rather than vanishing.
    """
    to_add = _clean_tags(add)
    to_remove = _clean_tags(remove)

    removed = sum(1 for t in to_remove if t in record.tags)
    if to_remove:
        drop = set(to_remove)
        record.tags = [t for t in record.tags if t not in drop]

    added = 0
    for tag in to_add:
        if tag not in record.tags:
            record.tags.append(tag)
            added += 1

    return f"Tags: {added} added, {removed} removed"


def require_init(f: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator to require seeds to be initialized."""

    @functools.wraps(f)
    @click.pass_context
    def wrapper(click_ctx: click.Context, *args: Any, **kwargs: Any) -> Any:
        ctx = click_ctx.ensure_object(Context)
        ctx.ensure_init()
        return click_ctx.invoke(f, *args, **kwargs)

    return wrapper


class _SeedsGroup(click.Group):
    """The command group, with one place that turns a bad file into a message.

    Reads are strict (§7): a file this module cannot fully understand fails
    loudly and names the file, rather than skipping a field or returning a
    partial seed. Loudly meant a Python traceback, which names the file and
    nothing else useful -- `seeds list`, `ready`, `show`, `tree` and `winnow`
    all died that way on a single malformed seed, with no hint that `seeds
    check` would name every bad file in one pass and tell the operator what to
    do about each. Found by home-manager-main, 2026-09-11, on a store where an
    edit had left `relationships: []` behind.

    The strictness is not what changes here. Only the presentation.
    """

    def invoke(self, ctx: click.Context) -> object:
        try:
            return super().invoke(ctx)
        except SeedFileError as exc:
            raise click.ClickException(
                f"{exc}\n\nRun `seeds check` to see every file with this "
                f"problem and what to do about each; this command stops at the "
                f"first one it cannot read."
            ) from exc


@click.group(cls=_SeedsGroup)
@click.version_option(version=__version__, prog_name="seeds")
@click.pass_context
def main(ctx: click.Context) -> None:
    """seeds: Git-backed deliberation capture for ideas that need time to grow."""
    ctx.ensure_object(Context)
    _warn_on_legacy_jsonl()


def _warn_on_legacy_jsonl() -> None:
    """One stderr line, on every command, when seeds.jsonl sits beside the tree.

    A warning and never a refusal: reading commands must keep working, and
    the exit code is not this check's to change. ``seeds doctor`` and ``seeds
    check`` read the legacy store and say what it holds (seeds-mlc7).
    """
    seeds_dir = find_seeds_dir()
    if seeds_dir is None or not legacy_jsonl_beside_tree(seeds_dir):
        return
    click.echo(
        f"Warning: {_display_path(seeds_dir / JSONL_FILE)} is the retired "
        f"pre-0.7 store, beside the converted tree; a pre-0.7 seeds client "
        f"writing to it splits the store. Run 'seeds doctor' to see what it "
        f"holds; 'seeds convert' recovers seeds the tree lacks, then git rm "
        f"the file and upgrade that client.",
        err=True,
    )


@main.command()
@click.option(
    "--prefix",
    "prefix",
    default=None,
    help=(
        "Project prefix for seed IDs (e.g., 'myproj' → myproj-1). "
        "Defaults to the current directory name, lowercased and hyphenated."
    ),
)
def init(prefix: str | None) -> None:
    """Initialize seeds in the current directory."""
    seeds_dir = Path.cwd() / SEEDS_DIR
    store = Store(seeds_dir)
    if seeds_dir.exists():
        # The directory existing is not the same as the project being usable.
        # The seed-file store settles that.
        if store.is_initialized():
            click.echo(f"seeds already initialized in {seeds_dir}")
            return
        jsonl_path = seeds_dir / JSONL_FILE
        if jsonl_path.exists():
            click.echo(
                f"{seeds_dir} exists but holds no seed files, and "
                f"{jsonl_path.name} is present."
            )
            click.echo(
                "This project has not been converted to the seed-file store "
                "yet. Run 'seeds convert'."
            )
            return
        # An empty .seeds/ with nothing to convert: carry on and initialize,
        # rather than refusing over a bare directory.

    if prefix is None:
        derived = sanitize_prefix(Path.cwd().name)
        if not derived:
            click.echo(
                f"Warning: could not derive a valid prefix from "
                f"directory name {Path.cwd().name!r}; using {DEFAULT_PREFIX!r}. "
                f"Use --prefix to set explicitly.",
                err=True,
            )
            derived = DEFAULT_PREFIX
        prefix = derived
    else:
        sanitized = sanitize_prefix(prefix)
        if not sanitized:
            click.echo(
                f"Error: invalid prefix {prefix!r}. Must start with a "
                "lowercase letter and contain only lowercase letters, digits, "
                "and hyphens.",
                err=True,
            )
            sys.exit(1)
        prefix = sanitized

    store.files_dir.mkdir(parents=True, exist_ok=True)
    store.set_prefix(prefix)
    write_mdformat_config(seeds_dir)
    click.echo(f"Initialized seeds in {seeds_dir}")
    click.echo(f"  Project prefix: {prefix}")
    click.echo(f"  Seed files live in {store.files_dir}/ and are tracked by git")
    click.echo("Run 'seeds jot \"Your first idea\"' to capture a thought.")


# Valid seed types for CLI
SEED_TYPES = [t.value for t in SeedType]


@main.command()
@click.option("--title", "-t", required=True, help="Title of the seed")
@click.option(
    "--content",
    "-c",
    metavar="TEXT",
    help="Full content/description, single line only. Pass - to read the body "
    "from stdin; a body that spans lines must use --content-file or --content -, "
    "because a shell substitutes `backticks` in argv before seeds sees them. "
    'Text starting with "--" is refused on argv as a swallowed flag; pipe it in '
    "with --content - or use --content-file.",
)
@click.option(
    "--content-file",
    metavar="PATH",
    help=(
        "Read the content from a file instead of argv (same body as "
        "--content; cannot be combined with it)"
    ),
)
@click.option(
    "--type",
    "seed_type",
    default="idea",
    help=f"Type of seed (any value; standard: {', '.join(SEED_TYPES)})",
)
@click.option("--tags", help="Comma-separated tags")
@click.option("--parent", "parent_id", help="Parent seed ID for hierarchical grouping")
@click.option(
    "--allow-unknown-refs",
    is_flag=True,
    help="Skip validation of seed-ID cross-references in title/content",
)
@pass_context
def create(
    ctx: Context,
    title: str,
    content: str | None,
    content_file: str | None,
    seed_type: str,
    tags: str | None,
    parent_id: str | None,
    allow_unknown_refs: bool,
) -> None:
    """Create a new seed.

    The body does not have to travel through argv: --content-file PATH reads it
    from a file and --content - reads it from stdin, exactly as on `seeds
    update`. Passing both is refused rather than ranked. A seed worth a
    multi-paragraph body -- a cutting, say -- is precisely the one that should
    not be pushed through a shell word, and before this existed the only route
    was `create` followed by `update --content-file`.
    """
    store = ctx.get_store()

    created = "Nothing was created."
    _reject_swallowed_flag(
        title,
        SwallowCopy(
            option="--title", takes="the title", command="seeds create", outcome=created
        ),
    )
    _reject_swallowed_content(
        content, f"seeds create --title {shlex.quote(title)}", created
    )

    body = _resolve_content(content, content_file)
    if body is None:
        body = ""

    # Generate ID (child ID if parent specified)
    if parent_id:
        # Verify parent exists
        if not store.exists(parent_id):
            exit_seed_not_found(store, parent_id, noun="Parent seed")
        seed_id = store.next_child_id(parent_id)
    else:
        seed_id = store.next_id(seed_text=title)

    _validate_id_refs(store, [title, body], allow_unknown_refs)

    # Parse tags
    tag_list = [t.strip() for t in tags.split(",")] if tags else []

    store.create(
        new_record(
            seed_id,
            title,
            body=body,
            seed_type=seed_type,
            tags=tag_list,
        )
    )
    click.echo(f"Created seed: {seed_id}")
    click.echo(f"  Title: {title}")
    if parent_id:
        click.echo(f"  Parent: {parent_id}")


@main.command()
@click.argument("thought")
@pass_context
def jot(ctx: Context, thought: str) -> None:
    """Quickly capture a thought with minimal friction.

    THOUGHT is the idea to capture (becomes the title).

    Refusing on an unconverted store is right; losing the thought with it is
    not. jot is the minimum-friction verb whose whole job is catching an idea
    before it escapes, and first contact with an unconverted repo happens
    mid-thought, so the refusal prints the text back and the exact command to
    re-run (seeds-4co.18).
    """
    seeds_dir = _resolve_seeds_dir()
    if not Store(seeds_dir).is_initialized():
        click.echo(_uninitialized_error(seeds_dir), err=True)
        click.echo("", err=True)
        click.echo("Nothing was written. Your thought, so it survives:", err=True)
        click.echo("", err=True)
        click.echo(f"  {thought}", err=True)
        click.echo("", err=True)
        click.echo("Re-run it once the store is usable:", err=True)
        click.echo(f"  seeds jot {shlex.quote(thought)}", err=True)
        sys.exit(1)

    store = ctx.get_store()

    seed_id = store.next_id(seed_text=thought)
    store.create(new_record(seed_id, thought))
    click.echo(f"{seed_id}: {thought}")


# Valid statuses for CLI
SEED_STATUSES = [s.value for s in SeedStatus]


STATUS_ICONS = {
    SeedStatus.CAPTURED: "○",
    SeedStatus.EXPLORING: "◐",
    SeedStatus.DEFERRED: "◌",
    SeedStatus.RESOLVED: "●",
    SeedStatus.ABANDONED: "✗",
}


def format_seed_line(record: SeedRecord, store: Store) -> str:
    """Format a seed for list output."""
    status_icon = STATUS_ICONS.get(record.status, "?")
    blocked = " [BLOCKED]" if store.is_blocked(record.id) else ""
    # Marks print like tags but in their own bracket, before the tags
    # (seeds-txeg): set once by a command, never edited.
    marks = f" [{', '.join(record.marks)}]" if record.marks else ""
    tags = f" [{', '.join(record.tags)}]" if record.tags else ""

    return f"{status_icon} {record.id}: {record.title}{blocked}{marks}{tags}"


@main.command("list")
@click.option(
    "--status",
    type=click.Choice(SEED_STATUSES),
    help="Filter by status",
)
@click.option(
    "--type",
    "seed_type",
    help=f"Filter by type (any value; standard: {', '.join(SEED_TYPES)})",
)
@click.option("--tag", help="Filter by tag")
@click.option(
    "--mark",
    type=click.Choice([m.value for m in SeedMark]),
    help=(
        "Filter by marker. Markers are set at resolution, so this includes "
        "resolved and abandoned seeds without --all; --status still narrows it."
    ),
)
@click.option("--all", "include_all", is_flag=True, help="Include resolved/abandoned")
@click.option(
    "--since",
    "since_value",
    help=(
        "Only show seeds updated on or after this point. Accepts ISO date "
        "(2026-05-08), relative (7d, 2w, 3m, 1y), or 'today'/'yesterday'."
    ),
)
@click.option(
    "--sort",
    "sort_by",
    type=click.Choice(["created", "updated"]),
    default="created",
    help="Sort order (descending). Defaults to 'created'.",
)
@pass_context
def list_seeds(
    ctx: Context,
    status: str | None,
    seed_type: str | None,
    tag: str | None,
    mark: str | None,
    include_all: bool,
    since_value: str | None,
    sort_by: str,
) -> None:
    """List seeds with optional filters."""
    store = ctx.get_store()

    status_enum = SeedStatus(status) if status else None

    since_dt = None
    if since_value:
        try:
            since_dt = parse_since(since_value)
        except ValueError as exc:
            click.echo(f"Error: {exc}", err=True)
            sys.exit(1)

    records = store.list_seeds(
        status=status_enum,
        seed_type=seed_type,
        tag=tag,
        mark=SeedMark(mark) if mark else None,
        include_terminal=include_all or mark is not None,
        since=since_dt,
        sort_by=sort_by,
    )

    if not records:
        click.echo("No seeds found.")
        return

    for record in records:
        click.echo(format_seed_line(record, store))


@main.command()
@click.option(
    "--since",
    "since_value",
    default="7d",
    show_default=True,
    help=(
        "Recency window. Accepts ISO date (2026-05-08), relative "
        "(7d, 2w, 3m, 1y), or 'today'/'yesterday'."
    ),
)
@click.option("--all", "include_all", is_flag=True, help="Include resolved/abandoned")
@pass_context
def recent(ctx: Context, since_value: str, include_all: bool) -> None:
    """Show seeds updated recently, sorted by updated_at descending.

    Thin alias for ``seeds list --since=<value> --sort=updated`` with a
    default window of 7 days.
    """
    store = ctx.get_store()

    try:
        since_dt = parse_since(since_value)
    except ValueError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    records = store.list_seeds(
        since=since_dt,
        sort_by="updated",
        include_terminal=include_all,
    )

    if not records:
        click.echo(f"No seeds updated since {since_value}.")
        return

    for record in records:
        click.echo(format_seed_line(record, store))


def format_seed_detail(
    record: SeedRecord,
    store: Store,
    include_questions: bool = False,
    full: bool = False,
) -> str:
    """Format seed details as a string.

    The body is rendered *selectively* by default: text inside a superseded
    scope is dropped, while the retired heading and its marker line stay, so a
    reader sees that something was retired and why. ``full=True`` prints
    everything. Nothing is ever removed from the file to achieve this — the
    render is what is selective (docs/storage-format.md §7).
    """
    lines = []

    # Header
    lines.append(f"{record.id}: {record.title}")
    lines.append(f"  Status: {record.status.value}")
    lines.append(f"  Type: {record.seed_type}")

    if record.resolution:
        lines.append(f"  Resolution: {record.resolution}")

    if record.tags:
        lines.append(f"  Tags: {', '.join(record.tags)}")

    if record.marks:
        lines.append(f"  Marks: {', '.join(str(mark) for mark in record.marks)}")

    if record.parent:
        lines.append(f"  Parent: {record.parent}")

    # Check if blocked
    if store.is_blocked(record.id):
        lines.append("  [BLOCKED by open items: see `seeds blocked`]")

    # Show children
    children = store.get_children(record.id)
    if children:
        lines.append(f"  Children: {len(children)}")
        for child in children:
            status_mark = "●" if is_terminal(child) else "○"
            lines.append(f"    {status_mark} {child.id}: {child.title}")

    # Show related (both ends of every relates-to edge are in this file)
    related_ids = relates_to(record)
    if related_ids:
        lines.append(f"  Related to: {', '.join(related_ids)}")

    # A replacement link: the newer seed holds supersedes, the older one
    # holds superseded-by (docs/storage-format.md §5.2).
    for rel_type, label in (
        (RelationType.SUPERSEDES, "Supersedes"),
        (RelationType.SUPERSEDED_BY, "Superseded by"),
    ):
        ids = [e.target_id for e in record.relationships if e.rel_type is rel_type]
        if ids:
            lines.append(f"  {label}: {', '.join(ids)}")

    # Content
    body = render_body(record.body, full=full).rstrip("\n")
    if body:
        lines.append("")
        lines.append("Content:")
        lines.append(body)

    # Questions (question-seeds linked via 'questions' relationship)
    if include_questions:
        question_seeds = store.questions_for(record.id)
        if question_seeds:
            lines.append("")
            lines.append("Questions:")
            for qs in question_seeds:
                status_mark = "●" if is_terminal(qs) else "○"
                lines.append(f"  {status_mark} {qs.id}: {qs.title}")
                if qs.body.strip():
                    body = render_body(qs.body, full=full).rstrip("\n")
                    lines.append(f"    → {body}")

    return "\n".join(lines)


@main.command()
@click.argument("query")
@click.option("--all", "include_all", is_flag=True, help="Include resolved/abandoned")
@click.option(
    "--literal",
    "-F",
    is_flag=True,
    help="Match QUERY as literal text, not a regex. Use it to paste a "
    "reference exactly as it appears in a file.",
)
@click.option(
    "--ignore-case",
    "-i",
    is_flag=True,
    help="Accepted and ignored: search is always case-insensitive. Agents "
    "type -i from grep habit, and 68 such calls once failed on it.",
)
@pass_context
def search(
    ctx: Context, query: str, include_all: bool, literal: bool, ignore_case: bool
) -> None:
    """Search seed files with ripgrep, or with Python when rg is not on PATH.

    QUERY is a regular expression, matched case-insensitively over the whole
    seed file -- body, title and the rest of the frontmatter. Resolved and
    abandoned seeds are excluded unless --all is passed. Both engines return
    the same seeds, so rg is optional.

      - Simple words:  seeds search deliberation
      - Phrases:       seeds search 'agent reasoning'
      - Alternation:   seeds search 'agent|sweep'
      - Anchors, classes, and the rest of the regex vocabulary all work.
      - Literal text:  seeds search -F '\\[[clc-97e]\\]'

    **Use `-F` for anything pasted out of a seed file.** The formatter escapes
    brackets, so a reference is STORED as `\\[[clc-97e]\\]` -- and pasting
    that as a regex reads `[clc-97e]` as a character class, which matches any
    file containing a `[9]` and returns a small, plausible, entirely wrong
    result set. Measured on a real store: two confident hits, neither of which
    mentioned the reference at all. `-F` matches the text, and still finds it
    whichever way the formatter spelled it.

    This replaced an FTS5 index, and the difference worth knowing is that there
    is no stemmer: 'merging' no longer finds 'merge'. What FTS uniquely
    provided was ranking, not recall -- measured on a real query, grep returned
    72 hits to FTS's 77 and found one FTS missed.
    """
    store = ctx.get_store()

    try:
        results = store.search(query, include_terminal=include_all, literal=literal)
    except StoreError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    if not results:
        click.echo(f"No seeds matching '{query}'.")
        return

    click.echo(f"Found {len(results)} seed(s):")
    for record in results:
        click.echo(format_seed_line(record, store))


@main.command()
@click.argument("seed_id")
@click.option("--questions", "-q", is_flag=True, help="Include attached questions")
@click.option(
    "--full",
    is_flag=True,
    help=(
        "Print superseded text too. By default a superseded scope's text is "
        "dropped and only its heading and marker line are shown."
    ),
)
@click.option(
    "--output-file",
    "-o",
    is_flag=True,
    help="Write to temp file, print path (for Claude Code)",
)
@pass_context
def show(
    ctx: Context, seed_id: str, questions: bool, full: bool, output_file: bool
) -> None:
    """Show detailed information about a seed.

    The body renders LIVE content: text inside a superseded scope is dropped,
    while the retired heading and its marker line stay, so the reader can see
    that a position was moved past and why. --full prints everything. Nothing
    is removed from the file either way (docs/storage-format.md §7).

    Use --output-file to write output to a temp file and print the path.
    This works around Claude Code CLI terminal truncation issues.
    """
    store = ctx.get_store()

    record = store.get(seed_id)
    if record is None:
        exit_seed_not_found(store, seed_id)

    output = format_seed_detail(record, store, include_questions=questions, full=full)

    if output_file:
        import tempfile

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False, prefix=f"seeds-{seed_id}-"
        ) as f:
            f.write(output)
            click.echo(f.name)
    else:
        click.echo(output)


@main.command("history")
@click.argument("seed_id")
@pass_context
def history_cmd(ctx: Context, seed_id: str) -> None:
    """Show how a seed changed, commit by commit, across the conversion.

    Each line is one commit in which this seed actually changed: the date, the
    author, the fields that differ from the previous revision, and the commit
    subject. Commits that touched the store without touching this seed are not
    listed.

    It structures and labels; it NEVER summarises. Naming which fields changed
    is deterministic and every line is checkable against `git show`. Saying what
    a change *meant* is judgment, and a rolling summary of a deliberation is the
    decision log seeds exists not to be -- so that reading is yours to make.

    A seed that predates conversion has its history in two places, and both are
    walked as one chain: its own .seeds/seeds/<id>.md back to the conversion
    commit, and .seeds/seeds.jsonl before it. That file stops being written on
    conversion day, but its git history stays load-bearing forever -- never
    filter it out of the repository as cleanup.
    """
    store = ctx.get_store()

    record = store.get(seed_id)
    if record is None:
        exit_seed_not_found(store, seed_id)

    try:
        history = seed_history(store.seeds_dir, record)
    except (GitUnavailable, ValueError) as exc:
        click.echo(
            f"Error: cannot read history -- {exc}\n"
            "A seed's evolution lives in git and nowhere else, so there is "
            "nothing to fall back to.",
            err=True,
        )
        sys.exit(1)

    click.echo(format_history(history))


@main.command()
@pass_context
def ready(ctx: Context) -> None:
    """Show captured seeds: the discussions that are still open."""
    store = ctx.get_store()

    records = store.list_seeds(status=SeedStatus.CAPTURED)

    if not records:
        click.echo("No captured seeds: no discussion is open.")
        return

    click.echo("Open discussions (captured):")
    for record in records:
        click.echo(format_seed_line(record, store))


@main.command()
@pass_context
def deferred(ctx: Context) -> None:
    """Show deferred seeds (backlog)."""
    store = ctx.get_store()

    records = store.list_seeds(status=SeedStatus.DEFERRED)

    if not records:
        click.echo("No deferred seeds.")
        return

    click.echo("Deferred (backlog):")
    for record in records:
        click.echo(format_seed_line(record, store))


@main.command()
@pass_context
def blocked(ctx: Context) -> None:
    """Show seeds held open by open children, questions or body question lists.

    A child or question seed that is captured or exploring blocks. A deferred
    one does not. An open-questions list in the body blocks until a dated
    RULED line follows it. These are the rules the resolve gate applies.
    """
    store = ctx.get_store()

    records = store.blocked()

    if not records:
        click.echo("No blocked seeds.")
        return

    click.echo("Blocked seeds:")
    for record in records:
        click.echo(f"  {record.id}: {record.title}")
        for blocker in resolution_blockers(store, record):
            click.echo(f"    {blocker.describe()}")


# --- Status change commands ---


_BARE_NUMBER_RE = re.compile(r"^[0-9]+(\.[0-9]+)*$")


def _drop_leading_zeros(seed_id: str) -> str:
    """``seeds-060.01`` -> ``seeds-60.1``: each all-digit segment as a plain int."""
    parts = re.split(r"([-.])", seed_id)
    return "".join(str(int(p)) if p.isascii() and p.isdigit() else p for p in parts)


def _corrected_forms(seed_id: str, prefix: str) -> list[str]:
    """The fixed corrections of a wrong-form ID (bead seeds-ptxi).

    No edit distance and no fuzzy match: a wrong suggestion sends an agent to
    write to the wrong seed, and 18 of 24 edit-distance suggestions measured
    in seeds-wmge named an unrelated seed. Each correction is applied on top
    of the earlier ones, so ``060`` becomes ``<prefix>-060`` and then
    ``<prefix>-60``.
    """
    forms = {seed_id}
    forms |= {f.replace("~", "-") for f in forms}
    forms |= {f"{prefix}-{f}" for f in forms if _BARE_NUMBER_RE.match(f)}
    forms |= {_drop_leading_zeros(f) for f in forms}
    forms.discard(seed_id)
    return sorted(forms)


def _id_prefix(seed_id: str) -> str | None:
    """The prefix part of ``seed_id`` (``q`` in ``q-abc.1``), or None if it has none."""
    head = re.sub(r"(\.[0-9]+)+$", "", seed_id)
    prefix, sep, suffix = head.rpartition("-")
    if not sep or not prefix or not suffix:
        return None
    return prefix


def not_found_hint(store: Store, seed_id: str) -> list[str]:
    """Hint lines for an unknown seed ID: the first of three checks that finds one.

    1. The ID is a bead in this repo -> name ``bd show``.
    2. A fixed correction of the ID names a seed that exists -> suggest it.
    3. The ID's prefix is not this store's -> name this store's prefix.

    Beads that cannot be consulted (no workspace, no ``bd``, a timeout) skip
    the first check silently.
    """
    # An ID that starts with "-" would reach bd as an option, not an ID.
    beads = (
        None if seed_id.startswith("-") else query_bead_ids(store.seeds_dir, [seed_id])
    )
    if beads and seed_id in beads:
        return [
            f"Hint: '{seed_id}' is a bead, not a seed. Run: bd show {seed_id}",
        ]

    prefix = store.get_prefix()
    matches = [f for f in _corrected_forms(seed_id, prefix) if store.exists(f)]
    if matches:
        return [f"Hint: did you mean '{m}'? That seed exists." for m in matches]

    id_prefix = _id_prefix(seed_id)
    if id_prefix is not None and id_prefix != prefix:
        return [
            f"Hint: this store's seed IDs use the prefix '{prefix}', "
            f"not '{id_prefix}' (e.g. {prefix}-...)."
        ]
    return []


def exit_seed_not_found(store: Store, seed_id: str, noun: str = "Seed") -> NoReturn:
    """Refuse an unknown seed ID: the error line, then any hint, then exit 1.

    The first line stays exactly ``Error: <noun> '<id>' not found.`` so that
    scripts matching it keep working; hint lines follow it on stderr.
    """
    click.echo(f"Error: {noun} '{seed_id}' not found.", err=True)
    for line in not_found_hint(store, seed_id):
        click.echo(line, err=True)
    sys.exit(1)


def get_seed_or_exit(store: Store, seed_id: str) -> SeedRecord:
    """Get a seed by ID or exit with error."""
    record = store.get(seed_id)
    if record is None:
        exit_seed_not_found(store, seed_id)
    return record


_ALLOW_OPEN_HELP = (
    "Make the seed terminal even though open children, question seeds or "
    "body question lists remain."
)


def gate_or_exit(store: Store, record: SeedRecord, action: str) -> None:
    """Refuse, before any write, to end a seed that open items still hold.

    The resolve gate (bead seeds-29ml, :mod:`seeds.gate`). Exits 1 with each
    blocker, the override flag and the alternatives. ``action`` completes
    "cannot be ...".
    """
    blockers = resolution_blockers(store, record)
    if not blockers:
        return
    for line in refusal_lines(record, blockers, action):
        click.echo(line, err=True)
    sys.exit(1)


EXPLORE_RETIRED = (
    "seeds explore is retired in 0.8.0. The `exploring` status is gone. To "
    "return a deferred, resolved or abandoned seed to captured, run: "
    "seeds reopen {seed_id}"
)


@main.command(hidden=True)
@click.argument("seed_id")
def explore(seed_id: str) -> None:
    """Retired in 0.8.0: exits 1 and names ``seeds reopen``.

    The ``exploring`` status is gone (seeds-txeg). Agents still type this verb,
    so it stays as a refusal that changes nothing, rather than vanishing into
    Click's "No such command".
    """
    click.echo(EXPLORE_RETIRED.format(seed_id=seed_id), err=True)
    sys.exit(1)


REOPENABLE = (SeedStatus.DEFERRED, SeedStatus.RESOLVED, SeedStatus.ABANDONED)


def _add_mark(record: SeedRecord, mark: SeedMark) -> None:
    """Add MARK to the seed's markers once. Nothing ever removes a marker."""
    if mark not in record.marks:
        record.marks.append(mark)


def _append_to_body(record: SeedRecord, text: str) -> None:
    """Add ``text`` to the end of the body as its own paragraph.

    rstrip first: a body read off disk ends with the file's trailing newline,
    and concatenating onto it would separate the append with three newlines
    instead of the one blank line an append means.
    """
    record.body = f"{record.body.rstrip()}\n\n{text}".strip()


def reopen_note(record: SeedRecord, reason: str | None, date_str: str) -> str:
    """The dated note ``seeds reopen`` appends before it clears the ruling.

    The first line is ``REOPENED <date>``, with ``: <reason>`` when one was
    given. The second line names the status the seed left, and the resolution
    text when the seed had one, so the old ruling stays readable in the body.
    """
    head = f"REOPENED {date_str}: {reason}" if reason else f"REOPENED {date_str}"
    previous = f"Previous status: {record.status.value}."
    if record.resolution:
        previous += f" Previous resolution: {record.resolution}"
    return f"{head}\n{previous}"


@main.command()
@click.argument("seed_id")
@click.option("--reason", "-r", help="Why the seed is open again")
@pass_context
def reopen(ctx: Context, seed_id: str, reason: str | None) -> None:
    """Return a deferred, resolved or abandoned seed to captured.

    Use it when a new fact undoes a ruling or a deferral, for example: the
    deferral said "revisit when bd 1.2 ships", and bd 1.2 shipped. Do not use
    it to add detail to a resolved seed. Append a dated note instead, with
    seeds update <id> --append.

    Appends a dated REOPENED note to the body that records the previous status
    and resolution, then clears the resolution and its timestamp. The note and
    the status change are one write. A seed that is already open exits 1.

    A --reason value that is exactly a seeds flag name is refused as a flag
    swallowed by --reason; other text starting with "--" is recorded as written.
    """
    store = ctx.get_store()
    record = get_seed_or_exit(store, seed_id)
    _reject_swallowed_flag(
        reason,
        SwallowCopy(
            option="--reason", takes="the reason", command=f"seeds reopen {record.id}"
        ),
    )
    if record.status not in REOPENABLE:
        click.echo(
            f"Error: {record.id} is already open ({record.status.value}). "
            "Nothing was changed.",
            err=True,
        )
        sys.exit(1)

    _append_to_body(record, reopen_note(record, reason, now_utc().strftime("%Y-%m-%d")))
    record.status = SeedStatus.CAPTURED
    record.resolution = ""
    record.resolved_at = None
    store.save(record)
    click.echo(f"○ {seed_id}: Reopened (captured)")
    if reason:
        click.echo(f"  Reason: {reason}")


DEFER_NEEDS_REASON = (
    "Error: seeds defer needs -r: say when to revisit, for example: "
    'seeds defer {seed_id} -r "revisit when the upstream release ships"'
)


@main.command()
@click.argument("seed_id")
@click.option(
    "--reason",
    "-r",
    help="When to revisit the seed (required), recorded as a dated DEFERRED line",
)
@pass_context
def defer(ctx: Context, seed_id: str, reason: str | None) -> None:
    """Defer a seed to the backlog until the condition in --reason holds.

    Deferred is a decision to wait. Use it with a condition, for example:
    -r "revisit when bd 1.2 ships". Do not use it for a seed that nobody has
    looked at yet: that seed stays captured.

    --reason is required and says when to revisit. It is appended to the body
    as "DEFERRED YYYY-MM-DD: <reason>" (UTC), not written to the resolution,
    because a deferred seed is still open. Deferring a deferred seed again
    appends another dated line. Without --reason, nothing is written, exit 2.

    A --reason value that is exactly a seeds flag name is refused as a flag
    swallowed by --reason; other text starting with "--" is recorded as written.
    """
    if reason is None or not reason.strip():
        click.echo(DEFER_NEEDS_REASON.format(seed_id=seed_id), err=True)
        sys.exit(2)
    _reject_swallowed_flag(
        reason,
        SwallowCopy(
            option="--reason", takes="the reason", command=f"seeds defer {seed_id}"
        ),
    )
    store = ctx.get_store()
    record = get_seed_or_exit(store, seed_id)

    date_str = now_utc().strftime("%Y-%m-%d")
    _append_to_body(record, f"DEFERRED {date_str}: {reason}")
    record.status = SeedStatus.DEFERRED
    record.resolved_at = None
    store.save(record)
    click.echo(f"◌ {seed_id}: Deferred to backlog")
    click.echo(f"  Revisit: {reason}")


@main.command()
@click.argument("seed_id")
@click.option("--resolution", "-r", help="What was decided or what happened")
@click.option(
    "--asks-for-work",
    "asks_for_work",
    is_flag=True,
    help="Record that the decision asks for work (sets the asks-for-work marker).",
)
@click.option(ALLOW_OPEN_FLAG, "allow_open", is_flag=True, help=_ALLOW_OPEN_HELP)
@pass_context
def resolve(
    ctx: Context,
    seed_id: str,
    resolution: str | None,
    asks_for_work: bool,
    allow_open: bool,
) -> None:
    """Mark a seed as resolved: the discussion is over, and a ruling exists.

    Resolve in the same turn the ruling arrives, with -r stating the ruling,
    even if nothing is built yet. For example:
    seeds resolve <id> -r "Use option B (user, 2026-12-02)". Do not use
    resolved to mean "shipped": record shipping later as an appended SHIPPED
    note.

    A seed with an open child, an open
    question seed, or an open-questions list in its body that no dated RULED
    line follows is refused, and nothing is written. Defer or abandon the
    child, answer the question, or pass --allow-open. A deferred child does
    not block.

    A --resolution value that is exactly a seeds flag name (--force, say) is
    refused as a flag swallowed by --resolution; other text starting with "--"
    is recorded as written.

    --asks-for-work adds the asks-for-work marker: this decision asks for
    work, and beads will follow. Do not pass it for a ruling that only records
    a position or a principle. A marker is never removed afterwards, not even
    by seeds reopen.
    """
    store = ctx.get_store()
    record = get_seed_or_exit(store, seed_id)
    _reject_swallowed_flag(
        resolution,
        SwallowCopy(
            option="--resolution",
            takes="the resolution",
            command=f"seeds resolve {record.id}",
        ),
    )
    if not allow_open:
        gate_or_exit(store, record, "resolved")

    record.status = SeedStatus.RESOLVED
    record.resolved_at = now_utc()
    if resolution:
        record.resolution = resolution
    if asks_for_work:
        _add_mark(record, SeedMark.ASKS_FOR_WORK)
    store.save(record)
    click.echo(f"● {seed_id}: Resolved")
    if resolution:
        click.echo(f"  Resolution: {resolution}")
    if asks_for_work:
        click.echo(f"  Marks: {', '.join(record.marks)}")


@main.command()
@click.argument("seed_id")
@click.option("--reason", "-r", help="Reason for abandoning")
@pass_context
def abandon(ctx: Context, seed_id: str, reason: str | None) -> None:
    """Abandon a seed: dropped without a ruling, or no longer wanted.

    Give -r with the reason, for example: -r "the vendor dropped the API". Do
    not abandon a seed that a newer seed replaces: run
    seeds supersede <old> --by <new>, which links both seeds.

    A --reason value that is exactly a seeds flag name is refused as a flag
    swallowed by --reason; other text starting with "--" is recorded as written.
    """
    store = ctx.get_store()
    record = get_seed_or_exit(store, seed_id)
    _reject_swallowed_flag(
        reason,
        SwallowCopy(
            option="--reason", takes="the reason", command=f"seeds abandon {record.id}"
        ),
    )

    record.status = SeedStatus.ABANDONED
    record.resolved_at = now_utc()
    if reason:
        record.resolution = reason
    store.save(record)
    click.echo(f"✗ {seed_id}: Abandoned")
    if reason:
        click.echo(f"  Reason: {reason}")


@main.command()
@click.argument("seed_id")
@click.option(
    "--to",
    "target_file",
    required=True,
    help="Durable context file to write the trellis into (e.g. CLAUDE.md).",
)
@click.option(
    "--as",
    "principle",
    required=True,
    help="The one-line principle to record as a trellis.",
)
@click.option(
    "--no-resolve",
    is_flag=True,
    help="Record the trellis without resolving the seed (resolves by default).",
)
@click.option(
    "--section",
    default="## Principles",
    show_default=True,
    help="Managed section heading to find-or-create in the target file.",
)
@click.option(ALLOW_OPEN_FLAG, "allow_open", is_flag=True, help=_ALLOW_OPEN_HELP)
@pass_context
def trellis(
    ctx: Context,
    seed_id: str,
    target_file: str,
    principle: str,
    no_resolve: bool,
    section: str,
    allow_open: bool,
) -> None:
    """Record a matured seed as a trellis in durable context.

    Use it when a resolved ruling has become a standing principle that future
    work must follow. This command is the only way to set the trellis marker.

    Writes the one-line PRINCIPLE (given with --as) into a managed section of
    the file named by --to, records two-way provenance (a bullet citing the
    seed in the file; a resolution naming the file on the seed), sets the
    'trellis' marker, and resolves it (unless --no-resolve is passed). The
    marker is set with --no-resolve too, and is never removed afterwards.

    An --as or --section value that is exactly a seeds flag name is refused as
    a swallowed flag, before the file or the seed is touched; other text
    starting with "--" is taken as written.

    Resolving is gated like `seeds resolve`: open items refuse it before the
    file or the seed is touched, unless --allow-open is passed. --no-resolve
    skips the gate, because the seed stays open.
    """
    from seeds.trellis import append_to_managed_section

    store = ctx.get_store()
    record = get_seed_or_exit(store, seed_id)
    command = f"seeds trellis {record.id} --to {shlex.quote(target_file)}"
    _reject_swallowed_flag(
        principle, SwallowCopy(option="--as", takes="the principle", command=command)
    )
    _reject_swallowed_flag(
        section,
        SwallowCopy(option="--section", takes="the section heading", command=command),
    )
    if not no_resolve and not allow_open:
        gate_or_exit(store, record, "resolved")

    date_str = now_utc().strftime("%Y-%m-%d")
    bullet = f"- {principle} — {record.id}, {date_str}"

    # Forward-provenance: file -> seed (the bullet cites the seed id).
    path = Path(target_file)
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        append_to_managed_section(existing, section, bullet), encoding="utf-8"
    )

    # Back-provenance: seed -> file (the resolution names the file + date).
    record.resolution = (
        f"{TRELLIS_RESOLUTION_PREFIX} `{target_file}` on {date_str}: {principle}"
    )
    # The marker, not a tag (seeds-txeg). An existing trellis tag stays put,
    # because the migration moves those. --no-resolve still sets the marker:
    # the principle is written into the file either way.
    _add_mark(record, SeedMark.TRELLIS)

    if not no_resolve:
        record.status = SeedStatus.RESOLVED
        record.resolved_at = now_utc()

    store.save(record)

    # Echo both ends of the link: the appended bullet and the new resolution.
    click.echo(f"● {record.id}: trellis → {target_file}")
    click.echo(f"  {bullet}")
    click.echo(f"  Resolution: {record.resolution}")
    click.echo(f"  Status: {record.status.value}")


@main.command()
@click.argument("seed_id")
@click.option("--title", "-t", help="New title")
@click.option(
    "--content",
    "-c",
    metavar="TEXT",
    help=(
        "New content, single line only (replaces existing; refused once a seed "
        "has been edited). Pass - to read the body from stdin; a body that "
        "spans lines must use --content-file or --content -, because a shell "
        "substitutes `backticks` in argv before seeds sees them. Text starting "
        'with "--" is refused on argv as a swallowed flag; pipe it in with '
        "--content - or use --content-file."
    ),
)
@click.option(
    "--content-file",
    metavar="PATH",
    help=(
        "Read the new content from a file instead of argv (same replacement "
        "and same guard as --content; cannot be combined with it)"
    ),
)
@click.option("--tags", help="New tags (comma-separated, replaces existing)")
@click.option(
    "--type",
    "seed_type",
    help=f"New type (any value; standard: {', '.join(SEED_TYPES)})",
)
@click.option(
    "--add-tag",
    "add_tags",
    multiple=True,
    help=(
        "Add one tag, keeping the rest (repeatable; no-op if already present; "
        "cannot be combined with --tags)"
    ),
)
@click.option(
    "--remove-tag",
    "remove_tags",
    multiple=True,
    help=(
        "Remove one tag, keeping the rest (repeatable; silent no-op if the "
        "seed does not carry it; cannot be combined with --tags)"
    ),
)
@click.option(
    "--append",
    "-a",
    "append_text",
    metavar="TEXT",
    help=(
        "Append to content. Pass - to read the appendix from stdin. Cannot be "
        "combined with -c/--content-file (append and replace contradict); text "
        'starting with "--" is refused on argv as a swallowed flag, so pipe '
        "it in with --append - instead."
    ),
)
@click.option(
    "--edit",
    nargs=2,
    metavar="OLD NEW",
    help=(
        "Replace one exact span of the body: OLD must occur exactly once, or "
        "nothing is written. Needs no --replace; cannot be combined with "
        "-c/--content-file/--append."
    ),
)
@click.option(
    "--replace",
    is_flag=True,
    help=(
        "Let a --content/--content-file replacement discard the seed's "
        "existing body. "
        "For redactions only -- and it does not finish the job: the old body "
        "stays in git history and needs separate scrubbing."
    ),
)
@click.option(
    "--allow-unknown-refs",
    is_flag=True,
    help="Skip validation of seed-ID cross-references in title/content/append",
)
@pass_context
def update(
    ctx: Context,
    seed_id: str,
    title: str | None,
    content: str | None,
    content_file: str | None,
    tags: str | None,
    seed_type: str | None,
    add_tags: tuple[str, ...],
    remove_tags: tuple[str, ...],
    append_text: str | None,
    edit: tuple[str, str] | None,
    replace: bool,
    allow_unknown_refs: bool,
) -> None:
    """Update a seed's fields.

    --content replaces the body wholesale, so it is refused on any seed that
    already has a body -- including one written at create time; use --append
    to add to the deliberation, or --replace to discard it deliberately.
    --title and --tags carry no such guard: tags are working state whose
    normal verb is replacement.

    The replacement body does not have to travel through argv: --content-file
    PATH reads it from a file and --content - reads it from stdin. Both are the
    same replacement as -c TEXT and clear the same guard the same way; passing
    more than one of the three is refused rather than ranked.

    Tags can be set wholesale with --tags or edited one at a time with
    --add-tag/--remove-tag, which compose with each other and leave every other
    tag untouched and in place. The two styles cannot be mixed in one command,
    and neither can adding and removing the same tag: both are refused rather
    than resolved by a precedence rule. Removing a tag the seed does not carry
    is a silent no-op reported as "0 removed".

    --append adds to the body and -c/--content-file/--content - replace it, so
    combining --append with any of them is refused: the command cannot mean
    both. --append takes a value, so an --append value starting with "--" is
    refused too -- it is almost always the next flag, swallowed as the text.
    To append text that really starts with "--", pipe it in with --append -.
    The same holds for -c/--content (use --content - or --content-file). A
    --title that is exactly a seeds flag name is refused as swallowed too;
    other titles starting with "--" are taken as written.

    --edit OLD NEW corrects one span in place -- the route for a fact that
    turned out false. OLD is matched against the body as `seeds show` prints
    it and must occur exactly once; zero or several matches are refused and
    nothing is written. It is an edit, not a discard, so it needs no
    --replace, and it cannot be combined with -c/--content-file/--append. Both
    values come from argv; an OLD or NEW exactly equal to a seeds flag name is
    refused as swallowed.

    --type accepts any string, matching `seeds create`. Before this existed a
    seed's type was write-once and the only way to change it was hand-editing
    the store -- which is how the malformed records in seed seeds-1x6b got in.

    Correcting vs. superseding -- was the old text FALSE, or a position we
    MOVED PAST? A fact that turned out false is corrected in place with --edit
    OLD NEW, and no note; the old value lives in git. A position that was
    moved past is kept, and a labelled, dated note is appended with --append:

    \b
        UPDATE YYYY-MM-DD: <what changed, and why>

    RULED and CORRECTION are labels too. A [!SUPERSEDED] marker under the
    retired heading is still valid, but optional.
    """
    store = ctx.get_store()
    record = get_seed_or_exit(store, seed_id)

    # Every refusal runs before anything is read from a file or stdin, so a
    # refused command consumes nothing and writes nothing.
    _reject_append_with_replacement(
        record.id, append_text, content, content_file, allow_unknown_refs
    )
    _reject_edit_with_body_route(edit, append_text, content, content_file)
    command = f"seeds update {record.id}"
    _reject_swallowed_flag(
        append_text,
        SwallowCopy(
            option="--append",
            takes="the text to append",
            command=command,
            stdin_purpose="append text",
        ),
    )
    _reject_swallowed_content(content, command)
    _reject_swallowed_flag(
        title, SwallowCopy(option="--title", takes="the title", command=command)
    )
    edit_new = None
    if edit is not None:
        for value, takes in zip(
            edit, ("the text to replace", "the new text"), strict=True
        ):
            _reject_swallowed_flag(
                value,
                SwallowCopy(
                    option="--edit",
                    takes=takes,
                    command=command,
                    placeholder='"..." "..."',
                ),
            )
        edit_new = edit[1]

    content = _resolve_content(content, content_file)
    if append_text == STDIN_SENTINEL:
        # The same sentinel `--content` uses, for the same reason: an appendix
        # is a body too, and the route it arrived by is not a different kind of
        # update. Without this the only way to append a long passage is argv or
        # `cat >> .seeds/seeds/<id>.md`, and that second one bypasses the
        # writer entirely -- measured on a real store, where the only four
        # files wanting a reformat were the four written that way that day.
        append_text = sys.stdin.read().rstrip("\n")

    _validate_id_refs(
        store, [title, content, append_text, edit_new], allow_unknown_refs
    )
    _reject_ambiguous_tag_flags(tags, add_tags, remove_tags)

    if content is not None and not replace:
        _guard_content_replacement(
            record,
            GuardCopy(
                reason="already has a body",
                subject="--content",
                append_cmd=f'seeds update {record.id} --append "..."',
                replace_cmd=f'seeds update {record.id} --content "..." --replace',
            ),
        )

    changed = False

    if title:
        record.title = title
        changed = True

    if content is not None:
        record.body = content
        changed = True

    if append_text:
        _append_to_body(record, append_text)
        changed = True

    if edit is not None:
        _apply_edit(record, *edit)
        changed = True

    if tags is not None:
        record.tags = [t.strip() for t in tags.split(",")] if tags else []
        changed = True

    if seed_type:
        record.seed_type = seed_type
        changed = True

    tag_report = None
    if add_tags or remove_tags:
        before = list(record.tags)
        tag_report = _apply_tag_edits(record, add_tags, remove_tags)
        # A request that matched nothing leaves updated_at alone, so it cannot
        # arm the --content guard on a seed nobody actually edited.
        changed = changed or record.tags != before

    if not changed:
        click.echo(tag_report or "No changes specified.")
        return

    store.save(record)
    click.echo(f"Updated {seed_id}")
    if tag_report:
        click.echo(f"  {tag_report}")


# --- Question commands ---


@main.command()
@click.argument("question_text")
@click.option("--seed", "seed_id", required=True, help="Seed ID to attach question to")
@pass_context
def ask(ctx: Context, question_text: str, seed_id: str) -> None:
    """Ask a question and attach it to a seed.

    Creates a question-type seed and links it via a 'questions' relationship.
    QUESTION_TEXT is the question to ask.
    """
    store = ctx.get_store()

    # Verify seed exists
    if not store.exists(seed_id):
        exit_seed_not_found(store, seed_id)

    question_id = store.next_id(seed_text=question_text)
    store.create(
        new_record(
            question_id,
            question_text,
            seed_type=SeedType.QUESTION.value,
        )
    )
    store.link(question_id, seed_id, RelationType.QUESTIONS)
    click.echo(f"○ {question_id}: {question_text}")
    click.echo(f"  Attached to: {seed_id}")


@main.command()
@click.argument("question_id")
@click.argument("answer_text")
@click.option(
    "--append",
    "-a",
    is_flag=True,
    help=(
        "Append to the existing answer instead of replacing it -- use to "
        "record a revision or reversal without discarding the prior answer."
    ),
)
@click.option(
    "--replace",
    is_flag=True,
    help=(
        "Let a re-answer discard the previous answer wholesale. For a "
        "deliberate correction only -- the old answer stays in the seed "
        "file's git history and needs separate scrubbing."
    ),
)
@click.option(ALLOW_OPEN_FLAG, "allow_open", is_flag=True, help=_ALLOW_OPEN_HELP)
@pass_context
def answer(
    ctx: Context,
    question_id: str,
    answer_text: str,
    append: bool,
    replace: bool,
    allow_open: bool,
) -> None:
    """Answer a question-seed.

    QUESTION_ID is the ID of the question-seed to answer.
    ANSWER_TEXT is the answer (stored as seed content).

    An answer is a recorded conclusion, so re-answering an already-answered
    question is refused by default -- same guard as `update --content`, and
    for the same reason: silently destroying a prior answer is worse than
    refusing. Use --append to record a revision (e.g. a reversed decision)
    alongside the original, or --replace to discard the old answer on
    purpose. Neither flag is needed to answer an open question for the first
    time. Every successful answer -- first, appended, or replaced --
    re-stamps resolved_at to now, marking the moment of the latest
    resolution.

    Answering resolves the question seed, so it is gated like `seeds
    resolve`: an open child, an open question seed asking about it, or an
    open-questions list in the new body refuses it, and nothing is written.
    Pass --allow-open to override.
    """
    if append and replace:
        click.echo(
            "Error: --append and --replace are contradictory -- pick one.",
            err=True,
        )
        sys.exit(1)

    store = ctx.get_store()

    question_seed = store.get(question_id)
    if question_seed is None:
        exit_seed_not_found(store, question_id, noun="Question")

    if not append and not replace:
        _guard_content_replacement(
            question_seed,
            GuardCopy(
                reason="has already been answered",
                subject="answering again",
                append_cmd=f'seeds answer {question_seed.id} "..." --append',
                replace_cmd=f'seeds answer {question_seed.id} "..." --replace',
            ),
        )

    if append:
        new_body = f"{question_seed.body.rstrip()}\n\n{answer_text}".strip()
    else:
        new_body = answer_text
    if not allow_open:
        # The gate reads the body the answer will write, so an answer that
        # rules on the body's open questions is not refused for them.
        gate_or_exit(
            store, dataclasses.replace(question_seed, body=new_body), "answered"
        )
    question_seed.body = new_body
    question_seed.status = SeedStatus.RESOLVED
    question_seed.resolved_at = now_utc()
    store.save(question_seed)
    click.echo(f"● {question_id}: {question_seed.title}")
    click.echo(f"  → {answer_text}")


@main.command()
@click.option("--seed", "seed_id", help="Filter by seed ID")
@pass_context
def questions(ctx: Context, seed_id: str | None) -> None:
    """List open questions (question-type seeds that are unresolved)."""
    store = ctx.get_store()

    if seed_id:
        # An unknown seed has no questions, but "No open questions." and exit 0
        # would read as an answer about a real seed. Refuse it instead.
        if not store.exists(seed_id):
            exit_seed_not_found(store, seed_id)
        qs = [q for q in store.questions_for(seed_id) if not is_terminal(q)]
    else:
        # Get all unresolved question-type seeds
        qs = store.list_seeds(seed_type=SeedType.QUESTION.value, include_terminal=False)

    if not qs:
        click.echo("No open questions.")
        return

    click.echo("Open questions:")
    for q in qs:
        # Find which seed this question is about
        asked_about = questions_asked_about(q)
        if asked_about:
            target = store.get(asked_about[0])
            target_title = target.title if target else "?"
            click.echo(f"  ○ {q.id}: {q.title}")
            click.echo(f"    └─ {asked_about[0]}: {target_title}")
        else:
            click.echo(f"  ○ {q.id}: {q.title}")


# --- Relationship commands ---


# The types a user may pick. Not every ``RelationType`` member: ``questioned-by``
# is the storage-side inverse of ``questions`` (docs/storage-format.md §5.2),
# laid down at the far end by the writer, so offering it here would only let
# someone create a reversed edge with no forward counterpart. ``supersedes`` and
# ``superseded-by`` are not offered either: the 0.8.0 verb ``seeds supersede``
# is their only writer, because it also changes the older seed's status.
RELATIONSHIP_TYPES = [RelationType.RELATES_TO.value, RelationType.QUESTIONS.value]


@main.command()
@click.argument("seed_id")
@click.option("--relates-to", "related_id", required=True, help="ID of related seed")
@click.option(
    "--type",
    "rel_type",
    type=click.Choice(RELATIONSHIP_TYPES),
    default="relates-to",
    help="Relationship type",
)
@pass_context
def link(ctx: Context, seed_id: str, related_id: str, rel_type: str) -> None:
    """Link a seed to another seed via typed relationship."""
    store = ctx.get_store()

    record = get_seed_or_exit(store, seed_id)
    if not store.exists(related_id):
        exit_seed_not_found(store, related_id)

    rel_type_enum = RelationType(rel_type)

    # Check if already linked
    if any(
        edge.target_id == related_id and edge.rel_type is rel_type_enum
        for edge in record.relationships
    ):
        click.echo(f"Already linked: {seed_id} ↔ {related_id}")
        return

    try:
        store.link(seed_id, related_id, rel_type_enum)
    except StoreError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    if rel_type_enum == RelationType.RELATES_TO:
        click.echo(f"Linked: {seed_id} ↔ {related_id}")
    else:
        click.echo(f"Linked: {seed_id} —[{rel_type}]→ {related_id}")


@main.command()
@click.argument("old_id")
@click.option("--by", "new_id", required=True, help="ID of the seed that replaces it")
@click.option(ALLOW_OPEN_FLAG, "allow_open", is_flag=True, help=_ALLOW_OPEN_HELP)
@pass_context
def supersede(ctx: Context, old_id: str, new_id: str, allow_open: bool) -> None:
    """Record that seed NEW (--by) replaces seed OLD_ID.

    Writes a supersedes edge on NEW naming OLD_ID, and the superseded-by edge
    on OLD_ID, at both ends like seeds link.

    Use it when a newer seed replaces an older one. Do not abandon the old
    seed for that reason.

    An open OLD_ID (captured or deferred) is resolved with the
    resolution "Superseded by <new>: <new title>". The resolve gate applies
    first: open children, question seeds or body question lists refuse it,
    unless --allow-open is given.

    A resolved or abandoned OLD_ID keeps its status and its resolution. A
    dated line "SUPERSEDED YYYY-MM-DD by <new>: <new title>" is appended to
    its body instead, so the original ruling is not overwritten.

    Every check runs before any write. A refused supersede changes neither
    file. A re-run completes whatever step is missing: an edge end, the
    resolution of an open OLD_ID, or the SUPERSEDED line. When every step is
    already done, it changes nothing and exits 0.
    """
    store = ctx.get_store()
    old = get_seed_or_exit(store, old_id)
    new = get_seed_or_exit(store, new_id)
    if old.id == new.id:
        click.echo(
            f"Error: a seed cannot supersede itself ({old.id}). Nothing was changed.",
            err=True,
        )
        sys.exit(1)
    edge_done = _has_relation(new, old.id, RelationType.SUPERSEDES) and _has_relation(
        old, new.id, RelationType.SUPERSEDED_BY
    )
    old_done = is_terminal(old) and _records_supersession(old, new.id)
    if edge_done and old_done:
        click.echo(f"Already superseded: {old.id} by {new.id}. Nothing was changed.")
        return
    if not is_terminal(old) and not allow_open:
        gate_or_exit(store, old, "resolved")

    if not edge_done:
        try:
            store.link(new.id, old.id, RelationType.SUPERSEDES)
        except StoreError as exc:
            click.echo(f"Error: {exc}", err=True)
            sys.exit(1)
        # Re-read: the record now carries the superseded-by edge link wrote.
        old = get_seed_or_exit(store, old.id)
    if old_done:
        click.echo(f"Superseded: {old.id} by {new.id} (the missing edge was written)")
        return

    if is_terminal(old):
        date_str = now_utc().strftime("%Y-%m-%d")
        note = f"SUPERSEDED {date_str} by {new.id}: {new.title}"
        _append_to_body(old, note)
        store.save(old)
        click.echo(f"{STATUS_ICONS[old.status]} {old.id}: Superseded by {new.id}")
        click.echo(f"  Status unchanged ({old.status.value}). Note: {note}")
        return

    old.status = SeedStatus.RESOLVED
    old.resolved_at = now_utc()
    old.resolution = f"Superseded by {new.id}: {new.title}"
    store.save(old)
    click.echo(f"● {old.id}: Resolved")
    click.echo(f"  Resolution: {old.resolution}")


def _has_relation(record: SeedRecord, target_id: str, rel_type: RelationType) -> bool:
    """Whether ``record`` stores an edge of ``rel_type`` naming ``target_id``."""
    return any(
        edge.target_id == target_id and edge.rel_type is rel_type
        for edge in record.relationships
    )


def _records_supersession(old: SeedRecord, new_id: str) -> bool:
    """Whether a closed ``old`` already shows that ``new_id`` superseded it.

    Either seeds supersede resolved it (the resolution names ``new_id``), or
    it was closed before and carries a SUPERSEDED body line naming ``new_id``.
    """
    if old.resolution.startswith(f"Superseded by {new_id}: "):
        return True
    line = re.compile(
        rf"^SUPERSEDED \d{{4}}-\d{{2}}-\d{{2}} by {re.escape(new_id)}: ", re.M
    )
    return line.search(old.body) is not None


@main.command()
@click.argument("seed_id")
@pass_context
def tree(ctx: Context, seed_id: str) -> None:
    """Show hierarchy and relationships for a seed."""
    store = ctx.get_store()

    record = get_seed_or_exit(store, seed_id)

    def print_seed(s: SeedRecord, indent: int = 0) -> None:
        prefix = "  " * indent
        status_icon = STATUS_ICONS.get(s.status, "?")
        click.echo(f"{prefix}{status_icon} {s.id}: {s.title}")

    # Show parent chain
    parent_chain: list[SeedRecord] = []
    current_id = record.parent
    while current_id:
        parent = store.get(current_id)
        if parent:
            parent_chain.insert(0, parent)
            current_id = parent.parent
        else:
            break

    if parent_chain:
        click.echo("Ancestors:")
        for i, p in enumerate(parent_chain):
            print_seed(p, i)

    # Show current seed
    click.echo()
    click.echo("Current:")
    print_seed(record, 0)

    # Show children
    children = store.get_children(seed_id)
    if children:
        click.echo()
        click.echo("Children:")
        for child in children:
            print_seed(child, 1)
            # Show grandchildren
            for gc in store.get_children(child.id):
                print_seed(gc, 2)

    # Show related (both ends of every edge live in this seed's own file)
    related_ids = relates_to(record)
    if related_ids:
        click.echo()
        click.echo("Related:")
        for related_id in related_ids:
            related = store.get(related_id)
            if related:
                click.echo(f"  ↔ {related.id}: {related.title}")
            else:
                click.echo(f"  ↔ {related_id}: (not found)")


@main.command()
@click.option(
    "--full",
    is_flag=True,
    help="Print the full reference (every command, capture examples, recipes) "
    "and the full project-state digest, instead of the short hook-sized form",
)
@click.option(
    "--no-digest",
    is_flag=True,
    help="Omit project state: the digest (counts, recent, exploration, questions, "
    "tags) with --full, the one count line without it",
)
@click.option(
    "--digest-limit",
    type=int,
    default=20,
    show_default=True,
    help="Max entries in --full's 'Recently Updated' section (the short form "
    "has no list to cap)",
)
def prime(full: bool, no_digest: bool, digest_limit: int) -> None:
    """Output AI-optimized workflow context for Claude Code hooks.

    By default prints the SHORT form (about bd prime's size): seed-or-bead,
    capture, essential commands, correcting, session end, and one count line.
    The seeds plugin injects it at every session start and before compaction
    (`seeds setup claude` sets that up). `seeds prime --full` prints the
    full reference and the project-state digest.

    Silently exits with code 0 if not in a seeds project.
    This enables cross-platform hook integration where both
    seeds and beads hooks can coexist.

    On an UNCONVERTED project it still emits the document, in either form, and
    still exits 0 -- but the document carries the conversion notice twice, once
    at the top and once where the project-state block would have been.
    Returning normal-looking context there was the defect (seeds-4co.18): the
    static half rendered, the state block vanished silently, and an agent
    reading it concluded the project had no seeds.
    """
    from seeds.prime import get_prime_output

    # Check if we're in a seeds project
    seeds_dir = find_seeds_dir()
    if seeds_dir is None:
        # Not in a seeds project - silent exit with success
        # CRITICAL: No output, exit 0 to enable hook coexistence
        return

    store = Store(seeds_dir)
    if not store.is_initialized():
        # A .seeds/ that holds no seed files yet -- an unconverted project, or
        # one mid-init. The static workflow text is still the right answer;
        # only the digest needs a store. Which of the two it is decides whether
        # the reader is told a block is missing.
        click.echo(
            get_prime_output(
                full=full,
                include_digest=False,
                unconverted=needs_conversion(seeds_dir),
            )
        )
        return

    click.echo(
        get_prime_output(
            store=store,
            full=full,
            include_digest=not no_digest,
            digest_limit=digest_limit,
        )
    )


def _display_path(path: Path) -> str:
    """``path`` relative to the working directory when it is under it.

    The output is meant to be pasted into a `git commit -- …`, so it has to be
    a path git will accept from where the operator is standing.
    """
    try:
        return str(path.resolve().relative_to(Path.cwd()))
    except ValueError:
        return str(path)


def _refuse_a_dirty_store(seeds_dir: Path) -> None:
    """Refuse to reformat a store that has uncommitted changes.

    A reformat mixed into somebody's uncommitted seed produces a commit
    labelled "reformat, not an edit" that is neither, and it is exactly the
    commit nobody reads line by line. Ruled by three sessions independently on
    2026-09-10, each having nearly done it: the guard belongs in the tool, not
    in the instructions somebody has to remember.

    Only the STORE is checked, not the whole tree. Measured across the fleet
    the same day: of five stores wanting a pass, four sat in trees carrying
    unrelated dirt -- a journal file, a beads log -- and refusing those would
    make the command unusable. The wider tree is handled by naming the files
    to commit rather than by refusing.
    """
    try:
        completed = git_text(seeds_dir, "status", "--porcelain", "--", str(seeds_dir))
    except GitUnavailable:
        return  # not a work tree, or no git: nothing to protect
    if completed.returncode != 0 or not completed.stdout.strip():
        return
    names = [line[3:] for line in completed.stdout.strip().split("\n")][:5]
    raise click.ClickException(
        "the store has uncommitted changes, so a reformat would be mixed into "
        "them:\n  " + "\n  ".join(names) + "\n\nCommit or stash those first. A "
        "reformat has to land on its own, or the commit that says 'reformat, "
        "not an edit' is both."
    )


@main.command()
@click.option(
    "--dry-run",
    is_flag=True,
    help="Name the files that are not canonical; write nothing.",
)
@pass_context
def normalize(ctx: Context, dry_run: bool) -> None:
    """Rewrite every seed file in the store's current canonical form.

    Files written by an older seeds still read perfectly well -- the reader
    normalizes what it can and `check --smells` reports the rest as
    `non-canonical-bytes` -- so this is never required for correctness. What it
    buys is a store that is canonical all at once, in a commit of its own,
    instead of one that reformats a body months from now inside an unrelated
    `seeds resolve`.

    Run it after upgrading seeds, and after any bump to the pinned formatter.
    """
    store = ctx.get_store()
    if not dry_run:
        _refuse_a_dirty_store(store.seeds_dir)
    config = store.seeds_dir / MDFORMAT_CONFIG
    if not dry_run:
        # A dry run writes nothing, the config included -- it is a change to
        # the store like any other, and creating it would change what the
        # very next real run then produces.
        config = write_mdformat_config(store.seeds_dir)
    files = sorted(store.files_dir.glob("*.md"))
    changed = []
    for path in files:
        before = path.read_text(encoding="utf-8")
        record = read_seed_file(path)
        after = render_seed_file(record, store.seeds_dir)
        if after == before:
            continue
        changed.append(path)
        if not dry_run:
            write_seed_file(path, record)

    verb = "would be rewritten" if dry_run else "rewritten"
    click.echo(f"{len(files)} seed file(s), {len(changed)} {verb}.")
    for path in changed:
        click.echo(f"  {_display_path(path)}")
    if changed and not dry_run:
        # Named as PATHS, and with the command spelled out, because the obvious
        # thing to type next -- `git add .seeds` -- is wrong. A seed written by
        # somebody else DURING this run lands in the same directory, and a
        # directory add sweeps it into a commit labelled "reformat" that looks
        # tidy and passes every check. Measured: clc-main's tree was clean at
        # the start and a stranger's seed appeared about a minute in.
        click.echo("\nCommit exactly these, and nothing else -- it is a")
        click.echo("reformat, not an edit, and the store may have been written")
        click.echo("to while this ran:\n")
        quoted = " ".join(_display_path(path) for path in changed)
        click.echo(f"    git commit -m 'chore(seeds): normalize' -- {quoted}")
    if config.exists():
        click.echo(f"\nFormatter config: {config}")


@main.command()
@click.option(
    "--all-ids",
    is_flag=True,
    help=f"List every seed in the Conformance section, not the first "
    f"{CONFORMANCE_CAP} of each pile.",
)
@pass_context
def doctor(ctx: Context, all_ids: bool) -> None:
    """Check for issues with the seeds installation and store.

    Reports what is true of this project: the store is there, the prefix is
    recorded, the seeds read, no edge names a missing seed, the type
    vocabulary has not drifted. It does NOT verify the files themselves --
    that is `seeds check`, which reads the same tree and gates on it.

    It also asks Claude Code whether the seeds plugin is installed, enabled
    and the same version as this CLI, and prints the command that fixes each
    one that is not. Those are warnings: seeds works without Claude Code.

    The Conformance section lists what the store needs to match the 0.8.0
    model, with a count, the seeds and a command for each pile. It reports
    only: it changes nothing, and it does not change the exit status.
    """
    passed = 0
    warnings = 0
    failed = 0

    def check_pass(name: str) -> None:
        nonlocal passed
        click.echo(f"  ✓ {name}")
        passed += 1

    def check_warn(name: str, msg: str) -> None:
        nonlocal warnings
        click.echo(f"  ⚠ {name}: {msg}")
        warnings += 1

    def check_fail(name: str, msg: str) -> None:
        nonlocal failed
        click.echo(f"  ✗ {name}: {msg}")
        failed += 1

    click.echo("seeds Doctor")
    click.echo()

    # Check the store
    click.echo("Store:")
    store = ctx.get_store()
    if store.files_dir.is_dir():
        check_pass(f"Seed files at {store.files_dir}")
    else:
        # config.yaml marks the store, and git drops an empty directory: an
        # empty store, not a broken one. The first write creates it (§1).
        check_pass(
            f"Store initialized; no seed file exists yet ({store.files_dir}/ "
            f"is created by the first write)"
        )

    # Report project prefix and nudge the user when the default doesn't
    # match the project directory name.
    click.echo()
    click.echo("Project:")
    current_prefix = store.get_prefix()
    if store.has_prefix_configured():
        check_pass(f"Prefix configured: {current_prefix!r}")
    else:
        check_warn(
            "Prefix",
            f"Using fallback {current_prefix!r}; run 'seeds rename-prefix "
            f"<name>' to record one in {store.seeds_dir / CONFIG_FILE}",
        )
    derived = sanitize_prefix(store.seeds_dir.parent.name)
    if current_prefix == DEFAULT_PREFIX and derived and derived != DEFAULT_PREFIX:
        check_warn(
            "Prefix",
            f"Default prefix {DEFAULT_PREFIX!r} doesn't match project dir; "
            f"run 'seeds rename-prefix {derived}' to customize",
        )

    # Check seeds. A strict read refuses the whole corpus on one bad file, so
    # this is also where an unreadable seed surfaces -- and it names the file,
    # which is the only thing doctor could usefully say about it.
    click.echo()
    click.echo("Seeds:")
    try:
        all_seeds = store.all()
    except (SeedFileError, StoreError) as exc:
        check_fail("Seeds", str(exc))
        click.echo("      Run 'seeds check' to see every bad file at once.")
        click.echo()
        click.echo("─" * 40)
        click.echo(f"✓ {passed} passed  ✗ {failed} failed")
        sys.exit(1)

    check_pass(f"{len(all_seeds)} seeds total")

    open_seeds = store.list_seeds(include_terminal=False)
    if open_seeds:
        check_pass(f"{len(open_seeds)} open seeds")
    else:
        check_warn("Seeds", "No open seeds")

    # Edges whose far end names a file that is not there. The foreign key
    # SQLite used to enforce is a file-existence test now, so it has to be
    # asked rather than assumed.
    click.echo()
    click.echo("Relationships:")
    edges = 0
    dangling: list[str] = []
    for record in all_seeds:
        for edge in record.relationships:
            edges += 1
            if not store.exists(edge.target_id):
                dangling.append(f"{record.id} -> {edge.target_id}")
    if not dangling:
        check_pass(f"{edges} edges, none dangling")
    else:
        check_fail("Relationships", f"{len(dangling)} edge(s) name a missing seed")
        for pair in dangling[:10]:
            click.echo(f"      {pair}")
        if len(dangling) > 10:
            click.echo(f"      ... and {len(dangling) - 10} more")
        click.echo("      Run 'seeds check' for the full picture.")

    # Check for open question-seeds
    open_questions = store.list_seeds(
        seed_type=SeedType.QUESTION.value, include_terminal=False
    )
    if open_questions:
        check_pass(f"{len(open_questions)} open questions")

    # Vocabulary drift. With seed_type an open string (seeds-0lb), this is the
    # only thing that surfaces a typo, so it is load-bearing rather than
    # cosmetic. A non-standard type is legal, hence a warning and not a failure.
    nonstandard: dict[str, int] = {}
    for record in all_seeds:
        if record.seed_type not in SEED_TYPES:
            nonstandard[record.seed_type] = nonstandard.get(record.seed_type, 0) + 1
    if nonstandard:
        click.echo()
        click.echo("Vocabulary:")
        total = sum(nonstandard.values())
        check_warn(
            "Non-standard types",
            f"{total} seeds use a type outside the standard set",
        )
        for type_name, count in sorted(nonstandard.items()):
            click.echo(f"      {type_name} ({count})")
        # Deliberately does not suggest a target. A non-standard type is legal
        # -- it may be this project's own vocabulary -- so naming one as the
        # "right" type would presume a typo doctor cannot actually detect.
        click.echo("      Remap one with: seeds retype --from <type> --to <type>")

    # A pre-0.7 client still writing to the legacy store beside the tree
    # (seeds-mlc7). Nothing else 0.7 reads would show it.
    activity = legacy_activity(store.seeds_dir)
    if activity is not None:
        click.echo()
        click.echo("Legacy store:")
        _echo_legacy_activity(activity, check_pass, check_warn, check_fail)

    # What the store needs to match the 0.8.0 model (bead seeds-tgh2).
    # Informational: it adds no pass, warning or failure to the totals.
    click.echo()
    _echo_conformance(conformance_piles(store), all_ids)

    # The Claude Code plugin (bead seeds-p7ns). seeds works without Claude
    # Code, so every finding here is a warning and `claude` being absent is
    # only a note: none of it may fail a gate that is about the store.
    click.echo()
    click.echo("Claude Code:")
    _echo_plugin_check(
        claude_plugin.check_plugin(__version__),
        on_pass=check_pass,
        on_warn=check_warn,
    )

    # There is no second store to disagree with, so there is nothing here to
    # check. `seeds doctor` used to end with a JSONL/DB comparison, and every
    # question it answered -- do the two agree, will an import refuse a record
    # -- stopped existing with the store that made them possible. Leaving those
    # checks in place, passing, would be the exact "green while broken" shape
    # they were written to prevent: a check that cannot fail is not a check.
    # File-level plausibility now lives in `seeds check`, which reads the same
    # files this does and gates on them.
    click.echo()
    click.echo("Verification:")
    click.echo("  → Run 'seeds check' to verify the files themselves.")

    # Summary
    click.echo()
    click.echo("─" * 40)
    status_parts = []
    if passed:
        status_parts.append(f"✓ {passed} passed")
    if warnings:
        status_parts.append(f"⚠ {warnings} warnings")
    if failed:
        status_parts.append(f"✗ {failed} failed")
    click.echo("  ".join(status_parts))

    # Exit non-zero on a real failure so doctor can gate a pre-commit or CI
    # hook. Warnings stay exit 0 -- they are advisory by design.
    if failed:
        sys.exit(1)


def _echo_conformance(piles: list[Pile], all_ids: bool) -> None:
    """Doctor's Conformance section: each pile's count, seeds and command."""
    click.echo("Conformance (0.8.0 model; reports only, changes nothing):")
    for pile in piles:
        count = len(pile.items)
        if not count:
            click.echo(f"  ✓ {pile.title}: 0")
            continue
        click.echo(f"  • {pile.title}: {count}")
        if pile.summary:
            click.echo(f"      {pile.summary}")
        shown = pile.items if all_ids else pile.items[:CONFORMANCE_CAP]
        for item in shown:
            click.echo(f"      {item.seed_id}  {item.detail}")
        if len(shown) < count:
            click.echo(
                f"      ... and {count - len(shown)} more "
                f"(seeds doctor --all-ids lists every one)"
            )
        click.echo(f"      → {pile.command}")


def _echo_legacy_activity(
    activity: LegacyActivity,
    check_pass: Callable[[str], None],
    check_warn: Callable[[str, str], None],
    check_fail: Callable[[str, str], None],
) -> None:
    """Doctor's lines for :func:`~seeds.convert.legacy_activity`.

    Legacy seeds the tree lacks, and legacy edits made after conversion, fail:
    that is deliberation no 0.7 command shows. A seeds.jsonl holding nothing
    the tree lacks only warns. seeds.db alone with nothing newer passes -- it
    always remains after conversion.
    """
    if activity.unreadable is not None:
        check_warn("Legacy store", f"could not be read: {activity.unreadable}")
        return
    if activity.missing_ids:
        ids = activity.missing_ids
        shown = preview_ids(ids)
        check_fail(
            "Legacy store",
            f"{len(ids)} seed(s) in the pre-0.7 store have no file in the "
            f"tree, so no 0.7 command sees them: {shown}",
        )
        click.echo(f"      Fix: {LEGACY_RECOVERY}.")
    if activity.edited_ids:
        ids = activity.edited_ids
        shown = preview_ids(ids)
        check_fail(
            "Legacy store",
            f"{len(ids)} seed(s) were edited in the pre-0.7 store after "
            f"conversion: {shown}",
        )
        click.echo(f"      Fix: {LEGACY_EDIT_RECOVERY}.")
    if activity.split:
        return
    if activity.jsonl_present:
        check_warn(
            "Legacy store",
            f"{JSONL_FILE} is still beside the tree; it holds nothing the tree "
            f"lacks. Remove it with git rm (its history stays), and upgrade "
            f"any pre-0.7 client that recreated it",
        )
    else:
        check_pass(f"{DB_FILE} holds nothing the tree lacks")


@main.command("check")
@click.option(
    "--smells",
    is_flag=True,
    help=(
        "Also report smells: an empty body, a body byte-identical to another "
        "seed's, a resolution on a non-terminal seed, a file whose bytes are "
        "not the canonical form, and a repo-wide tool configured without "
        "excluding .seeds/. Never affects the exit code."
    ),
)
@click.option(
    "--against-git",
    "against_git",
    is_flag=True,
    help=(
        "Also compare every field with its value at the previous commit and "
        "fail on one field rewritten across a large fraction of the corpus "
        "(updated_at alone does not count, since every edit bumps it), or "
        "on any seed body that moved while its updated_at did not."
    ),
)
@click.option(
    "--gate",
    is_flag=True,
    help=(
        "The commit-path check, for a hook or a justfile recipe: violations "
        "plus --against-git, never --smells. Exits 0 where there is no "
        "seed-file store. When the store equals HEAD it compares nothing and "
        "passes: unlike plain --against-git, it never audits HEAD~1. Names "
        "the escape when it refuses "
        "(SEEDS_GATE_CONFIRM=1, which only --gate reads). Implies "
        "--against-git; refuses --smells."
    ),
)
def check_cmd(smells: bool, against_git: bool, gate: bool) -> None:
    """Verify the seed files are plausible, not merely parseable.

    The violations tier runs always: every finding there is either a file the
    reader would refuse or a value that parses perfectly and is not credible --
    a title that is a filesystem path, an edge written at one end only, a stamp
    ahead of the clock. It exits non-zero, so it can gate a commit or a
    conversion.

    The violations tier also reads the pre-0.7 store, when one sits beside the
    tree: seeds it holds that the tree has no file for, or records it updated
    after their file's converted_at, mean a pre-0.7 client is still writing
    there, and no 0.7 command shows that deliberation. A seeds.jsonl that
    holds nothing the tree lacks is only a smell.

    Content plausibility is the job because format validity had nothing to say
    when a bulk sweep replaced 83 titles with a scratchpad path (seeds-wurl):
    every record parsed, both stores agreed, and every divergence check was
    correctly green for three days.

    --against-git is the tier that catches that particular sweep, and it gates
    too: a commit rewriting most of the corpus in one field has no cheap human
    review, so it needs a decision rather than a glance. It also catches the
    single seed whose body moved while its updated_at did not -- the signature
    of a formatter or linter reaching into the store, since every edit through
    seeds bumps the stamp.

    --smells is the tier that does not gate. Nothing it prints is an error, and
    nothing it prints reaches the exit code -- it reports the things worth
    noticing that cannot carry being a gate.

    --gate is the whole commit-path check, so every repo's recipe is one line:

    \b
        seeds-check:
            @command -v seeds >/dev/null 2>&1 || exit 0; seeds check --gate

    It runs violations plus --against-git, never --smells (which never gates
    and was ~94% of the cost; seeds-7q8g). A repo with no .seeds/seeds/ store
    passes silently, so the recipe is harmless anywhere. When the store equals
    HEAD, --gate compares nothing and passes. Plain --against-git audits
    HEAD~1 against HEAD there instead, as a history audit. The gate does not,
    so a confirmed mass change is not refused again on the next commit
    (seeds-2g8u). A refusal names the escape for an intended mass rewrite,
    SEEDS_GATE_CONFIRM=1 on the commit.
    Only --gate reads that variable: a hook that runs plain `seeds check
    --against-git` ignores it, so wire the hook to --gate. A `seeds
    rename-prefix` commit is read as a rename, not as a mass deletion
    (seeds-l80). A `seeds migrate` commit is read as a migration, not as a
    mass rewrite of status, tags and marks (seeds-a8sy).

    A seed that still has the retired status `exploring` is named in a
    notice that never affects the exit code. `seeds migrate` remaps it.
    """
    if gate:
        if smells:
            # "Never smells" is the ruling --gate exists to carry. Silently
            # dropping a tier someone asked for by name would be the quiet
            # shape of wrong, so the contradiction is a usage error.
            raise click.UsageError(
                "--gate never runs --smells (it never gates, and was ~94% of "
                "the gate's cost). Run `seeds check --smells` on its own."
            )
        _check_gate()
        return

    seeds_dir = find_seeds_dir()
    if seeds_dir is None:
        click.echo("Error: seeds not initialized. Run 'seeds init' first.", err=True)
        sys.exit(1)
    if needs_conversion(seeds_dir):
        # Otherwise this reports store-missing as a bare path, which is a true
        # statement of a symptom and no help at all on an unconverted repo.
        click.echo(_uninitialized_error(seeds_dir), err=True)
        sys.exit(1)

    # A pre-0.7 client writing to the legacy store beside the tree (seeds-mlc7)
    # is a violation when it holds deliberation the tree lacks, and a smell
    # when it is only a stale seeds.jsonl.
    legacy_violations, legacy_smells = legacy_findings(legacy_activity(seeds_dir))
    findings = check_violations(seeds_dir) + legacy_violations
    _echo_violations(seeds_dir, findings)
    failed = bool(findings)
    _echo_exploring_notice(seeds_dir)

    if against_git:
        # A comparison the operator explicitly asked for that could not run is
        # the exact "green while broken" shape this tier exists to prevent, so
        # no git means a loud failure rather than a quiet skip. An unborn HEAD
        # is not that case: it is a real, empty before-state.
        try:
            comparison = check_against_git(seeds_dir)
        except GitUnavailable as exc:
            click.echo(f"Error: seeds check --against-git: {exc}", err=True)
            sys.exit(1)
        _echo_git_comparison(comparison)
        failed = failed or bool(comparison.findings)

    if smells:
        smell_findings = check_smells(seeds_dir) + legacy_smells
        click.echo()
        if smell_findings:
            click.echo(format_findings(smell_findings, marker="⚠"), nl=False)
        click.echo(
            f"seeds check --smells: {len(smell_findings)} smell(s) — reporting "
            f"only, never a failure."
        )

    if failed:
        sys.exit(1)


def _echo_violations(seeds_dir: Path, findings: list[Finding]) -> None:
    """The violations tier's report: every finding, then a one-line total."""
    if findings:
        click.echo(format_findings(findings), nl=False)
        click.echo()
        click.echo(f"seeds check: {len(findings)} violation(s).")
    else:
        count = len(list(seed_files_dir(seeds_dir).glob("*.md")))
        click.echo(f"seeds check: {count} files, no violations.")


def _echo_exploring_notice(seeds_dir: Path) -> None:
    """Name the seeds still on the retired ``exploring`` status. Never fails."""
    ids = exploring_ids(seeds_dir)
    if not ids:
        return
    click.echo(
        f"seeds check: notice: {len(ids)} seed(s) still have the retired status "
        f"`exploring` ({', '.join(ids)}). Run `seeds migrate` to remap them to "
        f"`captured`. This notice never fails the check."
    )


def _echo_git_comparison(comparison: GitComparison) -> None:
    """What --against-git compared, any rename it read, and what it found."""
    click.echo()
    if comparison.store_equals_head:
        click.echo(
            "seeds check --against-git: the seed store equals HEAD, so there "
            "is nothing to compare."
        )
        return
    click.echo(
        f"seeds check --against-git: {comparison.corpus} seed(s) at "
        f"{comparison.before}, compared with {comparison.after}."
    )
    if comparison.rename is not None:
        old, new, moved = comparison.rename
        click.echo(
            f"seeds check --against-git: read as `seeds rename-prefix` "
            f"({old} → {new}, {moved} id(s) moved); judged only what the "
            f"rename does not explain."
        )
    if comparison.findings:
        click.echo(format_findings(comparison.findings), nl=False)
        click.echo(f"seeds check: {len(comparison.findings)} finding(s) against git.")


# The escape for an intended mass rewrite, owned by seeds rather than by a hook
# framework (seeds-l80). prek's and pre-commit's `SKIP=<hook id>` exists only
# when the gate is one of their hooks; a plain justfile recipe called from a
# git hook has no skip of its own, which would leave `git commit --no-verify`
# -- and that skips every other hook in the repo too.
GATE_CONFIRM_ENV = "SEEDS_GATE_CONFIRM"

GATE_REFUSAL = f"""
────────────────────────────────────────────────────────────────────────────
`seeds check --gate` refused this change. If this is a mass rewrite you
intended, confirm it explicitly -- that confirmation is the whole point of
the gate. Confirm on the command that the refusing hook belongs to:

    {GATE_CONFIRM_ENV}=1 git commit …
    {GATE_CONFIRM_ENV}=1 git push …     (when a pre-push gate runs the check)

Only `seeds check --gate` reads {GATE_CONFIRM_ENV}. It works when the hook
calls `seeds check --gate`, whether through a justfile recipe, prek or
pre-commit. A hook that runs plain `seeds check --against-git` ignores it.
Do not use `--no-verify` on either command: it skips every other hook too.
────────────────────────────────────────────────────────────────────────────"""


def _check_gate() -> None:
    """``seeds check --gate``: violations plus --against-git, on a commit path.

    What it adds over running those two tiers by hand is what the per-repo
    wrappers existed for (scripts/seeds_check_hook.py, retired by seeds-l80):
    no store is a silent pass, a refusal names its escape, and the escape is
    honoured. Which tiers run, and what each one finds, stays with the tiers.
    """
    seeds_dir = find_seeds_dir()
    if seeds_dir is None:
        return
    findings = check_violations(seeds_dir)
    # The store-missing cue is asked of check_violations rather than tested
    # with `is_dir()` here, so "there is no store" keeps one definition. It is
    # exactly one finding with that code: one violation of any other kind is
    # still a violation.
    if len(findings) == 1 and findings[0].code == "store-missing":
        click.echo("seeds check --gate: no seed-file store here — nothing to gate.")
        return

    # What the legacy store beside the tree holds that the tree lacks: the
    # violation that stops a resurrected seeds.jsonl being committed unseen.
    findings += legacy_findings(legacy_activity(seeds_dir))[0]
    _echo_violations(seeds_dir, findings)
    failed = bool(findings)
    _echo_exploring_notice(seeds_dir)
    try:
        # No HEAD~1 fallback (seeds-2g8u): a store equal to HEAD has nothing
        # to gate, and auditing the commit that already landed would refuse
        # the next unrelated commit after a confirmed mass change.
        comparison = check_against_git(seeds_dir, audit_last_commit=False)
    except GitUnavailable as exc:
        click.echo(f"Error: seeds check --against-git: {exc}", err=True)
        failed = True
    else:
        _echo_git_comparison(comparison)
        failed = failed or bool(comparison.findings)

    if not failed:
        return
    if os.environ.get(GATE_CONFIRM_ENV) == "1":
        click.echo(
            f"\nseeds check --gate: {GATE_CONFIRM_ENV}=1, so this is confirmed "
            f"rather than refused. The findings above are what was confirmed.",
            err=True,
        )
        return
    click.echo(GATE_REFUSAL, err=True)
    sys.exit(1)


@main.command("glean")
@click.option(
    "--session",
    "session_id",
    help="Glean this session id instead of the current one.",
)
@click.option(
    "--all",
    "all_sessions",
    is_flag=True,
    help="Glean every transcript this project has (a historical pass).",
)
@click.option(
    "--auto",
    is_flag=True,
    help=(
        f"File every candidate as a seed without review, tagged "
        f"{AUTO_TAG!r} so the pass can be audited or reverted. Opt-in, for "
        f"bulk historical passes only."
    ),
)
@click.option(
    "--force",
    is_flag=True,
    help="Re-glean a transcript already recorded as gleaned.",
)
@click.option(
    "--since",
    "since_value",
    help=(
        "Bound a --all pass to transcripts modified since this point. ISO date "
        "(2026-05-08), relative (7d, 2w, 3m, 1y), or 'today'/'yesterday'."
    ),
)
@pass_context
def glean_cmd(
    ctx: Context,
    session_id: str | None,
    all_sessions: bool,
    auto: bool,
    force: bool,
    since_value: str | None,
) -> None:
    """Offer what a session worked out that the corpus does not already hold.

    Reads the Claude Code transcript for a session, extracts questions raised,
    decisions with their rationale, figures somebody measured, corrections the
    user made, and question→answer→decision chains — then removes everything a
    seed already says, and prints what is left.

    The filtering is the point. One ordinary session's transcript is 502KB
    across 256 turns, most of it tool output; the caller gets a candidate list,
    never the transcript.

    The session is resolved from $CLAUDE_CODE_SESSION_ID, which Claude Code
    sets. There is no most-recently-modified guessing: on a host running
    several agents the newest transcript is routinely somebody else's, and
    gleaning the wrong session fails silently.

    Nothing here judges a candidate — that is the reviewing skill's job, and
    this command calls no model. Gleaned transcripts are recorded in
    .seeds/gleaned.jsonl and skipped on a repeat run unless --force.
    """
    store = ctx.get_store()
    if session_id and all_sessions:
        click.echo("Error: --session and --all are mutually exclusive.", err=True)
        sys.exit(1)

    since_dt = None
    if since_value:
        try:
            since_dt = parse_since(since_value)
        except ValueError as exc:
            click.echo(f"Error: {exc}", err=True)
            sys.exit(1)

    # The project root, not the process's cwd: seeds may be invoked from any
    # directory beneath it, and the transcript directory is named after the
    # directory Claude Code was started in.
    project_root = store.seeds_dir.parent

    try:
        if all_sessions:
            paths = list_transcripts(project_root, since=since_dt)
            if not paths:
                click.echo(
                    f"No transcripts for this project under "
                    f"{transcripts_dir(project_root)}."
                )
                return
        elif session_id:
            paths = [transcript_path(session_id, project_root)]
        else:
            paths = [transcript_path(resolve_session_id(), project_root)]
    except GleanError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    gleaned = read_gleaned(store.seeds_dir)
    records = store.all()

    reports = 0
    skipped = 0
    for path in paths:
        session = path.stem
        if session in gleaned and not force:
            skipped += 1
            if not all_sessions:
                click.echo(
                    f"Session {session} was gleaned "
                    f"{gleaned[session].date().isoformat()}. Nothing to do; "
                    f"pass --force to glean it again."
                )
            continue
        try:
            report = glean_transcript(path, records, session=session)
        except GleanError as exc:
            click.echo(f"Error: {exc}", err=True)
            sys.exit(1)
        if auto and report.candidates:
            auto_create(store, report)
            records = store.all()
        mark_gleaned(
            store.seeds_dir,
            session,
            candidates=len(report.candidates),
            created=len(report.created),
        )
        if reports:
            click.echo()
        click.echo(format_report(report))
        reports += 1

    if all_sessions:
        click.echo()
        click.echo(
            f"seeds glean --all: {reports} transcript(s) gleaned, "
            f"{skipped} already recorded."
        )
    elif reports and not auto:
        click.echo()
        click.echo(
            "Review these and capture what is worth keeping with `seeds jot` "
            "or `seeds create`. Nothing above has been written."
        )


@main.command("winnow")
@click.option(
    "--flavor",
    "flavors",
    multiple=True,
    type=click.Choice(FLAVORS),
    help="Run only these flavors (repeatable). Default: all of them.",
)
@click.option(
    "--since",
    "since_value",
    help=(
        "Replace every age cutoff with one point. ISO date (2026-05-08), "
        "relative (7d, 2w, 3m, 1y), or 'today'/'yesterday'."
    ),
)
@click.option("--json", "as_json", is_flag=True, help="Emit the report as JSON.")
@pass_context
def winnow_cmd(
    ctx: Context, flavors: tuple[str, ...], since_value: str | None, as_json: bool
) -> None:
    """Audit the corpus for unhealthy THINKING, not unhealthy files.

    `seeds check` asks whether the files are valid and `seeds doctor` whether
    the store is healthy. This asks the third question: is the deliberation
    still sound? It reports two tiers, and keeps them apart on purpose.

    FACTS need no judgment and are simply true: a deferral nobody came back to,
    a seed that nothing holds open any more while it stayed open, a captured
    seed nobody touched for half a year.

    CANDIDATES are the verb narrowing and stopping. A contradiction candidate is
    an edge whose two endpoints assert opposite things about one subject —
    contradictions live inside clusters, so the search walks the edge graph
    rather than every pair (2026-09-16: 444 edges rather than ~55,000 pairs).
    A staleness candidate is a resolved seed resting
    on a checkable premise, a version or a measurement; age alone is never
    evidence and never raises one. An outcome candidate is a resolved seed with
    downstream beads, where whether it worked cannot be read out of the corpus
    at all.

    Nothing here judges a candidate and nothing here calls a model. The command
    is READ-ONLY and always exits 0 — a semantic finding that can fail a build
    is one people learn to bypass.
    """
    store = ctx.get_store()

    since_dt = None
    if since_value:
        try:
            since_dt = parse_since(since_value)
        except ValueError as exc:
            click.echo(f"Error: {exc}", err=True)
            sys.exit(1)

    report = winnow(
        store.all(),
        flavors=flavors or FLAVORS,
        since=since_dt,
        seeds_dir=store.seeds_dir,
        prefix=store.get_prefix(),
    )
    if as_json:
        click.echo(json.dumps(report_as_dict(report), indent=2, sort_keys=True))
        return
    click.echo(format_winnow_report(report), nl=False)


@main.command("convert")
@click.option(
    "--keep-fixtures",
    is_flag=True,
    help=("Convert the six ruled test-fixture seeds too, instead of dropping them."),
)
def convert_cmd(keep_fixtures: bool) -> None:
    """Convert the SQLite + JSONL store into the .seeds/seeds/ markdown tree.

    Reads the UNION of the two stores, per id and per field. Never "the
    database, reconciled against the file" -- that would rebuild the
    derived-store-overwrites-durable-store shape inside the migration itself.

    Every id is classified before anything is written: db-only, jsonl-only,
    db-extends-disk, or fork. Only the first three are resolved by rule. A fork
    -- two bodies where neither is a prefix of the other -- lands as a file
    carrying both, with git conflict markers, for ordinary merge tooling.

    The tree is written alongside the pre-0.7 seeds.db and seeds.jsonl, and
    neither is rewritten.

    Re-running is ADDITIVE ONLY. Once a seed has a file, the tree is the
    durable store and the legacy files are stale, so a re-run writes only the
    ids the tree lacks -- which is how a seed a pre-0.7 client created after
    conversion is recovered. A file that already holds exactly what this would
    write is counted as already current. A file that differs -- a seed edited
    since conversion -- is NEVER overwritten: it is reported as diverged, by
    id, for you to merge by hand, and the report says so outright when a
    pre-0.7 client edited the legacy record after the file's converted_at.
    Re-running against an unchanged store rewrites nothing.

    A legacy id that `seeds rename-prefix` moved is matched to the file it
    moved to (same suffix, same created_at) and never written back under the
    old prefix; a legacy seed created under a renamed-away prefix is written
    under the current one.

    seeds.jsonl is then RETIRED: where git can restore it -- inside a work
    tree, tracked, and with no uncommitted changes -- its deletion is staged,
    so the removal lands in the same commit as the seed files. Failing any one
    of those three, the file is left alone and this says which one failed. The
    FILE is disposable; its git HISTORY must never be rewritten or filtered
    out of the repository, because `seeds history` reads it for everything
    before a seed's converted_at. seeds.db is never deleted, for the opposite
    reason: .seeds/.gitignore excludes *.db, so git holds no copy of it.

    Every run prints the exact command that reverts the state it created. On
    a re-run into an existing tree that is only the files this run wrote,
    never the tree itself.

    Exits non-zero while a fork is unresolved, a seed has diverged, or `seeds
    check` reports a violation on the output: the data landed, but the store is
    not finished.
    """
    seeds_dir = find_seeds_dir()
    if seeds_dir is None:
        click.echo("Error: seeds not initialized. Run 'seeds init' first.", err=True)
        sys.exit(1)

    try:
        report = convert(seeds_dir, keep_fixtures=keep_fixtures)
    except ConversionError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    click.echo(format_conversion_report(report))
    if report.check_findings:
        click.echo()
        click.echo(format_findings(report.check_findings), nl=False)
    if not report.clean:
        sys.exit(1)


@main.command("export")
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Emit the corpus as JSON (one object per line) on stdout.",
)
def export_cmd(as_json: bool) -> None:
    """Write the whole corpus to stdout as JSON. Creates no file.

    This serves STRUCTURED EXTRACTION: a consumer that wants fields, not
    matches -- counts by status, a join against beads, anything you would write
    SQL for. Pipe it into DuckDB on demand:

    \b
        seeds export --json | duckdb -c "SELECT status, count(*)
          FROM read_json_auto('/dev/stdin') GROUP BY 1"

    FULL-TEXT SEARCH ACROSS REPOS IS RIPGREP'S JOB, not this command's. A seed
    is a markdown file, so it is one glob over the stores:

    \b
        rg -l "adjudicat" ~/projects/*/.seeds/seeds/
        rg -i -C2 "immutable row" ~/projects/*/.seeds/seeds/

    which is better than what it replaces -- the seed id is in the path and you
    get real context lines, where grepping the retired `.seeds/seeds.jsonl`
    returned a 120-character slice of one escaped line.

    So this command exists because a pipe to stdout costs nothing -- no second
    store, nothing to diverge, nothing to sync -- and NOT because searching
    across repos needs it. One JSON object per line, so a grep hit is still a
    whole record and several repos' output concatenates into one stream.

    Either the whole corpus is written or nothing is: a file the reader refuses
    aborts before the first byte, because a stream that stops halfway looks
    exactly like a repo with fewer seeds.
    """
    if not as_json:
        # JSON is the only format, but a bare `seeds export` must not guess.
        # The retired command of this name wrote a tracked file; anyone typing
        # it from muscle memory should be told the shape changed, not handed a
        # megabyte of stdout.
        click.echo(
            "Error: 'seeds export' needs a format. Pass --json to write the "
            "corpus to stdout as JSON; it is the only format.",
            err=True,
        )
        sys.exit(2)

    seeds_dir = find_seeds_dir()
    if seeds_dir is None:
        click.echo("Error: seeds not initialized. Run 'seeds init' first.", err=True)
        sys.exit(1)
    if needs_conversion(seeds_dir):
        # Ahead of export_json, which would otherwise report the missing tree
        # as a bare path and leave the reader to work out the recovery.
        click.echo(_uninitialized_error(seeds_dir), err=True)
        sys.exit(1)

    try:
        export_json(seeds_dir, sys.stdout)
    except ExportError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)


@main.command("retype")
@click.option("--from", "from_type", required=True, help="The type to change")
@click.option("--to", "to_type", required=True, help="The type to change it to")
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Show what would change without writing to the database.",
)
@pass_context
def retype(ctx: Context, from_type: str, to_type: str, dry_run: bool) -> None:
    """Change every seed of one type to another.

    Both types are arbitrary strings, matching `seeds create --type`. That
    makes this the cleanup for a typo that slipped in (`--from ideea --to
    idea`) and equally the tool for deliberate vocabulary evolution
    (`--from concern --to risk`) across a whole project.

    Note the same openness applies to --to: a typo there is not catchable
    either. Use --dry-run first, and `seeds doctor` lists non-standard types
    afterwards.

    There is no backup step. The seed files are tracked, so `git diff` shows
    exactly what changed and `git checkout` undoes it -- which is a better
    backup than the sidecar copy this used to take of a gitignored database.
    """
    store = ctx.get_store()

    if from_type == to_type:
        click.echo(f"--from and --to are both {from_type!r}; nothing to do.")
        return

    ids = store.retype(from_type, to_type, dry_run=dry_run)

    if not ids:
        click.echo(f"No seeds have type {from_type!r}; nothing to do.")
        return

    if dry_run:
        click.echo("DRY RUN — no changes will be written.")

    verb = "Would retype" if dry_run else "Retyped"
    click.echo(f"{verb} {len(ids)} seed(s) from {from_type!r} to {to_type!r}:")
    for seed_id in ids:
        click.echo(f"  {seed_id}")

    if dry_run:
        click.echo("\nRun without --dry-run to apply.")


@main.command("rename-prefix")
@click.argument("new_prefix")
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Show what would change without writing to the database.",
)
@click.option(
    "--rewrite-bodies/--no-rewrite-bodies",
    "rewrite_bodies",
    default=True,
    help=(
        "Whether to rewrite ID references inside seed title/content/"
        "resolution. Defaults to enabled; pass --no-rewrite-bodies to skip."
    ),
)
@pass_context
def rename_prefix(
    ctx: Context, new_prefix: str, dry_run: bool, rewrite_bodies: bool
) -> None:
    """Rename the project prefix and rewrite all seed IDs to use it.

    NEW_PREFIX must start with a lowercase letter and contain only lowercase
    letters, digits, and hyphens. The current prefix is read from
    ``.seeds/config.yaml``; all top-level IDs (and their children, and every
    edge at both ends) using the old prefix are rewritten, and the seed files
    are renamed to match. ID references inside seed bodies (``title``,
    ``body``, ``resolution``) are also rewritten unless
    ``--no-rewrite-bodies`` is passed.
    """
    store = ctx.get_store()

    sanitized = sanitize_prefix(new_prefix)
    if not sanitized:
        click.echo(
            f"Error: invalid prefix {new_prefix!r}. Must start with a "
            "lowercase letter and contain only lowercase letters, digits, "
            "and hyphens.",
            err=True,
        )
        sys.exit(1)
    if sanitized != new_prefix:
        click.echo(f"Note: sanitized prefix to {sanitized!r}")

    old_prefix = store.get_prefix()
    if old_prefix == sanitized:
        click.echo(f"Prefix already set to {sanitized!r}; nothing to do.")
        return

    try:
        id_map, body_changes = store.rename_prefix(
            sanitized,
            old_prefix=old_prefix,
            rewrite_bodies=rewrite_bodies,
            dry_run=dry_run,
        )
    except StoreError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    if dry_run:
        click.echo("DRY RUN — no changes will be written.")

    if id_map:
        verb = "Would rename" if dry_run else "Renamed"
        click.echo(
            f"{verb} {len(id_map)} IDs from prefix {old_prefix!r} to {sanitized!r}:"
        )
        for old_id, new_id in sorted(id_map.items(), key=lambda x: x[1]):
            click.echo(f"  {old_id} → {new_id}")
    elif not body_changes:
        click.echo(f"Updated prefix to {sanitized!r} (no IDs matched {old_prefix!r}).")

    if body_changes:
        verb = "Would rewrite" if dry_run else "Rewrote"
        click.echo(f"\n{verb} {len(body_changes)} ID reference(s) inside seed bodies:")
        for change in body_changes:
            click.echo(f"  {change.seed_id} ({change.field}):")
            click.echo(f"    - {change.old_snippet}")
            click.echo(f"    + {change.new_snippet}")

    if dry_run:
        click.echo("\nRun without --dry-run to apply.")
        return

    if id_map:
        click.echo(
            f"\nRenamed {len(id_map)} file(s) under {store.files_dir}. "
            "`git status` shows the renames; `seeds check` verifies them."
        )


@main.command("migrate")
@pass_context
def migrate(ctx: Context) -> None:
    """Bring every seed in the store to the 0.8.0 vocabulary.

    Run it once in each store after upgrading to 0.8.0.

    \b
    - A seed with the retired status `exploring` becomes `captured`.
    - A seed whose resolution starts with "Recorded as a trellis in" (the text
      `seeds trellis` writes) gets the `trellis` mark and loses a `trellis`
      tag. A `trellis` tag on any other seed stays a tag, and is listed.

    updated_at does not change, because the migration is not an edit to the
    deliberation. The command is idempotent: a second run changes 0 seeds.
    Commit the result. `seeds check --against-git` reads it as a migration,
    not as a mass rewrite.
    """
    store = ctx.get_store()
    report = migrate_store(store)

    changed = report.seeds_changed
    click.echo(
        f"seeds migrate: {len(changed)} seed(s) changed; updated_at left as it was."
    )
    sections = (
        ("exploring → captured", report.statuses),
        ("trellis tag → trellis mark", report.trellises),
        ("not a trellis by resolution; left as a tag", report.tags_left),
    )
    for label, ids in sections:
        click.echo(f"  {label}: {len(ids)}")
        for seed_id in ids:
            click.echo(f"    {seed_id}")


@main.command("prefix")
@pass_context
def show_prefix(ctx: Context) -> None:
    """Show the current project prefix."""
    store = ctx.get_store()
    click.echo(store.get_prefix())


# One option object on both names, so `--reinstall`/`--upgrade` cannot drift
# apart between `seeds setup claude` and `seeds skills install`.
_reinstall_option = click.option(
    "--reinstall",
    "--upgrade",
    "reinstall",
    is_flag=True,
    help="Force a clean refresh: re-read the marketplace from source and replace "
    "the installed plugin. Use after upgrading the seeds CLI so Claude Code picks "
    "up the new skills and session hooks.",
)


def _echo_plugin_check(
    plugin_check: claude_plugin.PluginCheck,
    on_pass: Callable[[str], None],
    on_warn: Callable[[str, str], None],
) -> None:
    """Print what the plugin detector found: `seeds doctor` and
    `seeds setup claude --check` both render it through here."""
    if not plugin_check.claude_found:
        click.echo(
            "  → `claude` is not on PATH, so the Claude Code integration cannot "
            "be checked. seeds works without it."
        )
    elif plugin_check.error:
        on_warn("Claude Code plugin", f"cannot be checked: {plugin_check.error}")
    elif plugin_check.problems:
        for problem in plugin_check.problems:
            on_warn("Claude Code plugin", problem.message)
            click.echo(f"      Fix: {problem.fix}")
    else:
        on_pass(f"seeds plugin {__version__} installed and enabled")


@main.group()
def setup() -> None:
    """Set up Claude Code: skills and session hooks.

    `seeds setup claude` installs the Claude Code plugin: the seeds:* skills,
    and the SessionStart and PreCompact hooks that run `seeds prime`.
    """


@setup.command("claude")
@_reinstall_option
@click.option(
    "--check",
    is_flag=True,
    help="Install nothing: report whether the plugin is installed, enabled and "
    "current, with the fix for each that is not. Exits 1 unless it is. The same "
    "check `seeds doctor` runs.",
)
def setup_claude(reinstall: bool, check: bool) -> None:
    """Install seeds' Claude Code integration: skills and session hooks.

    Installs and enables the seeds plugin at user scope, through Claude Code's
    own `claude plugin` commands. The plugin provides the seeds:* skills, and
    declares SessionStart and PreCompact hooks that run `seeds prime`, so every
    session starts, and every compaction resumes, with the short seeds primer
    in context.

    Idempotent and safe to re-run. Always ensures the plugin ends up *enabled* —
    install/update alone can leave it disabled, which silently drops every
    seeds:* skill from new Claude Code sessions. Pass --reinstall (alias
    --upgrade) after upgrading the seeds CLI to replace a stale cached copy.

    `seeds skills install` is the older name for this command, and does the
    same thing.
    """
    if check:
        if reinstall:
            raise click.UsageError("--check installs nothing; drop --reinstall.")
        plugin_check = claude_plugin.check_plugin(__version__)
        click.echo("Claude Code:")
        _echo_plugin_check(
            plugin_check,
            on_pass=lambda name: click.echo(f"  ✓ {name}"),
            on_warn=lambda name, msg: click.echo(f"  ⚠ {name}: {msg}"),
        )
        # Unlike doctor, this is a check of the integration alone, so anything
        # short of a verified, current, enabled plugin is a failure here.
        if not plugin_check.claude_found or plugin_check.error or plugin_check.problems:
            sys.exit(1)
        return
    install_claude_integration(reinstall)


@main.group()
def skills() -> None:
    """Old name: `skills install` = `setup claude`."""


@skills.command()
@_reinstall_option
def install(reinstall: bool) -> None:
    """Alias of `seeds setup claude`: install the seeds Claude Code plugin.

    Installs and enables the plugin that provides the seeds:* skills and the
    SessionStart and PreCompact hooks running `seeds prime`. Identical to
    `seeds setup claude`, which is the name to use in new instructions.
    """
    install_claude_integration(reinstall)


def install_claude_integration(reinstall: bool) -> None:
    """The one installer behind `seeds setup claude` and `seeds skills install`."""
    import importlib.resources

    if claude_plugin.claude_path() is None:
        click.echo("`claude` CLI not found. Install Claude Code first.", err=True)
        raise click.Abort()

    plugin = claude_plugin.PLUGIN

    def claude(*args: str, fatal: bool = False) -> subprocess.CompletedProcess[str]:
        """Run a `claude` subcommand; abort the install only when fatal."""
        proc = claude_plugin.run_claude(*args)
        if proc.returncode != 0 and fatal:
            click.echo(
                f"`claude {' '.join(args)}` failed: {proc.stderr.strip()}", err=True
            )
            raise click.Abort()
        return proc

    plugin_path = str(importlib.resources.files("seeds") / "plugin")

    # Register the local marketplace (idempotent — re-adding is a no-op/warning).
    claude("plugin", "marketplace", "add", plugin_path)
    if reinstall:
        # Re-read marketplace.json + plugin files from the on-disk source so an
        # upgraded seeds CLI's newer skill content is picked up.
        claude("plugin", "marketplace", "update", claude_plugin.MARKETPLACE)

    # The same detector `seeds doctor` reads, so the two cannot disagree about
    # what "installed" means. Only the user-scope copy counts: that is the one
    # every command below names with `--scope user`.
    try:
        installs = claude_plugin.plugin_installs()
    except claude_plugin.ClaudeListError as exc:
        click.echo(str(exc), err=True)
        raise click.Abort() from exc
    installed = claude_plugin.user_install(installs) is not None

    if reinstall and installed:
        # Drop the cached copy so we re-copy fresh content. The plugin manifest
        # version is not always bumped, so `plugin update` can no-op on changed
        # content — a clean uninstall/install is reliable.
        claude("plugin", "uninstall", plugin, "--scope", "user", "-y")
        installed = False

    if installed:
        claude("plugin", "update", plugin, "--scope", "user", fatal=True)
        action = "updated"
    else:
        claude("plugin", "install", plugin, "--scope", "user", fatal=True)
        action = "installed"

    # Always enable — a freshly installed/updated plugin can land disabled, which
    # is exactly the failure mode where seeds:* skills never appear in sessions.
    claude("plugin", "enable", plugin, "--scope", "user")

    click.echo(f"seeds plugin {action} and enabled.")
    click.echo(
        "Start a new Claude Code session to load the seeds:* skills "
        "and the `seeds prime` session hooks."
    )


@main.command("candidates")
@click.argument("source", type=click.File("r"), default="-")
@click.option(
    "--since",
    "since_value",
    help=(
        f"How far back to look. ISO date (2026-08-01), relative (30d, 6w), "
        f"or 'today'/'yesterday'. Default: {DEFAULT_SINCE_DAYS}d."
    ),
)
@click.option("--json", "as_json", is_flag=True, help="Emit the report as JSON.")
@pass_context
def candidates_cmd(
    ctx: Context, source: IO[str], since_value: str | None, as_json: bool
) -> None:
    """Which seeds did recently-closed beads claim to discharge?

    Reads bead records as JSON on stdin and prints the seeds they cite that are
    still open, and the resolved seeds that still need a note on what shipped.
    This is the discovery half of `resolve-seeds-from-beads`, run
    when the session that shipped the work is long over and nobody remembers
    which seeds it came from:

        bd list --status=closed --closed-after=2026-08-15 --json | seeds candidates -

    Nothing here shells out to `bd`, so seeds keeps no dependency on it and the
    same input can come from a file or a fixture. Pipe the FULL closed set, not
    a pre-narrowed one: every bead ID in the input helps tell a bead reference
    apart from a seed reference, which is the one thing their identical shapes
    cannot settle.

    Each candidate carries its evidence class. A [source] candidate came from a
    bead's structured `Source:` field, recorded by whoever converted the seed. A
    [prose] candidate was text-matched out of a description, which is a strictly
    weaker claim -- a bead that MENTIONS a seed is indistinguishable here from
    one that implemented it. Seeds named on a `Context:` line are cited rather
    than discharged and are never offered.

    A resolved seed named on the `Source:` line of a closed bead goes to a
    second pile: "Resolved, and a Source: bead closed since: append what
    shipped". `resolved` means the discussion is over, not that code shipped,
    so the seed still needs a note that says what the bead shipped. A pair
    leaves the pile when the seed's body or resolution names the bead ID.
    Prose mentions never feed this pile, and abandoned seeds never enter it.

    Lineage that breaks the `Source: <id>[, <id>]*`-in-notes contract is
    reported, not read: a notes line with a non-ID token (`Source: seed x-1`)
    is MALFORMED, a `Source:`/`Context:` line in description, design or
    acceptance_criteria is MISPLACED. Neither yields a [source] candidate.
    While either is present an empty result does NOT mean nothing to close.

    The window is stateless and always printed. A gap longer than it will miss
    its early span, and that line is the only thing that makes the hole visible.

    This command is READ-ONLY. It finds things to verify. It never resolves
    or appends anything, and a candidate is not a finding until someone has
    pointed at the code that discharges it.
    """
    store = ctx.get_store()

    try:
        since_dt = parse_since(since_value or f"{DEFAULT_SINCE_DAYS}d")
    except ValueError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    try:
        records = load_bead_records(source.read())
    except CandidatesError as exc:
        click.echo(f"Error: {exc}", err=True)
        click.echo(
            "Hint: pipe `bd list --status=closed --json` into this command.", err=True
        )
        sys.exit(1)

    report = find_candidates(
        records,
        store.all(),
        prefix=store.get_prefix(),
        since=since_dt,
        seeds_dir=store.seeds_dir,
    )
    if as_json:
        click.echo(json.dumps(candidates_as_dict(report), indent=2, sort_keys=True))
        return
    click.echo(format_candidates_report(report), nl=False)


# Commands 0.7 removed. Each name stays registered, hidden, so an agent
# following a pre-0.7 instruction (`seeds sync` at session start, say) is told
# what replaced it instead of getting Click's bare "No such command". Guidance
# an agent needs ships in the package, error text included (seeds-gi9k,
# seeds-nera).
_NO_STORE_TO_SYNC = (
    "the seed files under .seeds/seeds/ are the store and are written "
    "directly; commit them -- there is nothing to sync or import. In an "
    "unconverted project, run 'seeds convert'."
)
_REMOVED_COMMANDS = {
    "sync": _NO_STORE_TO_SYNC,
    "import": _NO_STORE_TO_SYNC,
    "serve": (
        "the web view was removed and nothing replaces it; read seeds with "
        "'seeds list', 'seeds show <id>' and 'seeds tree <id>'."
    ),
    "suggest": (
        "use 'seeds search <regex> --all' to find existing seeds about a "
        "topic (a regex search over the seed files; no ranking or stemming)."
    ),
}


def _tombstone(name: str, replacement: str) -> click.Command:
    """A hidden command that refuses, whatever it is passed, and says why."""

    def callback(args: tuple[str, ...]) -> None:
        del args
        raise click.ClickException(f"'seeds {name}' was removed in 0.7: {replacement}")

    return click.Command(
        name,
        callback=callback,
        params=[click.Argument(["args"], nargs=-1, type=click.UNPROCESSED)],
        hidden=True,
        add_help_option=False,
        context_settings={"ignore_unknown_options": True},
    )


for _name, _replacement in _REMOVED_COMMANDS.items():
    main.add_command(_tombstone(_name, _replacement))


if __name__ == "__main__":
    main()
