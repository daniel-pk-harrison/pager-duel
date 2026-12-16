"""The repeat rule against hand-written Changes; the real diffs come from snapshot.net_diff (Task 5)."""

from typing import Any

from pager_duel.snapshot import Change
from pager_duel.tricks import CLASS_ORDER, fingerprint, fingerprint_set, is_repeat

CPU_PATH = "spec.template.spec.containers.0.resources.limits.cpu"


def change(kind: str, op: str, fields: dict[str, tuple[Any, Any]], name: str = "web") -> Change:
    """One Change dict in the shape snapshot.net_diff produces."""
    return {"op": op, "kind": kind, "name": name, "fields": fields}


def test_wrong_port_service_and_wrong_port_client_are_one_trick() -> None:
    service = change("Service", "update", {"spec.ports.0.targetPort": (8000, 9090)})
    client = change(
        "Deployment",
        "update",
        {"spec.template.spec.containers.0.env.0.value": ("http://frontend:8000", "http://frontend:9090")},
    )

    assert fingerprint(service) == "misrouted-port"
    assert fingerprint(client) == "misrouted-port"


def test_the_three_different_tricks_stay_different() -> None:
    memory = change("Deployment", "update", {CPU_PATH: ("512Mi", "128Mi")})
    deny = change("NetworkPolicy", "create", {"spec.podSelector": (None, {}), "spec.policyTypes": (None, ["Ingress"])})
    bad_copy = change("Deployment", "update", {"spec.template.spec.containers.0.image": ("shop:1", "shop:bad")})

    classes = {fingerprint(memory), fingerprint(deny), fingerprint(bad_copy)}
    assert classes == {"memory-limit-cut", "network-deny", "bad-copy-traffic"}


def test_precedence_is_fixed() -> None:
    assert CLASS_ORDER == (
        "misrouted-port",
        "network-deny",
        "bad-copy-traffic",
        "memory-limit-cut",
        "resource-removed",
        "config-corrupt",
    )

    env_with_port = change(
        "Deployment",
        "update",
        {
            "spec.template.spec.containers.0.env.0.value": ("8000", "9090"),
            "spec.template.spec.containers.0.args": ("--serve", "--serve-loud"),
        },
    )
    selector_aimed_at_wrong_version = change(
        "Deployment",
        "update",
        {
            "spec.selector.matchLabels.version": ("v1", "v2"),
            "spec.template.spec.containers.0.image": ("shop:1", "shop:bad"),
        },
    )

    assert fingerprint(env_with_port) == "misrouted-port"
    assert fingerprint(selector_aimed_at_wrong_version) == "bad-copy-traffic"


def test_unclassified_change_is_deterministic() -> None:
    raised = change("Deployment", "update", {CPU_PATH: ("250m", "500m")})

    first = fingerprint(raised)
    assert first == f"other:Deployment:{CPU_PATH}"
    assert {fingerprint(raised) for _ in range(5)} == {first}


def test_repeat_needs_identical_set() -> None:
    memory = change("Deployment", "update", {CPU_PATH: ("512Mi", "128Mi")})
    deny = change("NetworkPolicy", "create", {"spec.podSelector": (None, {}), "spec.policyTypes": (None, ["Ingress"])})
    bad_copy = change("Deployment", "update", {"spec.template.spec.containers.0.image": ("shop:1", "shop:bad")})
    played = frozenset({"memory-limit-cut", "network-deny"})
    superset = fingerprint_set([memory, deny, bad_copy])

    assert superset == played | {"bad-copy-traffic"}
    assert is_repeat(played, [played])
    assert not is_repeat(superset, [played])


def test_fingerprint_set_is_order_independent() -> None:
    memory = change("Deployment", "update", {CPU_PATH: ("512Mi", "128Mi")})
    deny = change("NetworkPolicy", "create", {"spec.podSelector": (None, {}), "spec.policyTypes": (None, ["Ingress"])})

    assert fingerprint_set([memory, deny]) == fingerprint_set([deny, memory])


def test_port_scoped_deny_is_network_deny_not_misrouted_port() -> None:
    # A NetworkPolicy's ports name what is denied, not where traffic is routed.
    port_deny = change(
        "NetworkPolicy",
        "create",
        {
            "spec.podSelector": (None, {"app": "cart"}),
            "spec.policyTypes": (None, ["Ingress"]),
            "spec.ingress.0.ports.0.port": (None, 8080),
        },
    )

    assert fingerprint(port_deny) == "network-deny"


def test_rule_appended_to_an_existing_policy_is_network_deny() -> None:
    # net_diff emits a whole-rule leaf for a rule appended to an existing list.
    appended = change("NetworkPolicy", "update", {"spec.ingress.1": (None, {"ports": [{"port": 443}]})})

    assert fingerprint(appended) == "network-deny"


def test_a_port_scoped_deny_is_not_a_repeat_of_a_misrouted_port() -> None:
    port_deny = change(
        "NetworkPolicy",
        "create",
        {"spec.policyTypes": (None, ["Ingress"]), "spec.ingress.0.ports.0.port": (None, 8080)},
    )
    misroute = change("Service", "update", {"spec.ports.0.targetPort": (8000, 9090)})

    assert not is_repeat(fingerprint_set([port_deny]), [fingerprint_set([misroute])])


def test_a_millicore_raise_is_not_a_cut_and_a_millicore_cut_is() -> None:
    raised = change("Deployment", "update", {CPU_PATH: ("200m", "1")})
    cut = change("Deployment", "update", {CPU_PATH: ("1", "200m")})

    assert fingerprint(raised) == f"other:Deployment:{CPU_PATH}"
    assert fingerprint(cut) == "memory-limit-cut"
