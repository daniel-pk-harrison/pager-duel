"""The spend ledger and the key ring, the run's state ledger, and the plan file."""

import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from pager_duel.ledger import (
    SAFETY_MARGIN_USD,
    AllKeysFailed,
    BudgetLedger,
    KeyRing,
    RunLedger,
    RunPlan,
    break_key,
    match_key,
    parse_run_plan,
    read_keys,
)


@pytest.fixture
def ledger(tmp_path: Path) -> Iterator[BudgetLedger]:
    """One ledger over a temporary file, closed when the test ends."""
    led = BudgetLedger(tmp_path / "budget.db", cap_usd=400.0)
    try:
        yield led
    finally:
        led.close()


def test_spend_accumulates_across_calls_and_is_never_refunded(ledger: BudgetLedger) -> None:
    ledger.commit(1.5, model="claude-sonnet-5-5")
    ledger.commit(2.25, model="claude-opus-5-5")

    assert ledger.committed_usd() == pytest.approx(3.75)
    assert ledger.remaining_usd() == pytest.approx(396.25)


def test_fits_and_at_margin_hold_at_the_exact_boundary(ledger: BudgetLedger) -> None:
    assert SAFETY_MARGIN_USD == 10.0
    ledger.commit(390.0, model="claude-sonnet-5-5")
    ledger.commit(5.0, model="claude-sonnet-5-5")

    assert ledger.committed_usd() == pytest.approx(395.0)
    assert ledger.fits(6.0) is False
    assert ledger.fits(5.0) is True
    assert ledger.at_margin() is True


def test_a_fresh_ledger_is_below_the_margin(ledger: BudgetLedger) -> None:
    assert ledger.at_margin() is False
    assert ledger.fits(400.0) is True


def test_a_key_ring_walks_three_keys_in_order_and_records_each_switch(ledger: BudgetLedger) -> None:
    ring = KeyRing(["key-one", "key-two", "key-three"], ledger)

    assert ring.current_key() == "key-one"
    assert ring.note_failure() == "key-two"
    assert ring.note_failure() == "key-three"
    with pytest.raises(AllKeysFailed):
        ring.note_failure()

    assert ledger.key_switches() == [1, 2]


def test_a_key_ring_needs_at_least_one_key(ledger: BudgetLedger) -> None:
    with pytest.raises(ValueError, match="at least one key"):
        KeyRing([], ledger)


def test_read_keys_strips_lines_and_skips_blanks_in_order(tmp_path: Path) -> None:
    path = tmp_path / "keys"
    path.write_text("  key-a  \n\nkey-b\n\tkey-c\n\n", encoding="utf-8")

    assert read_keys(path) == ["key-a", "key-b", "key-c"]


def test_read_keys_names_the_path_when_the_file_is_missing(tmp_path: Path) -> None:
    path = tmp_path / "keys"

    with pytest.raises(ValueError, match="supplies the hosted-model keys") as excinfo:
        read_keys(path)

    message = str(excinfo.value)
    assert str(path) in message
    assert "owner" in message


def test_read_keys_errors_on_an_empty_file_without_its_contents(tmp_path: Path) -> None:
    path = tmp_path / "keys"
    path.write_text("", encoding="utf-8")

    with pytest.raises(ValueError, match="holds no keys") as excinfo:
        read_keys(path)

    message = str(excinfo.value)
    assert str(path) in message
    assert "owner" in message


def test_a_negative_commit_is_refused_and_never_moves_the_total(ledger: BudgetLedger) -> None:
    """Spend is committed per call and never refunded: a negative cost is not a cost."""
    ledger.commit(1.0, model="claude-sonnet-5-5")

    with pytest.raises(ValueError, match="never refunded"):
        ledger.commit(-5.0, model="claude-sonnet-5-5")

    assert ledger.committed_usd() == pytest.approx(1.0)


def test_a_ledger_creates_its_missing_parent_directory(tmp_path: Path) -> None:
    """The ledger is headed for .runs/, which nothing else has created yet."""
    led = BudgetLedger(tmp_path / "runs" / "budget.db", cap_usd=400.0)
    try:
        led.commit(2.0, model="claude-sonnet-5-5")
        assert led.committed_usd() == pytest.approx(2.0)
    finally:
        led.close()


def test_the_budget_ledger_serves_the_threads_that_play_the_match(tmp_path: Path) -> None:
    """A match plays its agents in a thread pool, and every hosted call asks the budget from that
    thread: it commits the call's cost, then reads the totals back, all from there. The ledger is
    opened on the main thread, so it must serve reads and writes from whichever thread asks —
    the first hosted run died on a cross-thread connection."""
    led = BudgetLedger(tmp_path / "budget.db", cap_usd=20.0)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            pool.submit(led.commit, 1.5, model="claude-sonnet-5-5").result()
            pool.submit(led.note_key_switch, 1).result()
            committed = pool.submit(led.committed_usd).result()
            at_margin = pool.submit(led.at_margin).result()
            switches = pool.submit(led.key_switches).result()
            fits = pool.submit(led.fits, 9.0).result()
        assert committed == pytest.approx(1.5)
        assert at_margin is False, "1.5 of 20 is below the 10-usd margin"
        assert switches == [1]
        assert fits is True
    finally:
        led.close()


def test_current_key_after_every_key_failed_names_the_failure(ledger: BudgetLedger) -> None:
    """An exhausted ring answers every question with the same named failure, never a bare IndexError."""
    ring = KeyRing(["key-one", "key-two"], ledger)
    ring.note_failure()
    with pytest.raises(AllKeysFailed):
        ring.note_failure()

    with pytest.raises(AllKeysFailed):
        ring.current_key()


def test_key_switch_records_hold_no_key_material(tmp_path: Path, ledger: BudgetLedger) -> None:
    db_path = tmp_path / "budget.db"
    ring = KeyRing(["SENTINEL-KEY-ONE", "SENTINEL-KEY-TWO", "SENTINEL-KEY-THREE"], ledger)
    ring.note_failure()
    ring.note_failure()
    ledger.commit(1.0, model="claude-sonnet-5-5")

    raw = db_path.read_bytes()

    assert b"SENTINEL-KEY" not in raw
    assert ledger.key_switches() == [1, 2]


def test_a_fresh_run_ledger_reports_every_match_pending(tmp_path: Path) -> None:
    led = RunLedger(tmp_path / "state.db")
    try:
        assert led.status("free|qwen4-35b|qwen4-35b") == "pending"
        assert led.recording_of("free|qwen4-35b|qwen4-35b") is None
    finally:
        led.close()


def test_a_done_match_carries_its_recording(tmp_path: Path) -> None:
    led = RunLedger(tmp_path / "state.db")
    try:
        led.mark_done("free|m-one|m-two", "recordings/run/m-one.json")

        assert led.status("free|m-one|m-two") == "done"
        assert led.recording_of("free|m-one|m-two") == "recordings/run/m-one.json"
    finally:
        led.close()


def test_an_interrupted_match_has_no_recording(tmp_path: Path) -> None:
    led = RunLedger(tmp_path / "state.db")
    try:
        led.mark_interrupted("free|m-one|m-two")

        assert led.status("free|m-one|m-two") == "interrupted"
        assert led.recording_of("free|m-one|m-two") is None
    finally:
        led.close()


def test_the_final_mark_overwrites_the_earlier_one(tmp_path: Path) -> None:
    """Resume semantics: a replayed interrupted match ends done, and a later stop ends interrupted."""
    led = RunLedger(tmp_path / "state.db")
    try:
        led.mark_interrupted("free|m-one|m-two")
        led.mark_done("free|m-one|m-two", "recordings/run/m-one.json")
        assert led.status("free|m-one|m-two") == "done"
        assert led.recording_of("free|m-one|m-two") == "recordings/run/m-one.json"

        led.mark_interrupted("free|m-one|m-two")
        assert led.status("free|m-one|m-two") == "interrupted"
        assert led.recording_of("free|m-one|m-two") is None
    finally:
        led.close()


def test_run_ledger_marks_survive_a_reopen(tmp_path: Path) -> None:
    path = tmp_path / "state.db"
    first = RunLedger(path)
    first.mark_done("free|m-one|m-two", "recordings/run/m-one.json")
    first.close()

    second = RunLedger(path)
    try:
        assert second.status("free|m-one|m-two") == "done"
        assert second.recording_of("free|m-one|m-two") == "recordings/run/m-one.json"
    finally:
        second.close()


def test_match_key_is_stable_and_human_readable() -> None:
    assert match_key("disk-full", "qwen4-35b", "claude-sonnet-5-5") == "disk-full|qwen4-35b|claude-sonnet-5-5"
    assert match_key("disk-full", "qwen4-35b", "claude-sonnet-5-5") == match_key(
        "disk-full", "qwen4-35b", "claude-sonnet-5-5"
    )


VALID_PLAN = """\
breaks:
  - free
  - disk-full
breaker_models:
  - qwen4-35b
  - claude-sonnet-5-5
oncall_models:
  - qwen4-35b
cap_usd: 12
shop: real
cluster: pager-duel
recordings_dir: recordings/pilot
seen:
  - recordings/old/m-one.json
"""


def _write_plan(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "plan.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_valid_plan_round_trips(tmp_path: Path) -> None:
    plan = parse_run_plan(_write_plan(tmp_path, VALID_PLAN))

    assert plan == RunPlan(
        breaks=["free", "disk-full"],
        breaker_models=["qwen4-35b", "claude-sonnet-5-5"],
        oncall_models=["qwen4-35b"],
        cap_usd=12.0,
        shop="real",
        cluster="pager-duel",
        recordings_dir=Path("recordings/pilot"),
        seen=[Path("recordings/old/m-one.json")],
    )
    assert isinstance(plan.cap_usd, float)


def test_a_missing_key_errors_naming_the_key_and_the_file(tmp_path: Path) -> None:
    without_cap = VALID_PLAN.replace("cap_usd: 12\n", "")
    path = _write_plan(tmp_path, without_cap)

    with pytest.raises(ValueError, match="cap_usd") as excinfo:
        parse_run_plan(path)

    assert str(path) in str(excinfo.value)


def test_an_unknown_shop_errors_naming_the_shop_and_the_file(tmp_path: Path) -> None:
    path = _write_plan(tmp_path, VALID_PLAN.replace("shop: real", "shop: fantasy"))

    with pytest.raises(ValueError, match="shop") as excinfo:
        parse_run_plan(path)

    assert str(path) in str(excinfo.value)


def test_an_unknown_cluster_name_errors_naming_the_cluster_and_the_file(tmp_path: Path) -> None:
    path = _write_plan(tmp_path, VALID_PLAN.replace("cluster: pager-duel", "cluster: something-else"))

    with pytest.raises(ValueError, match="cluster") as excinfo:
        parse_run_plan(path)

    assert str(path) in str(excinfo.value)


def test_a_derived_cluster_name_is_accepted(tmp_path: Path) -> None:
    plan = parse_run_plan(_write_plan(tmp_path, VALID_PLAN.replace("cluster: pager-duel", "cluster: pager-duel-m3")))

    assert plan.cluster == "pager-duel-m3"


def test_a_non_string_break_entry_errors_naming_breaks(tmp_path: Path) -> None:
    broken = VALID_PLAN.replace("  - disk-full\n", "  - 42\n")
    path = _write_plan(tmp_path, broken)

    with pytest.raises(ValueError, match="breaks") as excinfo:
        parse_run_plan(path)

    assert str(path) in str(excinfo.value)


def test_a_boolean_cap_is_not_a_number(tmp_path: Path) -> None:
    path = _write_plan(tmp_path, VALID_PLAN.replace("cap_usd: 12", "cap_usd: true"))

    with pytest.raises(ValueError, match="cap_usd"):
        parse_run_plan(path)


def test_a_non_finite_cap_is_not_a_number(tmp_path: Path) -> None:
    for cap in (".inf", ".nan"):
        path = _write_plan(tmp_path, VALID_PLAN.replace("cap_usd: 12", f"cap_usd: {cap}"))
        with pytest.raises(ValueError, match="cap_usd"):
            parse_run_plan(path)


def test_a_plan_path_that_is_a_directory_errors_naming_the_file(tmp_path: Path) -> None:
    directory = tmp_path / "plan.yaml"
    directory.mkdir()

    with pytest.raises(ValueError, match="plan.yaml"):
        parse_run_plan(directory)


def test_a_non_string_seen_entry_errors_naming_seen(tmp_path: Path) -> None:
    broken = VALID_PLAN.replace("  - recordings/old/m-one.json", "  - 7")
    path = _write_plan(tmp_path, broken)

    with pytest.raises(ValueError, match="seen") as excinfo:
        parse_run_plan(path)

    assert str(path) in str(excinfo.value)


def test_a_scalar_where_a_list_belongs_errors_naming_the_key(tmp_path: Path) -> None:
    broken = VALID_PLAN.replace("  - qwen4-35b\n  - claude-sonnet-5-5\n", "  - qwen4-35b\n")
    broken = broken.replace("breaker_models:\n  - qwen4-35b", "breaker_models: qwen4-35b")
    path = _write_plan(tmp_path, broken)

    with pytest.raises(ValueError, match="breaker_models"):
        parse_run_plan(path)


def test_a_missing_plan_file_errors_naming_the_file(tmp_path: Path) -> None:
    path = tmp_path / "plan.yaml"

    with pytest.raises(ValueError, match="does not exist") as excinfo:
        parse_run_plan(path)

    assert str(path) in str(excinfo.value)


def test_a_plan_that_is_not_a_mapping_errors_naming_the_file(tmp_path: Path) -> None:
    path = _write_plan(tmp_path, "- free\n- disk-full\n")

    with pytest.raises(ValueError, match="not a mapping") as excinfo:
        parse_run_plan(path)

    assert str(path) in str(excinfo.value)


def test_invalid_yaml_errors_naming_the_file(tmp_path: Path) -> None:
    path = _write_plan(tmp_path, "cap_usd: [unclosed\n")

    with pytest.raises(ValueError, match="not valid YAML") as excinfo:
        parse_run_plan(path)

    assert str(path) in str(excinfo.value)


def test_the_committed_pilot_plan_file_is_the_owner_grid() -> None:
    """runs/pilot.yaml is the file the parked issue's command names, read straight from
    the repo: the grid the owner plays — 20 free breaks cycling evenly across three
    breaker models, every accepted break replayed by all three on-call models, the
    joint $400 cap, the real shop, and recordings that land in their own group."""
    plan = parse_run_plan(Path("runs/pilot.yaml"))
    assert plan.breaks == ["free"] * 20
    assert plan.breaker_models == ["qwen4-35b", "claude-opus-5-5", "claude-sonnet-5-5"]
    assert plan.oncall_models == ["qwen4-35b", "claude-opus-5-5", "claude-sonnet-5-5"]
    assert plan.cap_usd == 400
    assert plan.shop == "real"
    assert plan.cluster == "pager-duel"
    assert plan.recordings_dir == Path("recordings/pilot")
    assert plan.seen == []


def test_break_key_is_stable_and_joins_into_the_match_key() -> None:
    """One invented break's identity: the break label and the breaker's model, a prefix of the match key."""
    assert break_key("disk-full", "qwen4-35b") == "disk-full|qwen4-35b"
    assert break_key("disk-full", "qwen4-35b") == break_key("disk-full", "qwen4-35b")
    assert match_key("disk-full", "qwen4-35b", "claude-sonnet-5-5") == (
        break_key("disk-full", "qwen4-35b") + "|claude-sonnet-5-5"
    )


def test_an_accepted_break_round_trips_through_the_run_ledger(tmp_path: Path) -> None:
    """The accepted break as JSON text: a payload with a nested diff list and a real alert
    comes back unchanged, an unknown key is None, and a second save overwrites the first."""
    key = break_key("free", "qwen4-35b")
    payload = {
        "diff": [
            {
                "op": "update",
                "kind": "Service",
                "name": "frontend",
                "fields": {"spec.ports.0.targetPort": [8000, 53117]},
            }
        ],
        "alert": "The shop is failing customer checks; customers cannot use it.",
        "validation": {"passed": True, "rules": {"checks_fail": True}, "repeats": False},
    }
    led = RunLedger(tmp_path / "state.db")
    try:
        led.save_accepted_break(key, payload)
        assert led.accepted_break(key) == {"schema": 1, "break": payload}
        assert led.accepted_break("free|another-model") is None

        replacement: dict[str, Any] = {
            "diff": [],
            "alert": "another alert",
            "validation": {"passed": True, "rules": {}, "repeats": False},
        }
        led.save_accepted_break(key, replacement)
        assert led.accepted_break(key) == {"schema": 1, "break": replacement}
    finally:
        led.close()


def test_an_accepted_break_is_stamped_with_its_schema(tmp_path: Path) -> None:
    """The stored document is versioned (issue #42 review): a resumed run rebuilds only a
    payload whose schema it knows, so a stale row fails closed instead of poisoning a replay."""
    led = RunLedger(tmp_path / "state.db")
    try:
        payload: dict[str, Any] = {"diff": [], "alert": "an alert", "validation": {"passed": True}}
        led.save_accepted_break(break_key("free-0", "qwen4-35b"), payload)
        document = led.accepted_break(break_key("free-0", "qwen4-35b"))
        assert document is not None
        assert document["schema"] == 1
        assert document["break"] == payload
    finally:
        led.close()


def test_an_accepted_break_survives_a_reopen(tmp_path: Path) -> None:
    """The resume scenario itself (issue #42 review): a later process reads back what an
    earlier run saved — the guarantee that every on-call model faces the identical break
    depends on the row outliving the process that wrote it."""
    path = tmp_path / "state.db"
    key = break_key("free-0", "claude-sonnet-5-5")
    payload: dict[str, Any] = {
        "diff": [
            {
                "op": "update",
                "kind": "Service",
                "name": "frontend",
                "fields": {"spec.ports.0.targetPort": [8000, 53117]},
            }
        ],
        "alert": "an alert",
        "validation": {"passed": True, "rules": {}, "repeats": False},
    }
    first = RunLedger(path)
    try:
        first.save_accepted_break(key, payload)
        first.mark_done(key, "recordings/m3/x.jsonl")
    finally:
        first.close()
    second = RunLedger(path)
    try:
        assert second.status(key) == "done"
        assert second.accepted_break(key) == {"schema": 1, "break": payload}
    finally:
        second.close()


def test_a_corrupt_stored_row_names_the_file_and_key(tmp_path: Path) -> None:
    """A tampered or half-written row fails with a message that says where and which key
    (issue #42 review): the resumed run dies naming its state file instead of raising a
    bare parse error that pushes the operator into sqlite3 by hand."""
    path = tmp_path / "state.db"
    key = break_key("free-0", "qwen4-35b")
    writer = RunLedger(path)
    writer.close()
    conn = sqlite3.connect(path, autocommit=True)
    try:
        conn.execute("INSERT INTO accepted_breaks (break_key, payload) VALUES (?, ?)", (key, "not json"))
    finally:
        conn.close()
    reopened = RunLedger(path)
    try:
        with pytest.raises(ValueError, match=key):
            reopened.accepted_break(key)
    finally:
        reopened.close()


def test_the_invention_status_reuses_the_match_marks(tmp_path: Path) -> None:
    """A break's invention status rides the same mark_done/mark_interrupted/status methods as a match's."""
    key = break_key("free", "qwen4-35b")
    led = RunLedger(tmp_path / "state.db")
    try:
        assert led.status(key) == "pending"
        led.mark_done(key, "recordings/run/free-invention.jsonl")
        assert led.status(key) == "done"
        assert led.recording_of(key) == "recordings/run/free-invention.jsonl"
        led.mark_interrupted(key)
        assert led.status(key) == "interrupted"
        assert led.recording_of(key) is None
    finally:
        led.close()


def test_the_plan_hash_round_trips_and_the_first_store_wins(tmp_path: Path) -> None:
    """A run's identity is the plan it started with: a later store never rewrites it (issue #71)."""
    led = RunLedger(tmp_path / "state.db")
    try:
        assert led.plan_hash() is None
        assert not led.started()
        led.store_plan_hash("a" * 64)
        led.store_plan_hash("b" * 64)
        assert led.plan_hash() == "a" * 64
    finally:
        led.close()


def test_a_run_counts_as_started_once_anything_is_marked(tmp_path: Path) -> None:
    led = RunLedger(tmp_path / "state.db")
    try:
        assert not led.started()
        led.mark_done("free|m-one|m-two", "recordings/run/m-one.json")
        assert led.started()
    finally:
        led.close()
