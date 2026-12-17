"""The spend ledger and the key ring, a run's state ledger, and the run plan file."""

import json
import math
import sqlite3
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import yaml

SAFETY_MARGIN_USD = 10.0
KEYS_PATH = Path.home() / ".config" / "pager-duel" / "keys"
# The version of the stored accepted-break document: a resumed run rebuilds only a payload
# whose schema it knows, so a row written by an older shape fails closed instead of
# poisoning a replay.
ACCEPTED_BREAK_SCHEMA = 1
# The cluster-name rule the cli enforces (its require_cluster_name); restated here so the
# dependency stays one-way — the two must agree.
DEFAULT_CLUSTER = "pager-duel"


def _now() -> str:
    """The current UTC time as an ISO-8601 string, the same shape the recording's events carry."""
    return datetime.now(UTC).isoformat()


class BudgetLedger:
    """One SQLite file: the spend committed by every hosted call and the key switches, against one shared cap."""

    def __init__(self, path: Path, cap_usd: float) -> None:
        self._cap_usd = cap_usd
        # A match plays its agents in a thread pool and every hosted call asks the budget from
        # that thread, so one connection serves several threads, guarded by the lock.
        self._lock = threading.Lock()
        # The ledger lives under .runs/, which nothing else creates yet (recording.py
        # mkdirs the same way).
        path.parent.mkdir(parents=True, exist_ok=True)
        # Plain statements on an autocommit connection, no explicit BEGIN: on this
        # machine's Python 3.15.0 an explicit transaction's writes are dropped.
        self._conn = sqlite3.connect(path, autocommit=True, check_same_thread=False)
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS spend (ts TEXT NOT NULL, model TEXT NOT NULL, usd REAL NOT NULL)"
            )
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS key_switches (ts TEXT NOT NULL, to_key_index INTEGER NOT NULL)"
            )

    def committed_usd(self) -> float:
        """The total spend committed so far; spend is never refunded."""
        with self._lock:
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
        with self._lock:
            self._conn.execute("INSERT INTO spend (ts, model, usd) VALUES (?, ?, ?)", (_now(), model, cost_usd))

    def at_margin(self) -> bool:
        """Whether the committed spend has reached the cap minus the safety margin."""
        return self.committed_usd() >= self._cap_usd - SAFETY_MARGIN_USD

    def note_key_switch(self, to_key_index: int) -> None:
        """Record that the program moved to another key; the index only, never the key material."""
        with self._lock:
            self._conn.execute("INSERT INTO key_switches (ts, to_key_index) VALUES (?, ?)", (_now(), to_key_index))

    def key_switches(self) -> list[int]:
        """The key indexes the program switched to, in the order the switches happened."""
        with self._lock:
            rows = self._conn.execute("SELECT to_key_index FROM key_switches ORDER BY rowid").fetchall()
        return [int(row[0]) for row in rows]

    def close(self) -> None:
        """Close the database file; every write is already durable, being on an autocommit connection."""
        with self._lock:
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


def match_key(break_label: str, breaker_model: str, oncall_model: str) -> str:
    """One planned match's stable, human-readable identity: the break, the breaker's model, the on-call's."""
    return f"{break_label}|{breaker_model}|{oncall_model}"


def break_key(break_label: str, breaker_model: str) -> str:
    """One invented break's stable identity: the break label and the breaker's model.

    A break is invented once and replayed for every on-call model, so the run ledger keys it
    apart from any match: `match_key` is this key plus `|<oncall_model>`. Neither part may
    contain `|`: the run command must reject it in plan break entries, or an invention's
    mark would collide with a real match's in the `matches` table.
    """
    return f"{break_label}|{breaker_model}"


class RunLedger:
    """One run's state file: which of its planned matches are pending, done, or interrupted,
    and the accepted breaks a resumed run replays instead of inventing again.

    A done match is skipped on resume; an interrupted one is replayed from scratch, and the
    final mark overwrites the earlier one either way. An invention's own status rides the
    same marks under its `break_key`.
    """

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Plain statements on an autocommit connection, no explicit BEGIN: on this
        # machine's Python 3.15.0 an explicit transaction's writes are dropped (see BudgetLedger).
        self._path = path
        self._conn = sqlite3.connect(path, autocommit=True)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS matches "
            "(match_key TEXT PRIMARY KEY, status TEXT NOT NULL, recording TEXT, ts TEXT NOT NULL)"
        )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS accepted_breaks (break_key TEXT PRIMARY KEY, payload TEXT NOT NULL)"
        )
        self._conn.execute("CREATE TABLE IF NOT EXISTS plan (id INTEGER PRIMARY KEY, sha256 TEXT NOT NULL)")

    def mark_done(self, match_key: str, recording: str) -> None:
        """Record that the match finished and where its recording is; overwrites an earlier interruption."""
        self._conn.execute(
            "INSERT INTO matches (match_key, status, recording, ts) VALUES (?, 'done', ?, ?) "
            "ON CONFLICT(match_key) DO UPDATE SET status = 'done', recording = excluded.recording, "
            "ts = excluded.ts",
            (match_key, recording, _now()),
        )

    def mark_interrupted(self, match_key: str) -> None:
        """Record that the match stopped half-played with no recording; a resumed run replays it."""
        self._conn.execute(
            "INSERT INTO matches (match_key, status, recording, ts) VALUES (?, 'interrupted', NULL, ?) "
            "ON CONFLICT(match_key) DO UPDATE SET status = 'interrupted', recording = NULL, ts = excluded.ts",
            (match_key, _now()),
        )

    def status(self, match_key: str) -> str:
        """The match's state: `"pending"` until marked, then `"done"` or `"interrupted"`."""
        rows = self._conn.execute("SELECT status FROM matches WHERE match_key = ?", (match_key,)).fetchall()
        return str(rows[0][0]) if rows else "pending"

    def recording_of(self, match_key: str) -> str | None:
        """The done match's recording path; `None` for an unmarked or interrupted match."""
        rows = self._conn.execute(
            "SELECT recording FROM matches WHERE match_key = ? AND status = 'done'", (match_key,)
        ).fetchall()
        return str(rows[0][0]) if rows else None

    def save_accepted_break(self, break_key: str, payload: dict[str, Any]) -> None:
        """Store one accepted break as a versioned JSON document, keyed by its `break_key`; a second save overwrites.

        The payload is the accepted break as a resumed run needs it to replay: at minimum the
        diff, the alert and the validation verdict — enough to rebuild the Invention and the
        copied break event without inventing again (issue #42). It is stored under the
        document's `"break"` key beside `"schema"` (ACCEPTED_BREAK_SCHEMA), so a reader can
        refuse a row whose shape it does not know.

        The payload must be JSON-safe: a diff's `(old, new)` pairs come back as lists, the
        same normalisation the recordings go through, so a rebuild compares like with like.

        Callers must save the payload *before* marking the invention done: a resumed run that
        finds a done key with no payload must invent again, never trust the gap.
        """
        self._conn.execute(
            "INSERT INTO accepted_breaks (break_key, payload) VALUES (?, ?) "
            "ON CONFLICT(break_key) DO UPDATE SET payload = excluded.payload",
            (break_key, json.dumps({"schema": ACCEPTED_BREAK_SCHEMA, "break": payload})),
        )

    def accepted_break(self, break_key: str) -> dict[str, Any] | None:
        """The stored document for a `break_key`, or `None` when nothing was saved under it.

        The document carries `"schema"` and `"break"`; a reader rebuilds only when it knows
        the schema.
        """
        rows = self._conn.execute("SELECT payload FROM accepted_breaks WHERE break_key = ?", (break_key,)).fetchall()
        if not rows:
            return None
        try:
            return cast("dict[str, Any]", json.loads(str(rows[0][0])))
        except json.JSONDecodeError as err:
            # A corrupt row names the file and the key: a resumed run must die saying where
            # the gap is, not push the operator into sqlite3 by hand.
            raise ValueError(
                f"The run ledger {self._path} holds a corrupt accepted-break row for {break_key!r}: {err}."
            ) from None

    def plan_hash(self) -> str | None:
        """The plan file's hash the run stored when it started; `None` until a first run stores one."""
        rows = self._conn.execute("SELECT sha256 FROM plan WHERE id = 1").fetchall()
        return str(rows[0][0]) if rows else None

    def store_plan_hash(self, sha256: str) -> None:
        """Record the plan file's hash beside the run's matches (issue #71).

        The first store wins: a run's identity is the plan it started with, so a later store
        never rewrites it. A resume compares its plan against this hash before replaying a
        single match.
        """
        self._conn.execute("INSERT OR IGNORE INTO plan (id, sha256) VALUES (1, ?)", (sha256,))

    def started(self) -> bool:
        """Whether the run has marked any match or invention: a run that started has a plan
        identity to protect, and one that predates plan identity cannot be verified (issue #71)."""
        if self._conn.execute("SELECT 1 FROM matches LIMIT 1").fetchall():
            return True
        return bool(self._conn.execute("SELECT 1 FROM accepted_breaks LIMIT 1").fetchall())

    def close(self) -> None:
        """Close the database file; every write is already durable, being on an autocommit connection."""
        self._conn.close()


@dataclass(frozen=True, slots=True)
class RunPlan:
    """One run as its plan file declares it: the match grid, the cap, and where the results land."""

    breaks: list[str]
    breaker_models: list[str]
    oncall_models: list[str]
    cap_usd: float
    shop: str
    cluster: str
    recordings_dir: Path
    seen: list[Path]


def _require_mapping(data: object, path: Path) -> dict[str, Any]:
    if not isinstance(data, dict):
        # ValueError, not TypeError: every plan-file complaint is one ValueError (the plan's rule).
        raise ValueError(f"The plan file {path} is not a mapping of keys to values.")  # noqa: TRY004
    return cast("dict[str, Any]", data)


def _string_field(mapping: dict[str, Any], key: str, path: Path) -> str:
    value = mapping.get(key)
    if not isinstance(value, str):
        raise ValueError(f"The plan file {path} is missing or malformed: {key!r} must be a string.")  # noqa: TRY004
    return value


def _number_field(mapping: dict[str, Any], key: str, path: Path) -> float:
    value = mapping.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"The plan file {path} is missing or malformed: {key!r} must be a number.")  # noqa: TRY004
    number = float(value)
    if number < 0:
        raise ValueError(f"The plan file {path} is missing or malformed: {key!r} cannot be negative.")
    if not math.isfinite(number):
        # An infinite cap would make the margin check never true and the fits check always so;
        # a NaN stalls every comparison. Neither is a number a run can be played under.
        raise ValueError(f"The plan file {path} is missing or malformed: {key!r} must be a finite number.")
    return number


def _string_list(mapping: dict[str, Any], key: str, path: Path) -> list[str]:
    value = mapping.get(key)
    if not isinstance(value, list):
        raise ValueError(f"The plan file {path} is missing or malformed: {key!r} must be a list of strings.")  # noqa: TRY004
    items = cast("list[Any]", value)
    if not all(isinstance(item, str) for item in items):
        raise ValueError(f"The plan file {path} is missing or malformed: {key!r} must be a list of strings.")
    return items


def parse_run_plan(path: Path) -> RunPlan:
    """Read a run's plan file. Every key is required; no key has a default.

    Each missing or malformed key, an unknown shop or cluster name, an unreadable file and
    invalid YAML are all a `ValueError` naming the key and the file. Whether a break entry
    names a real script is task 7's check, not this one's: only its type is judged here.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ValueError(f"The plan file {path} does not exist.") from None
    except OSError as err:
        raise ValueError(f"The plan file {path} cannot be read: {err}.") from None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        raise ValueError(f"The plan file {path} is not valid YAML.") from None
    mapping = _require_mapping(data, path)

    shop = _string_field(mapping, "shop", path)
    if shop not in ("real", "standin"):
        raise ValueError(f"The plan file {path} has an unknown shop {shop!r}: it must be 'real' or 'standin'.")

    cluster = _string_field(mapping, "cluster", path)
    if cluster != DEFAULT_CLUSTER and not cluster.startswith(f"{DEFAULT_CLUSTER}-"):
        raise ValueError(
            f"The plan file {path} has an unknown cluster {cluster!r}: names must be "
            f"{DEFAULT_CLUSTER!r} or start with {DEFAULT_CLUSTER!r}-."
        )

    return RunPlan(
        breaks=_string_list(mapping, "breaks", path),
        breaker_models=_string_list(mapping, "breaker_models", path),
        oncall_models=_string_list(mapping, "oncall_models", path),
        cap_usd=_number_field(mapping, "cap_usd", path),
        shop=shop,
        cluster=cluster,
        recordings_dir=Path(_string_field(mapping, "recordings_dir", path)),
        seen=[Path(item) for item in _string_list(mapping, "seen", path)],
    )
