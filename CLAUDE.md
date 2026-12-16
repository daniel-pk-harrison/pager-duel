@AGENTS.md

## Skills

Use the superpowers skills for the phases in the north star, with these changes.
They replace every step in a skill that asks, offers a choice or waits for approval.

| Skill | What to do here |
|---|---|
| brainstorming | Skip the questions: the north star answers them. Compare two or three approaches, pick one, and write `docs/design.md`. Skip the builder check and the visual companion. Passing the review loop is the approval |
| writing-plans | Write `docs/plans/m<n>.md` when milestone n starts, under 800 lines. Do not offer a choice of how to run it |
| using-git-worktrees | Work on a branch in this folder. No worktrees |
| subagent-driven-development | One implementer subagent per task. The review loop in AGENTS.md replaces the task review, the fix loop and the final review. Merging your own pull request is allowed, so it is not a reason to stop |
| finishing-a-development-branch | Always open a pull request and merge it once `gate` passes. Offer no options |

- Run one subagent at a time and wait for it. They share one graphics card.
- A subagent starts with no memory of this session. Tell it which files to read, and that it must not ask, commit to `main` or merge.
- Your notes do not survive a summary. Keep the ledger that subagent-driven-development describes, and tick off tasks in the plan inside each task's pull request.

## PR flow

- Parallel: 1 PR at a time by 1 agent
- Required check: `gate`. Up to date: off. CI on push to default branch: on. Merge: squash. Delete branch: on. Auto-merge: on
- CI budget: 10 min per PR run; timeouts 10 min
- Full suite, once per head: in CI. Local dev: `uv run pytest <test file>`
- Not committed: `dist/`, `site/dist/`
- Decided 2026-12-15; GitHub settings: applied
