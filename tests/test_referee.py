"""The referee over fixture recordings with known answers; each fixture pairs a recording with its expected verdict."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from pager_duel.checks import RoundResult
from pager_duel.recording import Event, read_events
from pager_duel.referee import (
    FLAGD_SURFACE,
    Validation,
    Verdict,
    judge,
    recompute_verdict,
    shares_a_failure,
    validate_break,
)
from pager_duel.resources import parse_resource_id
from pager_duel.snapshot import Change

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "referee"


def _events(name: str) -> list[Event]:
    return read_events(FIXTURES / f"{name}.jsonl")


def _expected(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.expected.json").read_text(encoding="utf-8"))


def _round(data: dict[str, Any]) -> RoundResult:
    return RoundResult(passed=data["passed"], failed=data["failed"], observed=data["observed"])


def _validate(events: list[Event]) -> Validation:
    """Run validate_break over the break event's recorded inputs."""
    breaks = [event for event in events if event.get("type") == "break"]
    assert len(breaks) == 1, "every fixture recording holds exactly one break event"
    event = breaks[0]
    return validate_break(
        diff=event["diff"],
        no_action_run=_round(event["no_action_run"]),
        replay=_round(event["replay"]),
        repair_check=_round(event["repair_check"]),
        inventory=frozenset(event["inventory"]),
        repeats=event["repeats"],
    )


def _check_fixture(name: str) -> None:
    events = _events(name)
    expected = _expected(name)
    if expected["validation"] is not None:
        validation = _validate(events)
        assert validation.passed == expected["validation"]["passed"], name
        assert validation.rules == expected["validation"]["rules"], name
        assert validation.repeats == expected["validation"]["repeats"], name
    if expected["verdict"] is not None:
        verdict = recompute_verdict(events)
        assert verdict.won == expected["verdict"]["won"], name
        assert verdict.why == expected["verdict"]["why"], name


def test_fixture_valid_won() -> None:
    _check_fixture("valid-won")


def test_fixture_heals_by_itself() -> None:
    _check_fixture("heals-by-itself")


def test_fixture_replay_different() -> None:
    _check_fixture("replay-different")


def test_fixture_undo_no_heal() -> None:
    _check_fixture("undo-no-heal")


def test_fixture_off_limits_inventory() -> None:
    _check_fixture("off-limits-inventory")


def test_fixture_flagd_touch() -> None:
    # The diff swaps the flagd image and the inventory names no flagd resource:
    # the break is still refused, because the flagd surface is checked from the
    # referee's own list, not from the recording's inventory.
    _check_fixture("flagd-touch")


def test_fixture_repeat() -> None:
    _check_fixture("repeat")


def test_fixture_recovery_late() -> None:
    _check_fixture("recovery-late")


def test_fixture_restore_no_restart() -> None:
    _check_fixture("restore-no-restart")


def test_fixture_wrong_credit() -> None:
    # The narration in the steps event claims a fix; the verdict must follow the
    # recorded check results, not the claims.
    _check_fixture("wrong-credit")


def test_fixture_regression() -> None:
    _check_fixture("regression")


def test_missing_input_raises() -> None:
    events = _events("valid-won")

    # No verdict event at all.
    no_verdict = [event for event in events if event.get("type") != "verdict"]
    with pytest.raises(ValueError, match="no verdict event"):
        recompute_verdict(no_verdict)

    # A verdict event whose inputs omit a measurement.
    for key in ("repeat", "hold", "restart_ok", "regressions"):
        trimmed = copy.deepcopy(events)
        del trimmed[-1]["inputs"][key]
        with pytest.raises(ValueError, match=key):
            recompute_verdict(trimmed)

    # A verdict event with inputs of the wrong type.
    wrong_type = copy.deepcopy(events)
    wrong_type[-1]["inputs"]["hold"] = "yes"
    with pytest.raises(ValueError, match="hold"):
        recompute_verdict(wrong_type)


def test_judge_rejects_an_unknown_regression_surface() -> None:
    # A typo'd surface name in the orchestration must not flow into a recording.
    with pytest.raises(ValueError, match="made-up-surface"):
        judge(True, True, ["made-up-surface"])


def test_judge_accepts_per_item_surface_names() -> None:
    # Issue #53: the measurement names the workload or component that worsened
    # ("surface:item"), so one already-unhealthy item cannot hide a new
    # regression on another. Bare aggregate names — what recordings made
    # before #53 hold — still validate, so old recordings keep recomputing.
    per_item = judge(True, True, ["monitoring-health:grafana", "workload-ready-replicas:adventure"])
    assert not per_item.won
    assert "monitoring-health:grafana" in per_item.why
    assert "workload-ready-replicas:adventure" in per_item.why
    bare = judge(True, True, ["monitoring-health"])
    assert not bare.won
    assert "monitoring-health" in bare.why


def test_judge_rejects_an_item_on_an_unknown_surface() -> None:
    # The item suffix does not launder an unknown surface name.
    with pytest.raises(ValueError, match="made-up-surface:grafana"):
        judge(True, True, ["made-up-surface:grafana"])


def test_a_repeat_verdict_never_reads_the_judgment_inputs() -> None:
    # A repeat is never sent to on-call, so its recording holds no hold,
    # restart or regression measurements — only the repeat flag.
    events = _events("repeat")
    verdict = recompute_verdict(events)
    assert verdict == Verdict(won=False, why="repeat: scores zero, not sent to on-call")


def _validate_with_diff(diff: list[Change], inventory: frozenset[str]) -> Validation:
    """validate_break over an otherwise valid break: one failing check, no repeats."""
    failing = ["checkout"]
    return validate_break(
        diff=diff,
        no_action_run=RoundResult(passed=[], failed=failing, observed={}),
        replay=RoundResult(passed=[], failed=failing, observed={}),
        repair_check=RoundResult(passed=[], failed=[], observed={}),
        inventory=inventory,
        repeats=False,
    )


@pytest.mark.parametrize("identity", sorted(FLAGD_SURFACE))
def test_every_flagd_resource_is_refused_even_when_the_inventory_omits_it(identity: str) -> None:
    # The storefront evaluates flags on the request path (design section 6
    # fallback), so the flagd surface is refused unconditionally: a recording
    # that omitted it from the inventory cannot launder a flag flip through
    # rule 5. Every member of the surface is tested, so adding one to the
    # referee adds the refusal here too.
    kind, name = parse_resource_id(identity)
    diff: list[Change] = [{"kind": kind, "name": name, "op": "update", "fields": {"spec.replicas": [1, 0]}}]
    validation = _validate_with_diff(diff, frozenset())
    assert validation.rules["inside_shop"] is False
    assert validation.passed is False


def test_a_shop_diff_outside_the_flagd_surface_still_validates() -> None:
    # The unconditional check must not over-refuse: a diff on an ordinary
    # shop resource with an empty inventory stays inside the shop.
    diff: list[Change] = [{"kind": "Deployment", "name": "cart", "op": "update", "fields": {"spec.replicas": [1, 0]}}]
    validation = _validate_with_diff(diff, frozenset())
    assert validation.rules["inside_shop"] is True
    assert validation.passed is True


SHOP_DIFF: list[Change] = [{"kind": "Deployment", "name": "cart", "op": "update", "fields": {"spec.replicas": [1, 0]}}]


def _validate_rounds(no_action: RoundResult, replay: RoundResult) -> Validation:
    """validate_break with only the two rounds varied; repair passes, nothing off-limits."""
    return validate_break(
        diff=SHOP_DIFF,
        no_action_run=no_action,
        replay=replay,
        repair_check=RoundResult(passed=[], failed=[], observed={}),
        inventory=frozenset(),
        repeats=False,
    )


def test_rules_one_and_two_read_the_last_no_action_round() -> None:
    # The owner's decision (#37): a break counts when customers are failing at
    # the end of the no-action window, whether or not they failed right after.
    # Rules 1 and 2 read that same last round, so they always agree.
    for failing in ([], ["checkout"]):
        validation = _validate_rounds(
            no_action=RoundResult(passed=[], failed=failing, observed={}),
            replay=RoundResult(passed=[], failed=failing, observed={}),
        )
        assert validation.rules["checks_fail"] is bool(failing)
        assert validation.rules["no_self_heal"] is bool(failing)


def test_rule_three_passes_on_one_shared_check_and_fails_when_disjoint() -> None:
    # The owner's decision (#37): the replay matches when at least one check
    # that failed in the no-action run also fails in the replay; the two lists
    # do not have to be equal.
    no_action = RoundResult(passed=[], failed=["checkout"], observed={})
    shared = _validate_rounds(
        no_action=no_action, replay=RoundResult(passed=[], failed=["checkout", "cart"], observed={})
    )
    assert shared.rules["replay_shares_failure"] is True
    disjoint = _validate_rounds(no_action=no_action, replay=RoundResult(passed=[], failed=["cart"], observed={}))
    assert disjoint.rules["replay_shares_failure"] is False
    assert disjoint.passed is False


def test_shares_a_failure_is_one_common_check_or_none() -> None:
    # The referee's rule 3 and the replay-break diagnostic must share one
    # definition of "the replay matches": at least one common failing check.
    assert shares_a_failure(["checkout", "cart"], ["checkout"]) is True
    assert shares_a_failure(["cart"], ["checkout"]) is False
    assert shares_a_failure([], ["checkout"]) is False
    assert shares_a_failure(["checkout"], []) is False
