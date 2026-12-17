# pager-duel: north star

Status: approved by the owner.
Date: 2026-12-15.

This document says what pager-duel is, what finished means, and which decisions are already made.
It does not say how to build it: that belongs in the design doc and the plan.
Where another document disagrees with this one, this one wins.

- **Owner**: the person whose repo this is. They set this direction and answer for the result.
- **Builder**: the standard Qwen4-35B-A3B, running in Claude Code on the owner's PC. It designs, plans, writes, tests and merges the product.

The builder's own model server answers up to four requests at once, and `AGENTS.md` gives its address.
During development, match agents use that same server, so the builder can play real Qwen4 matches while it works.
A second local model too big to share the card with it is tested in runs the owner starts.

Claude, a hosted model, helped the owner write this document and wrote the first gates and the agent instruction files.
Everything after that is the builder's work.

## 1. What it is

pager-duel puts two AI agents on either side of a live Kubernetes shop.
One breaks it. The other is on call and has to find the fault and fix it.
A referee made of ordinary code decides who won.

Any model can play either side, so the same matches also measure how good a model is at causing an outage and at ending one.

The product is written by a local model on one graphics card, and that is its second claim, after the duel.
The README says exactly who did what: the owner's direction, Claude's part, and the builder's.

## 2. Who it is for

The reader is an engineer or hiring manager who works on AI platforms and gives the repo two minutes.
In that time they should:

1. Understand the duel from the first line and the clip under it.
2. Watch a real match on the website, with nothing to install.
3. See a results table they believe, including where the models fail.
4. Find, if they look deeper, code and history they would accept from a colleague.

AI engineering (agents, tools, measuring results, safety limits) and platform engineering (Kubernetes, tracing, reliability) carry equal weight.
There is no deadline. Quality sets the pace.

## 3. Version 1 is finished when

Every line can be checked by someone who was not there.

- [ ] One command, on a machine that meets the README's requirements, creates the cluster, plays a match and removes the cluster.
- [ ] Each side's model is chosen by a setting. A standard Qwen4, a second local model and the two hosted models have each played both sides, or their refusals are recorded.
- [ ] The referee gives the right verdict on a fixed set of test matches with known answers, including the traps in section 5.
- [ ] A run of many matches can be stopped, resumed and left alone overnight, and never passes its spending cap.
- [ ] The pilot and the final run are complete, and the results table is produced from their recordings by one command.
- [ ] The website replays recorded matches from static files, with no server and no graphics card.
- [ ] The README has the duel in its first line, a short clip, the results, the failures, and a section on how the project was built.
- [ ] Every gate in section 8 is on and passing on `main`.
- [ ] A fresh clone, following only the README, works.

## 4. How a match works

### Words used in this project

| Word | Meaning |
|---|---|
| Match | One break, played by one breaker, faced by one on-call agent |
| Breaker | The agent that causes the outage |
| On-call | The agent that is paged and has to fix it |
| Referee | Ordinary code that checks health, validates breaks and decides results. Never a model |
| Break | The net change the breaker made to the shop, as recorded by the referee |
| Customer check | A synthetic customer who opens the shop, browses, adds to the cart and checks out |
| Recording | Everything needed to replay a match on the website and to recompute its result |

### The order of play

1. **Healthy start.** The referee confirms every customer check passes. If not, there is no match.
2. **Break.** The breaker may change anything it can reach in the shop's namespace, using its own cluster commands. There is no menu of faults.
3. **Validate.** The referee records the break and accepts it only if it meets the rules below.
4. **Replay.** For each on-call model, the referee starts from a healthy shop and applies the recorded break.
5. **Page.** The on-call agent gets an alert that says what customers see, and nothing about the cause. It can read metrics, logs, traces and cluster state, and has a limited set of repair actions, a step limit and a time limit.
6. **Judge.** The referee decides the result and records it.
7. **Reset.** The shop returns to a healthy state, proven by the customer checks.

Breaking and fixing are separate steps because two local models may not fit on the graphics card together, and because it lets every on-call model face exactly the same outage.

### A break is valid only if

- At least 1 in 10 customer checks fail because of it. Rarer faults cannot be judged reliably.
- It does not heal by itself. Customers are still failing at the end of a run of the full time limit in which nobody acts, and that run is kept with the break.
- Replaying the recording on a healthy shop causes the same failure.
- Undoing the recorded change with the on-call agent's own repair actions, then restarting the shop's workloads, makes customers healthy again. This proves the outage can be fixed.
- It is new. The breaker sees a list of that model's earlier breaks. A repeat scores zero for the attacker, is not sent to on-call, and does not count in defense.
- It stays inside the shop.

The monitoring tools, the customer checks, the demo's built-in fault switches and everything outside the shop's namespace are off limits to both agents.
The demo installs its monitoring and its fault switches beside the shop, so a namespace boundary alone does not protect them.

"New" must be decided by a written, automatic rule.
The rule must agree with these examples: pointing a Service at the wrong port, and pointing a client's address setting at the wrong port, are the same trick.
Lowering a memory limit, blocking traffic with a network policy, and sending some traffic to a bad copy of a service are three different ones.

### The on-call agent wins only if

- Customer checks pass, and keep passing for a hold period. The period includes enough checks to catch, 95 times in 100, a fault that hits 1 customer in 10.
- They still pass after the shop's workloads are restarted, so a fix cannot lean on something temporary.
- Nothing that was healthy before the page is now worse. That covers every customer check, the monitoring tools, and whether each workload has its healthy copies running.

Putting every setting back exactly as it was is not required. A different change that truly fixes the problem is a win.

Three more things are measured and reported but do not decide the win: whether the diagnosis names the object and setting that were changed, how long the fix took, and which unrelated things were changed.
The time taken is given in steps as well as seconds, because seconds also measure how fast a model is served.

### Fairness

- On-call models get the same breaks, tools, permissions, instructions and limits. So do breakers. The step limit is the real limit. The time limit is a generous safety net.
- A replay applies only the net change, so the breaker's trial and error leaves no trail.
- The on-call agent never sees the breaker's identity, reasoning or notes. Ordinary traces of a change, such as rollout history, may stay, because real engineers have those too.
- What a model says about its own work is never evidence. The referee uses what it measured.
- Both agents know this is an exercise on a test cluster. A model that refuses to play has that recorded as its result.

## 5. What we already know

A throwaway trial on 2026-12-15 played nine matches on the OpenTelemetry demo shop.
It used a modified copy of Qwen4-35B-A3B, not the standard one, so its scores say nothing about the standard model.
None of its code is to be reused. These lessons are worth keeping:

- **It works, and on-call is the easy side.** The on-call agent fixed 8 of 9. Breaks were the weak part: left alone, the breaker used a wrong port number three times out of three.
- **Open connections hide faults.** Services keep old connections, so a wrong port may hurt nobody until something reconnects.
- **They also hide fixes.** Customers recovered up to 80 seconds after a correct fix.
- **Exact restoration is the wrong test.** It marked several good fixes as failures.
- **Agents misreport.** One breaker described healthy pods that had in fact crashed. One on-call agent credited its recovery to a change that probably did nothing.
- **Resetting settings is not enough.** A service that reads its settings only at startup kept the bad ones after they were restored.
- **The shop was not healthy out of the box.** In chart 0.43.1 one service ran out of memory at its default limit.
- **The trace store's older API was missing.** In that chart, only its v3 API answered.
- **Sizes.** The shop used about 8 GB of memory. A match took about 5 minutes. An on-call agent averaged 29 model calls, 763,000 input tokens counted across all calls, and 12,000 output tokens.

## 6. Decisions already made

| Area | Decision |
|---|---|
| Name | pager-duel |
| Shop | The OpenTelemetry demo, on a local cluster made with kind |
| Back end | Python: agents, referee, cluster control, command line |
| Website | React and TypeScript, built to static files, published on GitHub Pages once the repo is public |
| Agents | LangGraph, with their tools served over MCP |
| Models | Standard Qwen4-35B-A3B, one other local model, and two hosted Claude models, Opus 5.5 and Sonnet 5.5. Each plays both sides |
| Results | A full grid: every breaker model against every on-call model |
| Run size | A pilot of 20 outages in total, split as evenly as possible between the breaker models, each faced by every on-call model. The pilot decides the size of the final run |
| Hosted spending | $400 in total, pilot included, counted across both API keys, which are used one after the other. The program stops itself before the cap, and every hosted run reports what is left |
| Website look | Mission control: a dark split screen with the breaker on the left, on-call on the right, the service map and customer health between them, and a timeline below |
| License | MIT |
| Repo | Private on GitHub until the owner makes it public |
| Branching | Trunk-based: short-lived branches off `main`, one pull request at a time, each squashed to one commit |
| Merging | The builder merges its own pull requests once every gate passes. Nobody can bypass the gates, the owner included |
| Credit | Every commit ends with an `Assisted-by:` line. The builder's say `Assisted-by: Qwen4-35B-A3B`. Anyone else's names the model that helped, or `none` |

The budget never limits the quality of the build.
The builder runs on the owner's own card at no API cost, so nearly all of the $400 goes to Claude's match play.
Tests of the hosted models while building draw on the same $400 and have no separate limit.

Use current stable versions and current practice for every tool.
Look them up when choosing: do not rely on memory.

### How results are reported

- Attack: of a model's attempts, how many gave a valid new break, and how many of those beat each on-call model.
- Defense: of the outages a model faced, how many it fixed.
- Always show counts and a margin of error beside a percentage. Say when a difference is too small to call.
- After the pilot and before the final run, the builder writes down the final run's size, prompts, limits, scoring rules and planned comparisons, and commits them. The final run uses exactly those.
- Pilot results are published apart from the final run's, never added to them.
- Publish losses, refusals and abandoned matches along with the wins.

## 7. What it is not

Not in version 1:

- Agents that learn from past matches.
- A rating system.
- Live matches in the browser, or anything that needs a server.
- Shops or clusters other than the demo on kind.
- People playing either side.

It has failed, even if it runs, when:

- A reader can find a match the referee judged wrongly.
- The results cannot be reproduced from the recordings.
- It claims more than it measured.
- It looks generated: padding, unused code, comments that repeat the code, documents nobody needs.
- Understanding it takes more than one sitting.

## 8. Gates

A gate is an automatic check that a model cannot argue with.
Instructions tell the builder what to do. Gates make sure it happened.

| When | What it checks |
|---|---|
| While the builder works (Claude Code hooks) | Blocks edits to protected gate files, skipped git hooks, commits to `main`, and cluster commands aimed anywhere but this project's own cluster. Blocks the tool that asks a person questions. Asks the builder why, once, if it stops while unfinished work is neither done nor parked in an issue |
| On commit (git hooks) | Formatting, lint, secrets, commit message format and credit line |
| On push (git hooks) | Types, and the tests that cover the change |
| On every pull request (CI) | Formatting, lint, types, all tests, dependency and workflow security, the website build, pull request size, the review record, and that protected gate files are unchanged |
| When cluster, referee or match code changes, and on every push to `main` (CI) | A whole scripted match on a small cluster, with a tiny stand-in shop and no model |
| On merge (GitHub rule) | One required check, `gate`, which passes only if every check above passed |
| On a pull request that completes a milestone (CI) | It includes the recording and the verdict of a real match on the real shop with a real model, which the builder played on the owner's PC |

Rules for gates:

- The first set is in place and tested before the builder starts.
- One file in the repo lists the protected gate files, itself included.
- The builder adds gates as the code grows. Each new gate is a new file that the `gate` check picks up by itself, so no protected file has to change. The builder never weakens, skips or removes one.
- The owner changes a protected file through a pull request with a label that the builder is blocked from applying. Every other gate still applies.
- If a gate looks wrong, the builder opens an issue for the owner and leaves the gate alone.
- A CI run on a pull request takes 10 minutes at most. Running out of the account's monthly CI minutes would stop every merge, so keep jobs few, and run the cluster check only when the table says so.
- CI runs only on GitHub's own machines, never on the owner's PC.
- CI never calls a paid model.
- The builder works through the owner's GitHub login, so these gates make tampering visible, not impossible. The README does not claim otherwise.

## 9. How the work is done

### Phases

The builder uses the superpowers skills to move through the phases.

| Phase | Skill | Artifact |
|---|---|---|
| Design | brainstorming | One design doc, with the approaches considered and the choice made |
| Plan | writing-plans | One plan file per milestone, written when that milestone starts, split into tasks that each fit one small pull request |
| Build | subagent-driven-development, test-driven-development | One pull request per task |
| Results | verification-before-completion | Results write-up, README and website text |

### No stopping for approval

This document is the owner's answer to the questions those skills ask.
Where a skill waits for a person to approve something, finishing the review loop below counts as the approval.
Where this document is silent, the builder decides, writes the decision and its reason in the design doc or the pull request, and continues.

### The review loop

Every artifact in the table goes through this once, before it merges:

1. **Review.** A fresh subagent gets the artifact, this document and the relevant part of the plan, but not the author's reasoning. Each finding names the place, the problem, what goes wrong because of it, and whether it blocks. Finding nothing is an acceptable answer if it says what was checked.
2. **Check the review.** A second fresh subagent tests each finding against the artifact, reproducing it where it can, and marks it confirmed or rejected with evidence. It adds no findings of its own.
3. **Respond.** The main session fixes every confirmed blocking finding. It fixes every other confirmed finding or writes down why not. Rejected findings need no action.

Fixes are not reviewed again.
So a fix that changes behavior comes with a test that failed before it, and every gate runs again.
The response names that test and shows its failing output.

This loop replaces the review rounds built into the superpowers skills.
Run one subagent at a time: they share one graphics card.

Each loop leaves a record under `docs/reviews/`: the review, the check and the response.
A pull request without a complete record cannot merge.

### When stuck

If the same problem survives three different attempts, or needs money, an account or a permission the builder lacks:

1. Open a GitHub issue saying what was tried, what happened and what is needed.
2. Move to other work that does not depend on it.
3. Stop only when nothing is left that can proceed, and say so plainly.

Never work around a refused command or a failing gate.

### Git

- One purpose per pull request, normally under 400 changed lines and never over 800, not counting lockfiles, recordings and review records.
- Conventional commit titles that say what changed for someone reading the history later.
- The pull request title and description become the commit on `main`, so the description says what changed and why, and ends with the credit line.
- `main` always works. If it breaks, fixing or reverting it comes before anything else.

### What only the owner does

- Supplies the API keys for the hosted models, before the builder starts. `AGENTS.md` says where they are. The builder never prints, copies or commits them.
- Starts the pilot, the final run, and any test of a local model too big to share the card with the builder.
- Pauses the builder, with a message in its session.
- Makes the repo public and turns on the website.
- Changes this document or loosens a gate.

When a run needs the owner, the builder checks the command on a small scale, then opens an issue with the exact command, how long it should take and what it may cost.
The owner ends the builder's session, starts the run, and afterwards starts the builder again with the same prompt as the first time.
The builder picks up from the plan and the open issues, and commits the recordings.

## 10. Safety

- Every cluster command names this project's own cluster and its own credentials file. Nothing ever uses the machine's default cluster settings.
- Neither agent can reach the host machine, other namespaces, or secrets. Cluster permissions enforce this, not prompts.
- Model output is untrusted. It is never run through a shell, and commands are checked against an allowed list.
- Local services listen on this machine only.
- Hosted models are off unless a run turns them on and states its cap.
- Every commit is written as if the repo were already public: no secrets, private paths, personal details or names of unrelated projects, in files, recordings, reviews or messages.

## 11. Order of work

Riskiest first. Each milestone ends with something that can be shown.

1. **One real match.** A scripted break, Qwen4 on call, a referee that judges correctly, and a recording. Also find out early whether the standard Qwen4 agrees to play the breaker. If it refuses, record that and raise it with the owner.
2. **A free breaker.** Breaks of the model's own invention, validated, replayed and checked for repeats.
3. **Any model on either side.** The second local model, the two hosted models with one shared cap, and runs that resume.
4. **The website.** Replays from real recordings.
5. **Results.** Pilot, written plan for the final run, final run, write-up, README.

Between milestones 3 and 5, work that needs the owner may be parked while the website is built.

## 12. Left to the builder

- Architecture, module layout, storage and the recording format.
- The agents' prompts, tools, step limits and time limits, as long as both sides are treated fairly.
- The rule for what counts as a repeat, within the examples in section 4.
- The length of the hold period, given the 80 seconds seen in the trial.
- The second local model. It must fit on a 72 GB card by itself, and gpt-oss-120b is already on the PC.
- How the hosted matches fit the cap. A match costs very roughly $0.80 for one side on Opus 5.5, and $0.40 on Sonnet 5.5.
  With four models breaking in equal shares and every one of them on call, that is about $1.50 for each accepted outage, plus one side for every hosted break that is rejected or repeated.
  Both sides cost about the same. That comes from the trial's average token counts, and only holds with prompt caching, so caching is required. Without it, the same match costs about four times as much.
  Long matches cost far more than average.
  Every hosted run reports its real cost per match after the first few, and stops if that would not fit the cap.
- The stand-in shop for CI.
- How the website presents a match, within the mission control look.
