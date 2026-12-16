"""Snapshot and net diff of the shop namespace: the referee's currency.

A snapshot is one namespace's workload and config surface — Deployments,
Services, ConfigMaps and NetworkPolicies — each reduced to its spec-relevant
fields with the metadata noise removed. The net diff between two snapshots is
the list of Changes turning one into the other, at field granularity: a dotted
path mapped to its (old, new) pair. Changes are what break scripts are written
as (Task 10 saves them as JSON arrays), what the referee validates against the
off-limits inventory (Task 6) and what the repeat rule fingerprints (Task 7).

JSON has no tuples: a (old, new) pair round-trips as a two-element list. The
diffs this module produces hold tuples; apply_diff and invert_diff accept
either shape through _pair, the single place the normalization lives.

None in a pair means "absent", never "null": capture strips every null from
what it reads, and apply_diff deletes a dict key or truncates a list when a
Change's new value is None. Kubernetes specs carry no meaningful nulls, so
the two readings never collide.

Standard library only. The Kubernetes client is injected through Client; the
real one is wired in Task 10 behind a thin adapter.
"""

import copy
from collections.abc import Sequence
from typing import Any, Protocol, cast

from pager_duel.resources import parse_resource_id, resource_id

type Value = dict[str, "Value"] | list["Value"] | str | int | float | bool | None
type ResourceState = dict[str, Any]
type Snapshot = dict[str, ResourceState]
type Change = dict[str, Any]

KINDS = ("Deployment", "Service", "ConfigMap", "NetworkPolicy")
NOISE_METADATA = frozenset({"resourceVersion", "uid", "creationTimestamp", "managedFields"})


class Client(Protocol):
    """The four calls this module needs of a Kubernetes client, keyed by kind name."""

    def list(self, kind: str, namespace: str) -> list[ResourceState]: ...

    def get(self, kind: str, namespace: str, name: str) -> ResourceState | None: ...

    def apply(self, kind: str, namespace: str, resource: ResourceState) -> None: ...

    def delete(self, kind: str, namespace: str, name: str) -> None: ...


def capture(client: Client, namespace: str) -> Snapshot:
    """Read the namespace's workload and config surface, keyed "<kind>/<name>", noise removed."""
    snapshot: Snapshot = {}
    for kind in KINDS:
        for resource in client.list(kind, namespace):
            state = _strip_noise(resource)
            snapshot[resource_id(kind, state["metadata"]["name"])] = state
    return snapshot


def net_diff(before: Snapshot, after: Snapshot) -> list[Change]:
    """The field-level Changes turning `before` into `after`, sorted by kind and name.

    Dicts and lists are walked by key and index, so a changed env var is one
    field, not the whole containers list.
    """
    changes: list[Change] = []
    fields: list[tuple[str, Value, Value]] = []
    for key in set(after) - set(before):
        kind, name = parse_resource_id(key)
        fields = [(path, None, value) for path, value in _leaves(after[key])]
        changes.append(_change("create", kind, name, fields))
    for key in set(before) - set(after):
        kind, name = parse_resource_id(key)
        fields = [(path, value, None) for path, value in _leaves(before[key])]
        changes.append(_change("delete", kind, name, fields))
    for key in set(before) & set(after):
        kind, name = parse_resource_id(key)
        fields = []
        _diff_value("", before[key], after[key], fields)
        if fields:
            changes.append(_change("update", kind, name, fields))
    changes.sort(key=_sort_key)
    return changes


def apply_diff(client: Client, namespace: str, changes: list[Change], *, missing_ok: bool = False) -> None:
    """Apply Changes to the live namespace in kind/name order.

    A create builds the resource from its fields; an update reads the current
    resource, sets each field to its new value and writes it back. A field
    whose new value is None deletes its dict key or truncates its list. A
    resource that does not exist is refused for update and delete, not skipped
    — unless `missing_ok`, which turns a delete of an already-gone resource
    into a skip: the match's reset undoes a diff the on-call may have already
    undone, and its undo of a create is a delete.
    """
    for change in sorted(changes, key=_sort_key):
        kind = change["kind"]
        name = change["name"]
        op = change["op"]
        if op == "create":
            resource: ResourceState = {"metadata": {"name": name}}
            for path, pair in change["fields"].items():
                new = _pair(pair)[1]
                if new is None:
                    _del_path(resource, path)
                else:
                    _set_path(resource, path, new)
            client.apply(kind, namespace, resource)
        elif op == "update":
            current = client.get(kind, namespace, name)
            if current is None:
                raise ValueError(f"cannot update {kind}/{name}: it does not exist in {namespace}")
            for path, pair in change["fields"].items():
                new = _pair(pair)[1]
                if new is None:
                    _del_path(current, path)
                else:
                    _set_path(current, path, new)
            client.apply(kind, namespace, current)
        elif op == "delete":
            if client.get(kind, namespace, name) is None:
                if missing_ok:
                    continue
                raise ValueError(f"cannot delete {kind}/{name}: it does not exist in {namespace}")
            client.delete(kind, namespace, name)
        else:
            raise ValueError(f"unknown op {op!r} on {kind}/{name}")


def invert_diff(changes: list[Change]) -> list[Change]:
    """The Changes that undo `changes`: creates become deletes, deletes become creates, pairs swap.

    The input pairs may be tuples or the two-element lists JSON produced.
    """
    inverted: list[Change] = []
    for change in sorted(changes, key=_sort_key):
        kind = change["kind"]
        name = change["name"]
        op = change["op"]
        fields: list[tuple[str, Value, Value]] = []
        for path, pair in change["fields"].items():
            old, new = _pair(pair)
            if op == "create":
                fields.append((path, new, None))
            elif op == "delete":
                fields.append((path, None, old))
            elif op == "update":
                fields.append((path, new, old))
            else:
                raise ValueError(f"unknown op {op!r} on {kind}/{name}")
        inverted.append(_change({"create": "delete", "update": "update", "delete": "create"}[op], kind, name, fields))
    return inverted


def _strip_noise(resource: ResourceState) -> ResourceState:
    """A deep copy with the metadata noise, the status and every null removed."""
    state = copy.deepcopy(resource)
    state.pop("status", None)
    metadata = state["metadata"]
    for key in NOISE_METADATA:
        metadata.pop(key, None)
    return cast(ResourceState, _without_nulls(state))


def _without_nulls(value: Value) -> Value:
    """The value with every None dropped: null dict values and null list items.

    Kubernetes specs carry no meaningful nulls, so a snapshot never holds one
    and None in a Change pair can only mean "absent" — which is what
    apply_diff acts on.
    """
    if isinstance(value, dict):
        return {key: _without_nulls(item) for key, item in value.items() if item is not None}
    if isinstance(value, list):
        return [_without_nulls(item) for item in value if item is not None]
    return value


def _sort_key(change: Change) -> tuple[Any, Any]:
    """Sort Changes by kind then name, the order every consumer sees."""
    return (change["kind"], change["name"])


def _change(op: str, kind: str, name: str, fields: list[tuple[str, Value, Value]]) -> Change:
    """One Change dict, its fields sorted by path so the output is byte-stable."""
    return {
        "op": op,
        "kind": kind,
        "name": name,
        "fields": {path: (old, new) for path, old, new in sorted(fields)},
    }


def _pair(value: Sequence[Value]) -> tuple[Value, Value]:
    """One (old, new) pair as a tuple; JSON round-trips tuples as two-element lists."""
    old, new = value
    return old, new


def _join(path: str, part: str | int) -> str:
    """One more segment on a dotted field path, escaped so it decodes back to the same key.

    A list index is the bare number; a dict key gets its backslashes, dots and
    quotes escaped, and an all-digit key is wrapped in double quotes so it can
    never be mistaken for a list index when the path is rebuilt.
    """
    segment = str(part) if isinstance(part, int) else _escape(part)
    return f"{path}.{segment}" if path else segment


def _escape(key: str) -> str:
    """One dict key as a path segment: escape the specials, quote an all-digit key."""
    escaped = key.replace("\\", "\\\\").replace(".", "\\.").replace('"', '\\"')
    return f'"{escaped}"' if escaped.isdigit() else escaped


def _unescape(segment: str) -> str:
    """One path segment back to its dict key; a quoted segment is all digits, kept as-is."""
    if len(segment) >= 2 and segment.startswith('"') and segment.endswith('"'):
        return segment[1:-1]
    out: list[str] = []
    escaped = False
    for char in segment:
        if escaped:
            out.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        else:
            out.append(char)
    return "".join(out)


def _split_first(path: str) -> tuple[str, str]:
    """A field path split at its first unescaped dot; the remainder keeps its escaping."""
    head: list[str] = []
    index = 0
    while index < len(path):
        char = path[index]
        if char == "\\":
            head.append(path[index : index + 2])
            index += 2
            continue
        if char == ".":
            return "".join(head), path[index + 1 :]
        head.append(char)
        index += 1
    return "".join(head), ""


def _diff_value(path: str, old: Value, new: Value, fields: list[tuple[str, Value, Value]]) -> None:
    """Append every differing leaf between two values at `path`."""
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(set(old) | set(new)):
            _diff_value(_join(path, key), old.get(key), new.get(key), fields)
    elif isinstance(old, list) and isinstance(new, list):
        for index in range(max(len(old), len(new))):
            in_old = index < len(old)
            in_new = index < len(new)
            old_item = old[index] if in_old else None
            new_item = new[index] if in_new else None
            if in_old and in_new:
                _diff_value(_join(path, index), old_item, new_item, fields)
            elif old_item != new_item:
                fields.append((_join(path, index), old_item, new_item))
    elif old != new:
        fields.append((path, old, new))


def _leaves(value: Value) -> list[tuple[str, Value]]:
    """Every leaf of a value as (dotted path, leaf), in sorted path order."""
    leaves: list[tuple[str, Value]] = []
    _collect_leaves("", value, leaves)
    return leaves


def _collect_leaves(path: str, value: Value, leaves: list[tuple[str, Value]]) -> None:
    """Walk one value into `leaves`; dicts and lists are descended, everything else is a leaf.

    An empty dict or list is itself a leaf, so a create Change carries it: an
    empty NetworkPolicy podSelector must survive the round trip.
    """
    if isinstance(value, dict):
        if value:
            for key in sorted(value):
                _collect_leaves(_join(path, key), value[key], leaves)
        else:
            leaves.append((path, value))
    elif isinstance(value, list):
        if value:
            for index in range(len(value)):
                _collect_leaves(_join(path, index), value[index], leaves)
        else:
            leaves.append((path, value))
    else:
        leaves.append((path, value))


def _container_for(segment: str) -> Value:
    """The container a missing path segment needs: a list for a bare numeric segment, a dict otherwise."""
    return [] if segment.isdigit() else {}


def _index_for(segment: str, path: str) -> int:
    """A list index segment; a quoted or non-numeric segment is not an index."""
    if segment.startswith('"') or not segment.isdigit():
        raise ValueError(f"cannot apply {path!r}: {segment!r} is not a list index")
    return int(segment)


def _set_path(container: Value, path: str, value: Value) -> None:
    """Set a field path; missing intermediates are created, so a create Change carries the shape.

    Segments decode first: a quoted segment is a dict key, a bare numeric one
    a list index, so a ConfigMap data key of "8080" is never a list.
    """
    part, rest = _split_first(path)
    if isinstance(container, list):
        index = _index_for(part, path)
        while len(container) <= index:
            container.append(None)
        if rest:
            child = container[index]
            if not isinstance(child, (dict, list)):
                child = _container_for(_split_first(rest)[0])
                container[index] = child
            _set_path(child, rest, value)
        else:
            container[index] = value
    elif isinstance(container, dict):
        key = _unescape(part)
        if rest:
            child = container.get(key)
            if not isinstance(child, (dict, list)):
                child = _container_for(_split_first(rest)[0])
                container[key] = child
            _set_path(child, rest, value)
        else:
            container[key] = value
    else:
        raise TypeError(f"cannot set {path!r}: expected a dict or list, got {type(container).__name__}")


def _del_path(container: Value, path: str) -> None:
    """Delete a field path: a dict key is removed, a list item is cut from its index.

    A path that continues past a list index descends into that element.
    Truncation, not single-item removal, is what makes a shrunken list
    round-trip: net_diff emits one delete per index past the new length in
    sorted order, the first cut lands the list on its new length and the rest
    find nothing left to cut.
    """
    part, rest = _split_first(path)
    if isinstance(container, list):
        index = _index_for(part, path)
        if rest:
            if index < len(container):
                _del_path(container[index], rest)
            return
        del container[index:]
        return
    if not isinstance(container, dict):
        raise TypeError(f"cannot delete {path!r}: expected a dict or list, got {type(container).__name__}")
    key = _unescape(part)
    if rest:
        child = container.get(key)
        if child is not None:
            _del_path(child, rest)
    else:
        container.pop(key, None)
