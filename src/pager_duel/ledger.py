"""The spend ledger and the key ring: committed per-call spend against one shared cap, and hosted-key failover."""

import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

SAFETY_MARGIN_USD = 10.0
KEYS_PATH = Path.home() / ".config" / "pager-duel" / "keys"


def _now() -> str:
    """The current UTC time as an ISO-8601 string, the same shape the recording's events carry."""
    return datetime.now(UTC).isoformat()


class BudgetLedger:
    """One SQLite file: the spend committed by every hosted call and the key switches, against one shared cap."""

    def __init__(self, path: Path, cap_usd: float) -> None:
        self._cap_usd = cap_usd
        # The ledger lives under .runs/, which nothing else creates yet (recording.py
        # mkdirs the same way).
        path.parent.mkdir(parents=True, exist_ok=True)
        # Plain statements on an autocommit connection, no explicit BEGIN: on this
        # machine's Python 3.15.0 an explicit transaction's writes are dropped.
        self._conn = sqlite3.connect(path, autocommit=True)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS spend (ts TEXT NOT NULL, model TEXT NOT NULL, usd REAL NOT NULL)"
        )
        self._conn.execute("CREATE TABLE IF NOT EXISTS key_switches (ts TEXT NOT NULL, to_key_index INTEGER NOT NULL)")

    def committed_usd(self) -> float:
        """The total spend committed so far; spend is never refunded."""
        rows = self._conn.execute("SELECT COALESCE(SUM(usd), 0.0) FROM spend").fetchall()
        return float(rows[0][0])

    def remaining_usd(self) -> float:
        """What is left of the cap: the cap minus the committed spend."""
        return self._cap_usd - self.committed_usd()

    def fits(self, estimate_usd: float) -> bool:
        """Whether an estimate fits inside what is left of the cap."""
        return self.remaining_usd() >= estimate_usd

    def commit(self, cost_usd: float, *, model: str) -> None:
        """Commit one hosted call's cost as a row in the spend table; a negative cost is refused."""
        if cost_usd < 0:
            raise ValueError("A committed cost cannot be negative: spend is never refunded.")
        self._conn.execute("INSERT INTO spend (ts, model, usd) VALUES (?, ?, ?)", (_now(), model, cost_usd))

    def at_margin(self) -> bool:
        """Whether the committed spend has reached the cap minus the safety margin."""
        return self.committed_usd() >= self._cap_usd - SAFETY_MARGIN_USD

    def note_key_switch(self, to_key_index: int) -> None:
        """Record that the program moved to another key; the index only, never the key material."""
        self._conn.execute("INSERT INTO key_switches (ts, to_key_index) VALUES (?, ?)", (_now(), to_key_index))

    def key_switches(self) -> list[int]:
        """The key indexes the program switched to, in the order the switches happened."""
        rows = self._conn.execute("SELECT to_key_index FROM key_switches ORDER BY rowid").fetchall()
        return [int(row[0]) for row in rows]

    def close(self) -> None:
        """Close the database file; every write is already durable, being on an autocommit connection."""
        self._conn.close()


def read_keys(path: Path = KEYS_PATH) -> list[str]:
    """Read the owner's key file: whitespace-stripped lines in order, empty lines skipped."""
    owner_hint = f"The owner supplies the hosted-model keys in {path}, one per line."
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ValueError(f"No key file. {owner_hint}") from None
    keys = [stripped for stripped in (line.strip() for line in text.splitlines()) if stripped]
    if not keys:
        raise ValueError(f"The key file holds no keys. {owner_hint}")
    return keys


class AllKeysFailed(Exception):
    """Every key in the ring has failed; the run stops with an error, never a silent skip."""


class KeyRing:
    """The hosted keys in order: the first is current, and each failure moves to the next.

    The ring holds key material in memory only; nothing writes it to the ledger, a log or the output.
    """

    def __init__(self, keys: Sequence[str], ledger: BudgetLedger) -> None:
        if not keys:
            raise ValueError("A key ring needs at least one key; see the owner's key file.")
        self._keys = list(keys)
        self._ledger = ledger
        self._index = 0

    def current_key(self) -> str:
        """The key in use now; once every key has failed, the same named failure, never a bare IndexError."""
        if self._index >= len(self._keys):
            raise AllKeysFailed("Every hosted key failed.")
        return self._keys[self._index]

    def note_failure(self) -> str:
        """Record the failure in the ledger and return the next key; raises when every key has failed."""
        self._index += 1
        if self._index >= len(self._keys):
            raise AllKeysFailed("Every hosted key failed.")
        self._ledger.note_key_switch(self._index)
        return self._keys[self._index]
