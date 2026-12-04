---
id: seeds-gc3f
title: Should seeds refuse writes in a primary checkout by default, with an env var override?
status: captured
type: question
created_at: 2026-12-04T14:07:38.327307+00:00
updated_at: 2026-12-04T14:42:00.160657+00:00
---

Question from Ryan (2026-12-04): should seeds itself have a directive to use worktrees for any seeds modification by default, with an environment variable (or similar) needed to override it?

## Why it came up

Ryan's rule: worktrees are used for everything, and bypassing them is the main failure. Seeds work is already committed on its own branch made with `wt switch --create` (ruled 2026-10-27), because two sessions committing in one checkout collide on index.lock and test each other's unfinished changes.

A workflow study of Ryan's sessions from 2026-10-01 to 2026-12-03 (home-manager seed hm-r0m) found:

- 695 seed writes from Bash.
- 5,720 messages between sessions. About 23% of them filed or asked for a bead or seed in ANOTHER repo.
- About 5% of the messages were spent coordinating one shared checkout (uncommitted edits, locks, serial merges).

On 2026-12-04 home-manager deployed a Claude Code PreToolUse hook (bead hm-2fyd). It refuses Edit and Write to tracked files in any repo's primary checkout. It cannot see the seeds CLI, because seeds writes its own files from a Bash command. So a seed written into a busy repo's primary checkout is the remaining gap. That includes a seed that one repo's session writes into another repo's checkout.

## Options (not ruled)

(a) RECOMMENDED by the agent: seeds refuses every write (create, jot, update, ask, answer, resolve and the rest) when the store is in a primary checkout, that is, when `git rev-parse --git-dir` equals `--git-common-dir`. The message gives the exact `wt switch --create <branch>` command. An environment variable (for example SEEDS_ALLOW_PRIMARY=1) allows the write. Read commands are not affected. A store outside git is not affected.

(b) seeds creates or reuses a seeds worktree by itself and writes there. This needs fewer steps, but it creates branches silently, and somebody still has to merge them.

(c) No change. Rely on the Edit/Write hook and the 2026-10-27 branch rule.

## Open points

- Should seeds:tend, seeds-to-beads and the other skills change, or do they already run seeds from the worktree path? Measure this before ruling.
- Cross-repo filing: under (a), a session in repo A cannot write a seed into repo B's primary checkout. It must message B's session instead, as 23% of the messages already do.

UPDATE 2026-12-04 (Ryan, from home-manager): Ryan wants this offered to the seeds project as a suggestion, not ruled from home-manager. It stays an open question for the seeds project to decide.
