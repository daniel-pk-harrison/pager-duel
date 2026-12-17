"""The spend ledger and the key ring: committed spend against a shared cap, and hosted-key failover."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from pager_duel.ledger import (
    SAFETY_MARGIN_USD,
    AllKeysFailed,
    BudgetLedger,
    KeyRing,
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
