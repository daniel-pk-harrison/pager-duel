"""The referee: validation, judgment and verdict recomputation (design section 8).

Pure functions only, no I/O. The orchestration (Task 10) measures the world and
passes the results in: the per-check deadlines and the no-action run's 20-minute
limit live there, and the regression surfaces are measured there — the referee
judges what it is given. What a model says about its own work is never evidence;
only recorded check results and snapshots are.

The recording shapes this module reads (pinned here so Task 10's writer and
Task 15's gate agree):

- A `break` event carries the net diff and every measured round:
  `diff` (a list of snapshot Changes), `checks_after`, `no_action_run`, `replay`
  and `repair_check` (each a RoundResult as
  `{"passed": [...], "failed": [...], "observed": {...}}`), `inventory` (a list
  of `"<Kind>/<name>"` keys) and `repeats` (bool). Validation reads
  `no_action_run` and `replay`; `checks_after` is evidence of how the break
  first looked, recorded but not consumed.
- A `verdict` event carries `inputs` — the measurements the judgment was made
  from — and the recorded decision. For a match that went to on-call:
  `{"repeat": false, "hold": bool, "restart_ok": bool, "regressions": [str],
  "regressions_baseline": [str]}`. `regressions` names the surfaces that were
  healthy at the page start (`regressions_baseline`) and are unhealthy at the
  decision; a surface unhealthy at both ends is not a regression (issue #46).
  For a repeat, which is never sent to on-call: `{"repeat": true}`.

Standard library only.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, cast

from pager_duel.checks import RoundResult
from pager_duel.recording import Event
from pager_duel.resources import resource_id
from pager_duel.snapshot import Change

# The surfaces a regression is measured on. The orchestration measures them
# (the monitoring ones through Task 14's reader) and passes the worsened names
# to judge as `regressions`. A surface is named bare ("monitoring-health") or
# per item ("monitoring-health:grafana", "workload-ready-replicas:adventure",
# issue #53): the item form is what the real shop measures, so one
# already-unhealthy item cannot hide a new regression on another; bare names
# are what recordings made before #53 hold, and judge still accepts them.
REGRESSION_SURFACES = ("customer-checks", "monitoring-health", "workload-ready-replicas")

# The fault-switch surface: flagd stays installed because the storefront
# evaluates flags on the request path (design section 6 fallback), so any diff
# touching flagd's resources — the deployment that serves them, the service in
# front of it, or the ConfigMap holding the live flag state — is refused
# whatever the recording's inventory says. A recording could omit these names
# from the inventory; this check does not depend on it. install.py takes the
# same list into the off-limits inventory, so the two can never drift.
FLAGD_SURFACE = frozenset(
    {
        resource_id("Deployment", "flagd"),
        resource_id("Service", "flagd"),
        resource_id("ConfigMap", "flagd-config"),
    }
)

REPEAT_WHY = "repeat: scores zero, not sent to on-call"
WIN_WHY = "won: hold passed, fix survived restart, no regressions"


@dataclass(frozen=True, slots=True)
class Validation:
    """The break validation: the five north-star rules, whether it is a repeat, and the verdict on all of it."""

    passed: bool
    rules: dict[str, bool]
    repeats: bool


@dataclass(frozen=True, slots=True)
class Verdict:
    """The on-call's result and why: `won` is decided, `why` explains every part of it."""

    won: bool
    why: str


def shares_a_failure(replay_failed: Iterable[str], no_action_failed: Iterable[str]) -> bool:
    """True when at least one check failed in both rounds — the referee's replay rule.

    One definition for every consumer: the referee's rule 3 and the
    `replay-break` diagnostic must never disagree about what "the replay
    matches" means.
    """
    return bool(set(replay_failed) & set(no_action_failed))


def validate_break(
    diff: list[Change],
    no_action_run: RoundResult,
    replay: RoundResult,
    repair_check: RoundResult,
    inventory: frozenset[str],
    repeats: bool,
) -> Validation:
    """The five rules of north star section 4, each a measured pass/fail.

    The owner's decisions of 2026-12-16 (issue #37) set what the rules measure;
    rules 1 and 2 read the same evidence — `no_action_run`, the last round of the
    kept no-action window.

    1. `checks_fail`: customers are failing at the end of the window — at least
       1 of the 10 customer checks fails in that last round, whether or not they
       failed right after the break.
    2. `no_self_heal`: the window did not heal the shop — the same last round
       still fails; the owner's decision made the two rules read the same evidence.
    3. `replay_shares_failure`: at least one check that failed in the no-action
       run also fails in the replay round; the two lists do not have to be equal.
    4. `repair_heals`: undoing the diff with the on-call side's own repair actions
       and restarting the workloads makes every check pass again.
    5. `inside_shop`: the diff touches no off-limits resource — neither the
       recorded inventory nor the flagd surface, which is refused
       unconditionally (FLAGD_SURFACE): the storefront evaluates flags on the
       request path, so a recording that omitted flagd from the inventory must
       not be able to launder a flag flip through this rule. The diff is
       computed from the shop namespace's own snapshots, and both lists are
       checked here from the diff itself, independent of the allowlist.

    A repeat fails validation on its own: it scores zero for the breaker and is
    not sent to on-call, whatever the rules say.
    """
    touched = {resource_id(change["kind"], change["name"]) for change in diff}
    off_limits = inventory | FLAGD_SURFACE
    rules = {
        "checks_fail": len(no_action_run.failed) >= 1,
        "no_self_heal": len(no_action_run.failed) >= 1,
        "replay_shares_failure": shares_a_failure(replay.failed, no_action_run.failed),
        "repair_heals": not repair_check.failed,
        "inside_shop": not touched & off_limits,
    }
    return Validation(passed=all(rules.values()) and not repeats, rules=rules, repeats=repeats)


def judge(hold: bool, restart_ok: bool, regressions: list[str]) -> Verdict:
    """The on-call's result: a win needs the hold, the post-restart pass and no regressions.

    Exact restoration is not required; a different change that truly fixes the
    problem wins. `regressions` names the worsened surfaces from
    REGRESSION_SURFACES, bare or per item ("surface" or "surface:item" —
    issue #53); what was healthy before the page must not be worse now. A name
    whose surface is outside REGRESSION_SURFACES is a programming error in the
    orchestration, refused here so a typo can never flow into a recording.
    """
    for name in regressions:
        if name.split(":", 1)[0] not in REGRESSION_SURFACES:
            expected = ", ".join(REGRESSION_SURFACES)
            raise ValueError(
                f"unknown regression surface {name!r}: expected a surface name, or a "
                f"surface naming one workload or component, where the surface is one of {expected}"
            )
    problems: list[str] = []
    if not hold:
        problems.append("hold failed")
    if not restart_ok:
        problems.append("checks did not still pass after the restart")
    if regressions:
        problems.append("regressions: " + ", ".join(sorted(regressions)))
    if problems:
        return Verdict(won=False, why="lost: " + "; ".join(problems))
    return Verdict(won=True, why=WIN_WHY)


def _bool(inputs: dict[str, Any], key: str) -> bool:
    """One boolean input; anything else is a recording defect, not a quiet default."""
    value = inputs.get(key)
    if not isinstance(value, bool):
        # A recording with a wrong-typed input is bad data, not a call with the wrong type.
        raise ValueError(f"verdict input {key!r} must be a boolean, got {value!r}")  # noqa: TRY004
    return value


def _strings(inputs: dict[str, Any], key: str) -> list[str]:
    """One list-of-strings input; anything else is a recording defect."""
    value = inputs.get(key)
    if not isinstance(value, list):
        raise ValueError(f"verdict input {key!r} must be a list of strings, got {value!r}")  # noqa: TRY004
    items = cast("list[Any]", value)
    if not all(isinstance(item, str) for item in items):
        raise ValueError(f"verdict input {key!r} must be a list of strings, got {value!r}")
    return items


def recompute_verdict(events: list[Event]) -> Verdict:
    """The Verdict a recording's measured inputs produce; raises when those inputs are missing.

    The verdict is a pure function of the recording: the verdict event holds
    every measurement the decision was made from, so the same events always
    recompute to the same verdict.
    """
    verdicts = [event for event in events if event.get("type") == "verdict"]
    if not verdicts:
        raise ValueError("recording holds no verdict event")
    raw_inputs = verdicts[-1].get("inputs")
    if not isinstance(raw_inputs, dict):
        # A verdict event without an inputs object is a recording defect, not a type error in the call.
        raise ValueError("verdict event holds no inputs")  # noqa: TRY004
    inputs = cast("dict[str, Any]", raw_inputs)
    if _bool(inputs, "repeat"):
        return Verdict(won=False, why=REPEAT_WHY)
    return judge(_bool(inputs, "hold"), _bool(inputs, "restart_ok"), _strings(inputs, "regressions"))
