"""The repeat rule: a written fingerprint per Change, grouped into trick classes (design section 9).

Same diff in, same fingerprint out — the rule is a decision procedure, so a
break the on-call side has already seen scores zero instead of earning a fresh
match. A Change fingerprints to the first class in CLASS_ORDER that matches,
or to `other:<kind>:<field path>` when it matches none, and a break's
fingerprint is the set of its Changes' fingerprints: a repeat is the identical
set, never a superset.

Field paths are consumed as opaque text (never decoded): matching is on the
path's shape — suffixes and segments — and on the (old, new) pair's values.

Detection per class, from the design's table:

- `misrouted-port`: a port-shaped value (a whole 2–5 digit number, or one an
  address string embeds) changed to a different port. A Service targetPort and
  a client's address env var are one trick, so the rule looks at the values,
  not the field names; `replicas`, `image` and whole NetworkPolicy changes are
  carved out — a policy's ports name what is denied, not where traffic is
  routed.
- `network-deny`: a NetworkPolicy created, or an ingress/egress rule added to
  one — the whole list, or a rule appended to an existing list.
- `bad-copy-traffic`: a container image changed, a selector retargeted, or a
  Deployment's replica count raised.
- `memory-limit-cut`: a limit or request field lowered, by quantity parse
  (Mi/Gi suffixes, m millicores).
- `resource-removed`: a workload, Service or ConfigMap deleted, or replicas
  set to zero. A delete skips field classification entirely: every leaf of a
  deleted resource is a field, and the whole-resource deletion is the change,
  not its leaves. A deleted NetworkPolicy is not listed by the design, so it
  falls through to `other:` like any unlisted change.
- `config-corrupt`: the catch-all — env vars, command args, ConfigMap data,
  probes and any other field left.

A Change whose fields classify to more than one class fingerprints to the
first class in CLASS_ORDER any of them match; unmatched fields of a change
that matched a class are dropped from its fingerprint. A change matching no
class keeps every unmatched field's `other:` fingerprint, joined with commas
in sorted order, so unrelated raises never collide into a false repeat.

Standard library only.
"""

import re
from collections.abc import Callable, Iterable, Sequence

from pager_duel.snapshot import Change, Value

CLASS_ORDER = (
    "misrouted-port",
    "network-deny",
    "bad-copy-traffic",
    "memory-limit-cut",
    "resource-removed",
    "config-corrupt",
)

# A port as a whole 2–5 digit number: "8080" yes, "512Mi", "v2" or a lone ":1" no.
_PORT = re.compile(r"\b\d{2,5}\b")
# The port embedded in an address string, e.g. the 8000 in "http://frontend:8000".
_ADDRESS_PORT = re.compile(r":(\d{2,5})\b")
# A memory or CPU quantity: 512Mi, 1Gi, 250m, 2, 0.5.
_QUANTITY = re.compile(r"^(\d+(?:\.\d+)?)([A-Za-z]*)$")
_SUFFIXES: dict[str, float] = {
    "": 1.0,
    "m": 1e-3,
    "k": 1e3,
    "M": 1e6,
    "G": 1e9,
    "T": 1e12,
    "P": 1e15,
    "E": 1e18,
    "Ki": 2**10,
    "Mi": 2**20,
    "Gi": 2**30,
    "Ti": 2**40,
    "Pi": 2**50,
    "Ei": 2**60,
}

REMOVED_KINDS = frozenset({"Deployment", "Service", "ConfigMap"})
PROBE_FIELDS = frozenset({"livenessProbe", "readinessProbe", "startupProbe"})


def fingerprint(change: Change) -> str:
    """One Change's fingerprint: the first CLASS_ORDER class any field matches, else the `other:` fingerprints.

    A delete of a workload, Service or ConfigMap is always `resource-removed`
    — the whole resource went, so its leaves carry no further meaning.
    """
    if change["op"] == "delete" and change["kind"] in REMOVED_KINDS:
        return "resource-removed"
    classifications = [_classify_field(change, path) for path in sorted(change["fields"])]
    for cls in CLASS_ORDER:
        if cls in classifications:
            return cls
    others = sorted(c for c in classifications if c.startswith("other:"))
    return ",".join(others) if others else f"other:{change['kind']}"


def fingerprint_set(changes: list[Change]) -> frozenset[str]:
    """A break's fingerprint: the set of its Changes' fingerprints, order-independent."""
    return frozenset(fingerprint(change) for change in changes)


def is_repeat(new: frozenset[str], played: Iterable[frozenset[str]]) -> bool:
    """True when an identical fingerprint set was already played; a superset is not a repeat."""
    return any(new == earlier for earlier in played)


def _classify_field(change: Change, path: str) -> str:
    """One field path's fingerprint: the first CLASS_ORDER class it matches, else `other:<kind>:<path>`."""
    old, new = _pair(change["fields"][path])
    for cls in CLASS_ORDER:
        if MATCHERS[cls](change, path, old, new):
            return cls
    return f"other:{change['kind']}:{path}"


def _pair(value: Sequence[Value]) -> tuple[Value, Value]:
    """One (old, new) pair; JSON round-trips tuples as two-element lists."""
    old, new = value
    return old, new


def _segments(path: str) -> tuple[str, ...]:
    """A field path split on unescaped dots, so an escaped dot inside a key never splits."""
    segments: list[str] = []
    current = ""
    escaped = False
    for char in path:
        if escaped:
            current += char
            escaped = False
        elif char == "\\":
            escaped = True
            current += char
        elif char == ".":
            segments.append(current)
            current = ""
        else:
            current += char
    segments.append(current)
    return tuple(segments)


def _port_of(value: Value) -> str | None:
    """A whole 2–5 digit number from a value: the number itself, or the port an address string embeds."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    if isinstance(value, str):
        found = _ADDRESS_PORT.search(value)
        if found:
            return found[1]
        stripped = value.strip()
        return stripped if _PORT.fullmatch(stripped) else None
    return str(int(value)) if 10 <= value <= 99999 and float(value).is_integer() else None


def _misrouted_port(change: Change, path: str, old: Value, new: Value) -> bool:
    """A port-shaped value changed: a port field, or a port (or address-embedded port) anywhere else.

    A NetworkPolicy is carved out entirely: its ports name what is denied, not
    where traffic is routed, so they belong to network-deny or other.
    `replicas` and `image` are carved out: a replica count or an image tag that
    looks like a port belongs to their own classes, never to misrouted-port.
    """
    if change["kind"] == "NetworkPolicy":
        return False
    leaf = _segments(path)[-1]
    if leaf in ("replicas", "image"):
        return False
    old_port, new_port = _port_of(old), _port_of(new)
    return old_port != new_port and (old_port is not None or new_port is not None)


def _network_deny(change: Change, path: str, old: Value, new: Value) -> bool:
    """A NetworkPolicy created, or an ingress/egress rule added to one.

    An added rule is any field whose path runs through an ingress or egress
    segment with no old value: net_diff emits the whole list for a policy whose
    first rule arrives with the update, and a whole-rule leaf (spec.ingress.1)
    for a rule appended to an existing list.
    """
    if change["kind"] != "NetworkPolicy":
        return False
    if change["op"] == "create":
        return True
    segments = _segments(path)
    return old is None and ("ingress" in segments or "egress" in segments)


def _bad_copy_traffic(change: Change, path: str, old: Value, new: Value) -> bool:
    """A container image changed, a selector retargeted, or a Deployment's replica count raised."""
    segments = _segments(path)
    if old == new:
        return False
    if segments[-1] == "image" and "containers" in segments:
        return True
    if "selector" in segments:
        return True
    return (
        change["kind"] == "Deployment"
        and segments[-1] == "replicas"
        and isinstance(old, int)
        and isinstance(new, int)
        and new > old
    )


def _memory_limit_cut(change: Change, path: str, old: Value, new: Value) -> bool:
    """A limit or request field lowered, by quantity parse."""
    if not {"limits", "requests"} & set(_segments(path)[:-1]):
        return False
    old_amount, new_amount = _quantity(old), _quantity(new)
    return old_amount is not None and new_amount is not None and new_amount < old_amount


def _resource_removed(change: Change, path: str, old: Value, new: Value) -> bool:
    """Replicas set to zero — the scale-to-zero half of removal; deletes never reach here."""
    return _segments(path)[-1] == "replicas" and new == 0 and old != 0


def _config_corrupt(change: Change, path: str, old: Value, new: Value) -> bool:
    """The catch-all: env vars, command args, ConfigMap data, probes and any other field left."""
    segments = _segments(path)
    if "env" in segments or segments[-1] in ("command", "args"):
        return True
    if change["kind"] == "ConfigMap" and "data" in segments:
        return True
    return bool(PROBE_FIELDS & set(segments))


def _quantity(value: Value) -> float | None:
    """A resource quantity as a plain number; anything unparseable is None."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    match = _QUANTITY.match(str(value))
    if match is None:
        return None
    amount, suffix = match[1], match[2]
    if suffix not in _SUFFIXES:
        return None
    return float(amount) * _SUFFIXES[suffix]


MATCHERS: dict[str, Callable[[Change, str, Value, Value], bool]] = {
    "misrouted-port": _misrouted_port,
    "network-deny": _network_deny,
    "bad-copy-traffic": _bad_copy_traffic,
    "memory-limit-cut": _memory_limit_cut,
    "resource-removed": _resource_removed,
    "config-corrupt": _config_corrupt,
}
