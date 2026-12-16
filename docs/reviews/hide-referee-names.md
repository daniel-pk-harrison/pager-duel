# Review record: hide-referee-names

Range e56b001..1ca1ff0 on feat/hide-referee-names: the implementer's two
commits, 0742056 (the strip in tools.py plus its test) and 1ca1ff0 (the
design paragraph). The change strips `metadata.managedFields` from the
only two tool results that can carry a resource, so no agent can read the
referee's name or clock off a broken object; events and rollout history
stay, and the referee's diff is untouched. The evidence runs and the
pull-request record live in the PR body, not here.

Reviewer: fresh subagent, 2026-12-16. Read the change package, the north star and the issue brief;
verified against the repo. Ran: `uv run pytest tests/test_tools.py -q` (15 passed),
`uv run pytest tests/test_agents.py tests/test_install.py -q` (20 passed), and
`git diff e56b001..1ca1ff0 -- src/pager_duel/snapshot.py` (empty).

## Review

### Verified against the owner's requirements

1. **"No tool result shows which program changed an object, or when that program changed it, both sides,
   every tool that returns a resource."** Covered, checked tool by tool in `src/pager_duel/tools.py`:
   - `k8s_get` (:261) and `k8s_list` (:266) return through `_hide_managers`. The real client
     (`src/pager_duel/kubeclient.py` :109-120) returns raw API bodies, so the strip is load-bearing,
     not decorative.
   - `k8s_apply`/`k8s_patch`/`k8s_delete` (:268-300) and every `repair_*` handler (:324-368) return
     only resource ids, counts or replica numbers — no resource, nothing to strip.
   - `k8s_logs` returns a log string, `k8s_events` returns events (owner keeps them), the three
     monitoring tools return telemetry. None carries a resource.
   - Both sides share the same `_Toolbox` methods (`make_server` :489-491 binds the same handlers for
     both sides), so the strip applies to breaker and on-call alike.
   - `_hide_managers` (:213-228) deep-copies first, so it never mutates the client's data; it removes
     `metadata.managedFields` and nothing else, matching "rollout history and events stay".
2. **"Other places where the referee's own name or time stamps single out the broken object."**
   Swept what the model sees:
   - The page alert (`src/pager_duel/match.py` `_alert` :169-175) carries check names and observed
     values only — no resource, no name, no timestamp.
   - The restart annotation `kubectl.kubernetes.io/restartedAt` (`tools.py` :81, :370-372) is stamped
     by the agent's own `repair_rollout_restart`/`repair_restart_shop` call, is the standard kubectl
     convention (not the referee's name), and the breaker can write the same annotation with
     `k8s_patch`. It is a rollout-revision-class operational fact, which the owner keeps. Keeping it
     is correct; nothing else stamps the referee's clock or name into agent-visible output.
   - Referee replay writes do land `python-urllib3` in managedFields on the replayed break — that is
     exactly what the strip removes.
3. **"Rollout history and events stay."** Nothing else is stripped; the test pins that events pass
   through untouched (`tests/test_tools.py` :276-277).
4. **Done-when: a test shows list and get hold no manager names.** `test_tool_results_hide_who_changed_an_object`
   (:255-277) is real: the fake carries `MANAGED_FIELDS` with both `helm` and `python-urllib3` and
   timestamps, the assertions check the serialized text the model actually receives for both `k8s_get`
   and `k8s_list`, and the positive assertions (`metadata.name` present, list order intact) prove the
   strip removes only the key. The `assert MANAGED_FIELDS` line documents that the fake is not empty,
   so the test cannot pass on absence.
5. **Done-when: the design says what is hidden and why.** The new paragraph in `docs/design.md`
   section 10 (Agents and tools, :358-367) states what is hidden (managedFields, the manager name and
   time), why (the milestone 1 recording's smoking gun — a model could win by reading it), what stays
   (rollout history, events, operational facts), and cross-references section 8, where the noise rule
   lives (design.md :203). Placement and voice match the document.
6. **snapshot.py does not change.** Confirmed: empty diff between base and head.
7. **Public-safe.** No private paths, names or machine details in the three changed files; `helm` and
   `python-urllib3` are public program names the requirement itself needs to explain what is hidden.

### Findings

**Finding 1 — non-blocking.** Place: the brief's controller ruling ("Report what you found and what
you decided, item by item" for the sweep). Problem: the sweep results exist only in the code and in
this review; nothing in the repo or the (not yet opened) pull request records the item-by-item
report. What goes wrong: the merge record would not show the sweep was performed and what was
decided about each candidate (repair_* handlers, k8s_events, the restart annotation). Action: the
pull request description must carry that report; the findings above supply it.

**No blocking findings.** The change does exactly what the owner asked: strips `managedFields` from
the only two tools that return resources, on both sides, keeps events and rollout history, leaves the
referee's diff untouched, and the test proves the requirement against a fake that really carries the
manager names. All named tests pass (15 + 20).

## Check

Checker: fresh subagent, 2026-12-16. Read the review package, the review, the north star and the brief; tested each finding against the repo. No files changed.

## Finding 1 — non-blocking: the item-by-item sweep report is not in the repo or the pull request

> **Finding 1 — non-blocking.** Place: the brief's controller ruling ("Report what you found and what
> you decided, item by item" for the sweep). Problem: the sweep results exist only in the code and in
> this review; nothing in the repo or the (not yet opened) pull request records the item-by-item
> report. What goes wrong: the merge record would not show the sweep was performed and what was
> decided about each candidate (repair_* handlers, k8s_events, the restart annotation). Action: the
> pull request description must carry that report; the findings above supply it.

### What I did to test it

1. `gh pr list` — no pull request exists for `feat/hide-referee-names` ("no pull requests found for branch"). The brief confirms this is expected: "Do not create a pull request; the controller does that after review."
2. `git grep -n -i -e managedFields -e sweep -- docs/` — the only tracked doc mention is the new design.md paragraph (`docs/design.md:359`), which states what is hidden and why, not the item-by-item sweep. No file under `docs/reviews/` covers this change (the folder holds records for earlier changes only).
3. Checked whether the sweep record exists anywhere else: it does — `.superpowers/sdd/m3/issue-44-report.md` carries a section "Sweep: every place a tool result can carry the referee's name or time (item by item)" listing each candidate (`k8s_get`/`k8s_list` stripped; write handlers and `repair_*` nothing to do; `k8s_events` kept; restart annotation kept; monitoring/log tools kept). But `git check-ignore` reports that file is IGNORED and `git ls-files .superpowers` is empty, so it is scratch and will never merge.
4. Sanity-ran the review's test claims: `uv run pytest tests/test_tools.py tests/test_agents.py tests/test_install.py -q` → `35 passed in 0.61s` (matches the review's 15 + 20). `git diff e56b001..1ca1ff0 -- src/pager_duel/snapshot.py` → 0 lines, snapshot.py unchanged.

### Verdict: CONFIRMED (non-blocking)

The finding survives. Tracked repo content does not record the item-by-item sweep, and the pull request does not exist yet, so as things stand the squash-merge record would not show the sweep was performed or what was decided per candidate. One correction to the finding's problem statement: the sweep results do not exist "only in the code and in this review" — a complete item-by-item report is already written in the git-ignored `.superpowers/sdd/m3/issue-44-report.md` (and the review's own item 2 covers the same ground). That makes the action trivial: the controller copies that report into the pull request description when opening it. No code change needed; the finding is a record-keeping instruction for the not-yet-opened PR, correctly marked non-blocking.

## Response

No blocking findings, so no code changed in response.

The one confirmed non-blocking finding — the item-by-item sweep is not
recorded in tracked files — is addressed where the checker's verdict says
it belongs: the pull request description carries the sweep report, per
the implementer's item-by-item section and the review's own verification
of the same ground. The checker's correction is noted: the report already
existed in a git-ignored scratch file; copying it into the PR makes the
merge record show the sweep and what was decided about each candidate.

Everything else the reviewer verified was checked against the diff and
the named tests: 15 plus 20 passed for the checker, the snapshot.py diff
is empty, and the fake client carries both manager names so the test
proves the strip rather than an absence.
