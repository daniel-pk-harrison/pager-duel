"""The customer-check runner and the hold period (design section 7).

The referee owns this code; it runs in the referee process on the host, never
as a cluster workload. Every check runs on its own fresh connection and closes
it: the trial showed open connections hide both faults and fixes for up to 80
seconds, and fresh connections are what keep the hold's rounds independent.
The hold is three consecutive all-pass rounds 15 seconds apart: a fault that
hits 1 customer in 10 passes any single round with probability ~0.35, and
three independent rounds miss it with probability ~0.042, under the 5% the
north star demands.

Standard library only.
"""

import http.client
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

CHECK_COUNT = 10
REQUEST_TIMEOUT_S = 10.0

type Json = dict[str, "Json"] | list["Json"] | str | int | float | bool | None


@dataclass(frozen=True, slots=True)
class Expect:
    """What a check demands of the response: the status, a substring, and a path into the JSON body."""

    status: int
    contains: str | None
    json_path: str | None


@dataclass(frozen=True, slots=True)
class Check:
    """One customer check, as pinned in checks.json."""

    name: str
    method: str
    path: str
    body: dict[str, Any] | None
    expect: Expect


@dataclass(frozen=True, slots=True)
class RoundResult:
    """One round of every check. `observed` records what each failed check saw, for the on-call alert."""

    passed: list[str]
    failed: list[str]
    observed: dict[str, str]


def _resolve_json_path(data: Json, path: str) -> Json:
    """Walk a dotted path like `products.0.name` through parsed JSON; raise when it is missing."""
    for part in path.split("."):
        if isinstance(data, list):
            data = data[int(part)]
        elif isinstance(data, dict):
            data = data[part]
        else:
            raise KeyError(part)
    return data


def _parse_check(entry: object, where: str) -> Check:
    """One checks.json entry as a Check; anything else is a clear error, not a quiet default."""
    if not isinstance(entry, dict):
        # A malformed checks file is a value error, not a call with the wrong type.
        raise ValueError(f"{where}: a check must be a JSON object")  # noqa: TRY004
    data = cast("dict[str, Any]", entry)
    name = data.get("name")
    method = data.get("method")
    path = data.get("path")
    body = data.get("body")
    raw_expect = data.get("expect")
    if not isinstance(name, str) or not isinstance(method, str) or not isinstance(path, str):
        raise ValueError(f"{where}: name, method and path must be strings")  # noqa: TRY004
    if not isinstance(raw_expect, dict):
        raise ValueError(f"{where}: a check needs an expect object")  # noqa: TRY004
    expect = cast("dict[str, Any]", raw_expect)
    status = expect.get("status")
    contains = expect.get("contains")
    json_path = expect.get("json_path")
    if not isinstance(status, int):
        raise ValueError(f"{where}: expect.status must be an integer")  # noqa: TRY004
    for label, value in (("contains", contains), ("json_path", json_path)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{where}: expect.{label} must be a string or null")
    if body is not None and not isinstance(body, dict):
        raise ValueError(f"{where}: body must be an object or null")
    return Check(
        name=name,
        method=method,
        path=path,
        body=cast("dict[str, Any] | None", body),
        expect=Expect(status=status, contains=contains, json_path=json_path),
    )


def load_checks(path: Path) -> tuple[Check, ...]:
    """The ten customer checks from a checks.json file; any other count is an error."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"{path}: checks.json must hold a JSON array")  # noqa: TRY004
    entries = cast("list[object]", raw)
    checks = tuple(_parse_check(entry, f"{path}[{index}]") for index, entry in enumerate(entries))
    if len(checks) != CHECK_COUNT:
        raise ValueError(f"{path}: expected exactly {CHECK_COUNT} checks, got {len(checks)}")
    names = [check.name for check in checks]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        # Duplicate names would silently collapse in the round result's observed map.
        raise ValueError(f"{path}: duplicate check names {duplicates}")
    return checks


def _target(base_url: str) -> tuple[str, int, bool]:
    """The host, port and TLS flag of a base URL; a malformed one fails fast instead of waiting for the first check."""
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or parts.hostname is None:
        raise ValueError(f"base_url must be an http(s) URL with a host, got {base_url!r}")
    secure = parts.scheme == "https"
    return parts.hostname, parts.port if parts.port is not None else (443 if secure else 80), secure


def _run_check(target: tuple[str, int, bool], check: Check) -> str | None:
    """Drive one check on a fresh connection; None means it passed, else what the customer saw."""
    host, port, secure = target
    connection_cls = http.client.HTTPSConnection if secure else http.client.HTTPConnection
    connection = connection_cls(host, port, timeout=REQUEST_TIMEOUT_S)
    try:
        body = None if check.body is None else json.dumps(check.body)
        headers = {"Connection": "close", "Content-Type": "application/json"}
        connection.request(check.method, check.path, body=body, headers=headers)
        response = connection.getresponse()
        text = response.read().decode("utf-8", errors="replace")
        expect = check.expect
        if response.status != expect.status:
            return f"status {response.status}, expected {expect.status}"
        if expect.contains is not None and expect.contains not in text:
            return f"body does not contain {expect.contains!r}"
        if expect.json_path is not None:
            try:
                _resolve_json_path(json.loads(text), expect.json_path)
            except (json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError) as err:
                return f"json_path {expect.json_path!r} missing: {err}"
        return None
    except (OSError, http.client.HTTPException) as err:
        # A refused, timed-out or broken connection is a failed check, never a hung round.
        return f"connection error: {err}"
    finally:
        connection.close()


def run_round(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
    """One round: every check in order, each on its own fresh connection."""
    target = _target(base_url)
    passed: list[str] = []
    failed: list[str] = []
    observed: dict[str, str] = {}
    for check in checks:
        problem = _run_check(target, check)
        if problem is None:
            passed.append(check.name)
        else:
            failed.append(check.name)
            observed[check.name] = problem
    return RoundResult(passed=passed, failed=failed, observed=observed)


def hold_passed(
    base_url: str,
    checks: tuple[Check, ...],
    rounds: int = 3,
    gap_s: float = 15.0,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """True when `rounds` consecutive rounds all pass, `gap_s` apart.

    The first round runs at once; the gap separates rounds only, so a failing
    round ends the hold without a trailing wait. `sleep` is injectable so
    tests run in milliseconds instead of minutes; production keeps time.sleep.
    """
    if rounds < 1:
        raise ValueError(f"rounds must be at least 1, got {rounds}")
    for index in range(rounds):
        if index:
            sleep(gap_s)
        if run_round(base_url, checks).failed:
            return False
    return True
