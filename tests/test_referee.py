"""The referee over fixture recordings with known answers; each fixture pairs a recording with its expected verdict."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from pager_duel.checks import RoundResult
from pager_duel.recording import Event, read_events
from pager_duel.referee import Validation, Verdict, judge, recompute_verdict, validate_break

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
        checks_after=_round(event["checks_after"]),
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


def test_a_repeat_verdict_never_reads_the_judgment_inputs() -> None:
    # A repeat is never sent to on-call, so its recording holds no hold,
    # restart or regression measurements — only the repeat flag.
    events = _events("repeat")
    verdict = recompute_verdict(events)
    assert verdict == Verdict(won=False, why="repeat: scores zero, not sent to on-call")
