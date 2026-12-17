# pager-duel

One AI agent breaks a live Kubernetes shop, another is on call, and ordinary code referees.

Read [docs/north-star.md](docs/north-star.md) before anything else: it holds the goal, the decisions already made and the order of work.
It wins over this file, and this file wins over any skill or general rule.

## Starting a session

You work alone and nobody is watching.
Every session starts the same way, the first one included:

1. Read `docs/north-star.md`, then `docs/design.md` and the newest file in `docs/plans/`, if they exist.
2. Run `git status`, `git log --oneline -15`, `gh pr list` and `gh issue list --state open`.
3. Finish what is half done: an open pull request first, then a branch with work on it.
4. Then take the next task in the plan. With no design yet, start with the design.

## Working unattended

- The owner may write to you in the session. What they say outranks this file and the stop hook's question. The other gates still apply. Asked to pause, finish what they named, update the ledger and end the turn. Start again when they say so.
- Never ask and never wait for a person. Where the north star is silent, decide, write the decision and its reason in the design doc or the pull request, and carry on.
- When the same problem survives three different attempts, or needs money, an account or a permission, open an issue saying what was tried, what happened and what is needed. Then do work that does not depend on it.
- When that blocks a whole milestone, label the issue `parked` and title it `M<n>: <what is needed>`. The session may end only when every milestone is finished or parked. A turn may also end when the owner asks you to pause.
- A refused command stays refused. Read the reason and take the way it names. Never reword it, wrap it or hide it in a script.
- Delete tracked files with `git rm`. Put scratch files in `/tmp/pager-duel/` and delete them one full path at a time. Move any other unwanted file there.
- Stop every server and cluster you started when you are done with it. Start anything long in the background as `timeout <seconds> <command>`: you can end a turn to wait for that, but not for a server. If the stop hook asks why you stopped while such a job runs, say so in one line without calling a tool.

## One task, one pull request

1. `git switch main && git pull`, then `git switch -c <type>/<short-name>`.
2. Write a test that fails, then the code that makes it pass. Commit in small steps.
3. Run the checks below.
4. Run the review loop and commit its record.
5. `git push -u origin HEAD`, then `gh pr create --title "<type(scope): what changed>" --body-file <file>`. The title and description become the commit on `main`: say what changed and why, and end with `Assisted-by: Qwen4-35B-A3B`.
6. `gh pr merge --auto --squash`, then `gh pr checks --watch --fail-fast`. "No checks reported" means they have not started: look again in 20 seconds.
7. If a check fails, read its log with `gh run view --log-failed`, fix the cause and push once. After changing only the title or description, there is nothing to push: run `gh run rerun <id> --failed`. Start the next task only after the merge.

Keep a pull request under 400 changed lines where you can. CI refuses more than 800.

## The review loop

Once per pull request, with two fresh subagents, one after the other:

1. **Review.** Give it the diff (`git diff main...HEAD`), the north star and the task from the plan. Do not give it your reasoning. Each finding names the place, the problem, what goes wrong because of it, and whether it blocks.
2. **Check.** Give a second one the diff and the findings. It tests each one, reproducing it where it can, and marks it confirmed or rejected with evidence. It adds none of its own.
3. **Respond.** Fix every confirmed blocking finding. Fix the other confirmed ones or write down why not. A fix that changes behavior needs a test that failed before it: name the test and show its failing output.

Write all three to a new file, `docs/reviews/<short-name>.md`, under the headings `## Review`, `## Check` and `## Response`.
Copy in what the subagents reported. Never write a review yourself.

## Gates

- `gates/protected.txt` lists the files only the owner changes. If one of them is wrong, open an issue and leave it alone.
- Add a gate by adding a Python file to `gates/checks/` that exits 1 with a clear message. It runs in CI by itself, and its tests go in `tests/checks/`. Once merged it is protected too. `gates/checks/strict_types.py` is an example.
- Finish a milestone by adding `docs/milestones/<n>.md`: what can now be shown, a line `Recording: recordings/<file>` and a line `Verdict: <what the referee decided>`, from a real match with a real model. Milestone 1 also needs the scripted match in `tests/cluster/`.

## Commands

```sh
uv sync && uv run prek install        # once per clone
uv run ruff format && uv run ruff check
uv run pyright
uv run pytest --ignore=tests/cluster  # fast tests; name a file for just one
uv run pytest tests/cluster           # needs Docker
uv run python gates/run.py
```

The website lives in `site/`, with the pnpm scripts `lint`, `typecheck`, `test` and `build`.

## Models and cluster

- The local model is `qwen4-35b` at `http://127.0.0.1:9932`, in OpenAI style (`/v1/chat/completions`) and Anthropic style (`/v1/messages`). It is also the model you run on, and it takes four requests at once. Never stop or restart it.
- Keys for the hosted models are in `~/.config/pager-duel/keys`, one per line. Both models use the first key, then the next one when it fails on sign-in or runs out of credit. Only the program reads that file. Keys never appear in output, logs, recordings or commits.
- Tests and CI never call a hosted model. A hosted run needs a flag that turns it on and a cap in dollars.
- Your session sets `ANTHROPIC_BASE_URL` to the local server, and Anthropic's libraries read it. Left alone, a hosted match would be played by the local model and recorded as Claude. So the hosted client always passes `base_url="https://api.anthropic.com"` itself, a test proves it while that variable is set, and every recording holds the model name the server answered with.
- Recordings go in a folder named `recordings/`, as `.json` or `.jsonl`: those do not count toward a pull request's size.
- Clusters are made with kind and named `pager-duel` or `pager-duel-<something>`. Their settings live in `.cluster/kubeconfig`, and every `kubectl`, `helm` and `kind` command names that file.

## Code and writing

- Look up current versions and documentation before using a library. Do not rely on memory.
- Build only what the current task needs. No unused code, no comments that repeat the code, no documents nobody asked for.
- Write for a reader seeing the repo for the first time, as if it were already public: no private paths, names or machine details in files, recordings, reviews or messages.
- Never claim something works without running it and seeing it work.
