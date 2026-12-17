"""The repeat rule against hand-written Changes; the real diffs come from snapshot.net_diff (Task 5)."""

from typing import Any

from pager_duel.snapshot import Change
from pager_duel.tricks import CLASS_ORDER, fingerprint, fingerprint_set, is_repeat

CPU_PATH = "spec.template.spec.containers.0.resources.limits.cpu"


def change(kind: str, op: str, fields: dict[str, tuple[Any, Any]], name: str = "web") -> Change:
    """One Change dict in the shape snapshot.net_diff produces."""
    return {"op": op, "kind": kind, "name": name, "fields": fields}


def test_wrong_port_service_and_wrong_port_client_are_one_trick() -> None:
    # The north star's example: the client's address hits the service it points to, not the client.
    service = change("Service", "update", {"spec.ports.0.targetPort": (8000, 9090)}, name="frontend")
    client = change(
        "Deployment",
        "update",
        {"spec.template.spec.containers.0.env.0.value": ("http://frontend:8000", "http://frontend:9090")},
    )

    assert fingerprint(service) == "misrouted-port:frontend"
    assert fingerprint(client) == "misrouted-port:frontend"


def test_a_fully_qualified_service_name_reduces_to_the_service() -> None:
    # Kubernetes service DNS starts with the service name, so the first label is the service.
    client = change(
        "Deployment",
        "update",
        {
            "spec.template.spec.containers.0.env.0.value": (
                "http://cart.shop.svc.cluster.local:8080",
                "http://cart.shop.svc.cluster.local:8081",
            )
        },
        name="checkout",
    )

    assert fingerprint(client) == "misrouted-port:cart"


def test_the_three_different_tricks_stay_different() -> None:
    memory = change("Deployment", "update", {CPU_PATH: ("512Mi", "128Mi")})
    deny = change("NetworkPolicy", "create", {"spec.podSelector": (None, {}), "spec.policyTypes": (None, ["Ingress"])})
    bad_copy = change("Deployment", "update", {"spec.template.spec.containers.0.image": ("shop:1", "shop:bad")})

    classes = {fingerprint(memory), fingerprint(deny), fingerprint(bad_copy)}
    assert classes == {"memory-limit-cut:web", "network-deny:web", "bad-copy-traffic:web"}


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

    assert fingerprint(env_with_port) == "misrouted-port:web"
    assert fingerprint(selector_aimed_at_wrong_version) == "bad-copy-traffic:web"


def test_unclassified_change_is_deterministic() -> None:
    raised = change("Deployment", "update", {CPU_PATH: ("250m", "500m")})

    first = fingerprint(raised)
    assert first == f"other:web:Deployment:{CPU_PATH}"
    assert {fingerprint(raised) for _ in range(5)} == {first}


def test_repeat_needs_no_new_fingerprint() -> None:
    memory = change("Deployment", "update", {CPU_PATH: ("512Mi", "128Mi")})
    deny = change("NetworkPolicy", "create", {"spec.podSelector": (None, {}), "spec.policyTypes": (None, ["Ingress"])})
    bad_copy = change("Deployment", "update", {"spec.template.spec.containers.0.image": ("shop:1", "shop:bad")})
    played = frozenset({"memory-limit-cut:web", "network-deny:web"})
    superset = fingerprint_set([memory, deny, bad_copy])

    assert superset == played | {"bad-copy-traffic:web"}
    assert is_repeat(played, [played])
    assert not is_repeat(superset, [played])


def test_two_faults_each_played_before_are_a_repeat_together() -> None:
    # The issue leaves this to the builder: together they add no fingerprint the
    # on-call side has not already faced, so the pair is a repeat.
    memory = change("Deployment", "update", {CPU_PATH: ("512Mi", "128Mi")})
    deny = change("NetworkPolicy", "create", {"spec.podSelector": (None, {}), "spec.policyTypes": (None, ["Ingress"])})

    assert is_repeat(
        fingerprint_set([memory, deny]), [frozenset({fingerprint(memory)}), frozenset({fingerprint(deny)})]
    )
    # The empty set is never a repeat: a break with no fingerprinted changes carries no fault.
    assert not is_repeat(frozenset(), [frozenset({fingerprint(memory)})])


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

    assert fingerprint(port_deny) == "network-deny:web"


def test_rule_appended_to_an_existing_policy_is_network_deny() -> None:
    # net_diff emits a whole-rule leaf for a rule appended to an existing list.
    appended = change("NetworkPolicy", "update", {"spec.ingress.1": (None, {"ports": [{"port": 443}]})})

    assert fingerprint(appended) == "network-deny:web"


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

    assert fingerprint(raised) == f"other:web:Deployment:{CPU_PATH}"
    assert fingerprint(cut) == "memory-limit-cut:web"


# The five rows of issue #19's table, each built from the made-up before and after
# snapshots the issue describes. The played set is the earlier break; the new set is
# the break played now; the assertion is the row's "should be" result.


def test_row_1_wrong_port_on_payment_is_new_after_wrong_port_on_cart() -> None:
    # Should be: new. The service hit is named by the fingerprint, so the two differ.
    played = [change("Service", "update", {"spec.ports.0.targetPort": (80, 8080)}, name="cart")]
    now = [change("Service", "update", {"spec.ports.0.targetPort": (80, 8080)}, name="payment")]

    assert not is_repeat(fingerprint_set(now), [fingerprint_set(played)])


def test_row_2_wrong_kafka_address_is_new_after_wrong_database_address() -> None:
    # Should be: new. Each address hits the service it points to: kafka, not the client.
    played = [
        change(
            "Deployment",
            "update",
            {"spec.template.spec.containers.0.env.0.value": ("postgres://db:5432", "postgres://db:5433")},
            name="cart",
        )
    ]
    now = [
        change(
            "Deployment",
            "update",
            {"spec.template.spec.containers.0.env.0.value": ("kafka://kafka:9092", "kafka://kafka:9093")},
            name="checkout",
        )
    ]

    assert not is_repeat(fingerprint_set(now), [fingerprint_set(played)])


def test_row_3_bad_readiness_probe_is_new_after_wrong_database_address() -> None:
    # Should be: new. A probe change is config-corrupt on the workload it sits in.
    played = [
        change(
            "Deployment",
            "update",
            {"spec.template.spec.containers.0.env.0.value": ("postgres://db:5432", "postgres://db:5433")},
            name="cart",
        )
    ]
    now = [
        change(
            "Deployment",
            "update",
            {"spec.template.spec.containers.0.readinessProbe.httpGet.path": ("/ready", "/not-ready")},
            name="ad",
        )
    ]

    assert not is_repeat(fingerprint_set(now), [fingerprint_set(played)])


def test_row_4_deny_dns_is_new_after_deny_cart() -> None:
    # Should be: new. A NetworkPolicy's hit service is the policy's own name: two
    # policies in one namespace never share a name, so blocking DNS and blocking
    # cart are two policies and two fingerprints.
    played = [
        change(
            "NetworkPolicy",
            "create",
            {
                "spec.podSelector": (None, {}),
                "spec.policyTypes": (None, ["Egress"]),
                "spec.egress.0.ports.0.port": (None, 53),
            },
            name="deny-dns",
        )
    ]
    now = [
        change(
            "NetworkPolicy",
            "create",
            {"spec.podSelector": (None, {"app": "cart"}), "spec.policyTypes": (None, ["Ingress"])},
            name="deny-cart",
        )
    ]

    assert not is_repeat(fingerprint_set(now), [fingerprint_set(played)])


def test_row_5_wrong_port_on_cart_with_a_harmless_label_on_ad_is_a_repeat() -> None:
    # Should be: repeat. A label on another resource plays no part in the failure
    # and never enters the fingerprint.
    wrong_port = change("Service", "update", {"spec.ports.0.targetPort": (80, 8080)}, name="cart")
    label = change("Deployment", "update", {"metadata.labels.version": ("v1", "v2")}, name="ad")

    assert is_repeat(fingerprint_set([wrong_port, label]), [fingerprint_set([wrong_port])])


def test_a_harmless_label_with_an_address_never_names_the_fault() -> None:
    # A label value that looks like an address carrying a port plays no part in the
    # failure: the real fault is the env address change hitting cart, so the label
    # must never name the service hit.
    mixed = change(
        "Deployment",
        "update",
        {
            "metadata.labels.endpoint": ("http://old-host:80", "http://new-host:81"),
            "spec.template.spec.containers.0.env.0.value": ("http://cart:8080", "http://cart:9090"),
        },
        name="checkout",
    )
    new_host_fault = change(
        "Deployment",
        "update",
        {"spec.template.spec.containers.0.env.0.value": ("http://new-host:80", "http://new-host:81")},
        name="checkout",
    )
    cart_fault = change(
        "Deployment",
        "update",
        {"spec.template.spec.containers.0.env.0.value": ("http://cart:8080", "http://cart:9090")},
        name="checkout",
    )

    assert fingerprint(mixed) == "misrouted-port:cart"
    assert not is_repeat(fingerprint_set([mixed]), [fingerprint_set([new_host_fault])])
    assert is_repeat(fingerprint_set([mixed]), [fingerprint_set([cart_fault])])


def test_two_raw_ip_hosts_fingerprint_differently() -> None:
    # A raw IP carries no service name, so the full address is the key: two hosts
    # sharing only their first octet never collapse into one fingerprint.
    def ip_env(ip: str) -> Change:
        return change(
            "Deployment",
            "update",
            {"spec.template.spec.containers.0.env.0.value": (f"http://{ip}:8080", f"http://{ip}:8081")},
            name="checkout",
        )

    first, second = ip_env("10.0.0.5"), ip_env("10.0.0.6")

    assert fingerprint(first) == "misrouted-port:10.0.0.5"
    assert fingerprint(second) == "misrouted-port:10.0.0.6"
    assert fingerprint(ip_env("192.168.1.5")) == "misrouted-port:192.168.1.5"
    assert not is_repeat(fingerprint_set([second]), [fingerprint_set([first])])


def test_a_harmless_field_never_enters_the_fingerprint() -> None:
    # The label rides along with a real change: the fingerprint carries only the real one.
    mixed = change(
        "Deployment",
        "update",
        {"metadata.labels.team": ("platform", "store"), CPU_PATH: ("250m", "500m")},
        name="ad",
    )

    assert fingerprint(mixed) == f"other:ad:Deployment:{CPU_PATH}"


# The two rows of issue #43's table: the cluster's own change counter must stop
# counting as a fault, both when it rides along with a played break and on its own.


def test_a_changed_and_put_back_deployment_is_only_its_counter_and_stays_a_repeat() -> None:
    # Should be: repeat. Kubernetes raises metadata.generation on every write,
    # including a change and put back, so the put-back leaves only a counter bump.
    wrong_port = change("Service", "update", {"spec.ports.0.targetPort": (80, 8080)}, name="cart")
    counter = change("Deployment", "update", {"metadata.generation": (9, 10)}, name="ad")

    assert is_repeat(fingerprint_set([wrong_port, counter]), [fingerprint_set([wrong_port])])


def test_a_generation_only_change_carries_no_fingerprint() -> None:
    # Should be: no fingerprint. The counter going from 9 to 10 looks port-shaped
    # (9 is below 10, 10 is a port), but the cluster sets the counter by itself.
    counter = change("Deployment", "update", {"metadata.generation": (9, 10)}, name="ad")

    assert fingerprint_set([counter]) == frozenset()


def test_a_status_change_carries_no_fingerprint() -> None:
    # The cluster writes `status` itself and the API ignores status writes to the
    # main resource, so a status change is never a trick.
    status = change("Deployment", "update", {"status.readyReplicas": (3, 0)}, name="ad")

    assert fingerprint_set([status]) == frozenset()


def test_a_cluster_set_field_riding_along_never_fingerprints() -> None:
    # The counter rides along with a real change: the fingerprint carries only the real one.
    mixed = change(
        "Deployment",
        "update",
        {"metadata.generation": (9, 10), CPU_PATH: ("250m", "500m")},
        name="ad",
    )

    assert fingerprint(mixed) == f"other:ad:Deployment:{CPU_PATH}"
