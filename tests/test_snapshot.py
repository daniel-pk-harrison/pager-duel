"""Snapshot and net diff against a dict-backed fake client; the real kubernetes client is Task 10."""

import copy
import json
from typing import Any

import pytest

from pager_duel.snapshot import Client, apply_diff, capture, invert_diff, net_diff

NAMESPACE = "shop"

ENV_PATH = "spec.template.spec.containers.0.env.0.value"


def deployment(name: str, env_value: str) -> dict[str, Any]:
    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": name, "namespace": NAMESPACE, "labels": {"role": "frontend"}},
        "spec": {
            "replicas": 1,
            "template": {
                "spec": {
                    "containers": [
                        {
                            "name": "frontend",
                            "image": "shop:1",
                            "env": [{"name": "STANDIN_FAIL_CHECKOUT", "value": env_value}],
                        }
                    ]
                }
            },
        },
        "status": {"readyReplicas": 1},
    }


def service(name: str, port: int) -> dict[str, Any]:
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": name, "namespace": NAMESPACE},
        "spec": {"selector": {"role": "frontend"}, "ports": [{"port": 80, "targetPort": port}]},
    }


def config_map(name: str, mode: str) -> dict[str, Any]:
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": name, "namespace": NAMESPACE},
        "data": {"mode": mode},
    }


def deny_all() -> dict[str, Any]:
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {"name": "deny-all", "namespace": NAMESPACE},
        "spec": {"podSelector": {}, "policyTypes": ["Ingress"]},
    }


class FakeClient:
    """The namespace as a dict: kind -> name -> resource."""

    def __init__(self, resources: dict[str, dict[str, dict[str, Any]]]) -> None:
        self.resources = copy.deepcopy(resources)

    def list(self, kind: str, namespace: str) -> list[dict[str, Any]]:
        return list(self.resources.get(kind, {}).values())

    def get(self, kind: str, namespace: str, name: str) -> dict[str, Any] | None:
        resource = self.resources.get(kind, {}).get(name)
        return copy.deepcopy(resource) if resource is not None else None

    def apply(self, kind: str, namespace: str, resource: dict[str, Any]) -> None:
        self.resources.setdefault(kind, {})[resource["metadata"]["name"]] = copy.deepcopy(resource)

    def delete(self, kind: str, namespace: str, name: str) -> None:
        del self.resources[kind][name]


def healthy_resources() -> dict[str, dict[str, dict[str, Any]]]:
    return {
        "Deployment": {"frontend": deployment("frontend", "false")},
        "Service": {"frontend": service("frontend", 8000)},
        "ConfigMap": {"flags": config_map("flags", "off")},
    }


def broken_resources() -> dict[str, dict[str, dict[str, Any]]]:
    return {
        **healthy_resources(),
        "Deployment": {"frontend": deployment("frontend", "true")},
        "NetworkPolicy": {"deny-all": deny_all()},
    }


def healthy_client() -> FakeClient:
    return FakeClient(healthy_resources())


def broken_client() -> FakeClient:
    return FakeClient(broken_resources())


def test_fake_client_satisfies_the_protocol() -> None:
    client: Client = healthy_client()
    assert client.get("ConfigMap", NAMESPACE, "flags") is not None


def test_diff_reports_field_changes_only() -> None:
    before = capture(FakeClient(healthy_resources()), NAMESPACE)
    after = capture(broken_client(), NAMESPACE)
    deployment_only = {key: state for key, state in before.items() if key.startswith("Deployment/")}
    deployment_after = {key: state for key, state in after.items() if key.startswith("Deployment/")}

    changes = net_diff(deployment_only, deployment_after)

    assert len(changes) == 1
    change = changes[0]
    assert change["op"] == "update"
    assert change["kind"] == "Deployment"
    assert change["name"] == "frontend"
    assert change["fields"] == {ENV_PATH: ("false", "true")}


def test_metadata_noise_is_ignored() -> None:
    churned = deployment("frontend", "false")
    churned["metadata"]["resourceVersion"] = "99234"
    churned["metadata"]["uid"] = "another-uid"
    churned["metadata"]["creationTimestamp"] = "2026-12-15T09:00:00Z"
    churned["metadata"]["managedFields"] = [{"manager": "kubectl"}]
    churned["status"] = {"readyReplicas": 0, "observedGeneration": 7}

    diff = net_diff(
        capture(FakeClient({"Deployment": {"frontend": deployment("frontend", "false")}}), NAMESPACE),
        capture(FakeClient({"Deployment": {"frontend": churned}}), NAMESPACE),
    )

    assert diff == []


def test_create_and_delete() -> None:
    before_client = FakeClient(
        {
            "Service": {"legacy": service("legacy", 8080)},
            "ConfigMap": {"flags": config_map("flags", "off")},
        }
    )
    after_client = FakeClient(
        {
            "ConfigMap": {"flags": config_map("flags", "on")},
            "Deployment": {"frontend": deployment("frontend", "false")},
        }
    )

    changes = net_diff(capture(before_client, NAMESPACE), capture(after_client, NAMESPACE))

    by_op = {(c["op"], c["kind"], c["name"]): c for c in changes}
    assert set(by_op) == {
        ("delete", "Service", "legacy"),
        ("create", "Deployment", "frontend"),
        ("update", "ConfigMap", "flags"),
    }
    assert by_op[("delete", "Service", "legacy")]["fields"]["spec.ports.0.targetPort"] == (8080, None)
    assert by_op[("create", "Deployment", "frontend")]["fields"]["spec.replicas"] == (None, 1)

    replayed = FakeClient(
        {
            "Service": {"legacy": service("legacy", 8080)},
            "ConfigMap": {"flags": config_map("flags", "off")},
        }
    )
    apply_diff(replayed, NAMESPACE, changes)
    assert capture(replayed, NAMESPACE) == capture(after_client, NAMESPACE)


def test_invert_round_trip() -> None:
    before = capture(healthy_client(), NAMESPACE)
    after = capture(broken_client(), NAMESPACE)
    diff = net_diff(before, after)

    restored = broken_client()
    apply_diff(restored, NAMESPACE, invert_diff(diff))
    assert net_diff(capture(restored, NAMESPACE), before) == []

    healed = healthy_client()
    apply_diff(healed, NAMESPACE, diff)
    assert net_diff(capture(healed, NAMESPACE), after) == []


def test_diff_is_sorted() -> None:
    one = FakeClient(
        {
            "Service": {"frontend": service("frontend", 8000)},
            "Deployment": {"frontend": deployment("frontend", "false")},
        }
    )
    two = FakeClient(
        {
            "Deployment": {"frontend": deployment("frontend", "false")},
            "Service": {"frontend": service("frontend", 8000)},
        }
    )
    after_one, after_two = broken_client(), broken_client()

    first = net_diff(capture(one, NAMESPACE), capture(after_one, NAMESPACE))
    second = net_diff(capture(two, NAMESPACE), capture(after_two, NAMESPACE))

    assert json.dumps(first) == json.dumps(second)


def test_changes_survive_a_json_round_trip() -> None:
    diff = net_diff(capture(healthy_client(), NAMESPACE), capture(broken_client(), NAMESPACE))
    loaded = json.loads(json.dumps(diff))

    restored = healthy_client()
    apply_diff(restored, NAMESPACE, loaded)
    assert net_diff(capture(restored, NAMESPACE), capture(broken_client(), NAMESPACE)) == []


def test_update_of_a_missing_resource_is_refused() -> None:
    change: dict[str, Any] = {
        "op": "update",
        "kind": "ConfigMap",
        "name": "flags",
        "fields": {"data.mode": ("off", "on")},
    }
    client = FakeClient({"ConfigMap": {}})

    with pytest.raises(ValueError, match="ConfigMap/flags"):
        apply_diff(client, NAMESPACE, [change])


def test_dotted_annotation_key_round_trips() -> None:
    annotated = config_map("flags", "off")
    annotated["metadata"]["annotations"] = {"kubectl.kubernetes.io/last-applied-configuration": "{}"}
    annotated["metadata"]["labels"] = {"app.kubernetes.io/name": "shop"}

    changes = net_diff(
        capture(FakeClient({"ConfigMap": {}}), NAMESPACE),
        capture(FakeClient({"ConfigMap": {"flags": annotated}}), NAMESPACE),
    )
    replayed = FakeClient({"ConfigMap": {}})
    apply_diff(replayed, NAMESPACE, changes)

    assert capture(replayed, NAMESPACE) == capture(FakeClient({"ConfigMap": {"flags": annotated}}), NAMESPACE)


def test_dotted_annotation_key_update_round_trips() -> None:
    first = config_map("flags", "off")
    first["metadata"]["annotations"] = {"kubectl.kubernetes.io/last-applied-configuration": "{}"}
    second = config_map("flags", "off")
    second["metadata"]["annotations"] = {"kubectl.kubernetes.io/last-applied-configuration": '{"x": 1}'}

    changes = net_diff(
        capture(FakeClient({"ConfigMap": {"flags": first}}), NAMESPACE),
        capture(FakeClient({"ConfigMap": {"flags": second}}), NAMESPACE),
    )
    client = FakeClient({"ConfigMap": {"flags": first}})
    apply_diff(client, NAMESPACE, changes)

    state = client.get("ConfigMap", NAMESPACE, "flags")
    assert state is not None
    assert state["metadata"]["annotations"] == {"kubectl.kubernetes.io/last-applied-configuration": '{"x": 1}'}


def test_numeric_data_keys_round_trip() -> None:
    numeric = config_map("ports", "off")
    numeric["data"] = {"0": "zero", "8080": "port"}

    changes = net_diff(
        capture(FakeClient({"ConfigMap": {}}), NAMESPACE),
        capture(FakeClient({"ConfigMap": {"ports": numeric}}), NAMESPACE),
    )
    replayed = FakeClient({"ConfigMap": {}})
    apply_diff(replayed, NAMESPACE, changes)

    resource = replayed.get("ConfigMap", NAMESPACE, "ports")
    assert resource is not None
    assert resource["data"] == {"0": "zero", "8080": "port"}


def test_removed_key_is_deleted_not_nulled() -> None:
    before = config_map("flags", "off")
    before["data"]["extra"] = "keepme"
    after = config_map("flags", "off")

    changes = net_diff(
        capture(FakeClient({"ConfigMap": {"flags": before}}), NAMESPACE),
        capture(FakeClient({"ConfigMap": {"flags": after}}), NAMESPACE),
    )
    client = FakeClient({"ConfigMap": {"flags": before}})
    apply_diff(client, NAMESPACE, changes)

    resource = client.get("ConfigMap", NAMESPACE, "flags")
    assert resource is not None
    assert resource["data"] == {"mode": "off"}


def test_shrunk_list_is_truncated_not_nulled() -> None:
    one_env = deployment("frontend", "false")
    one_env["spec"]["template"]["spec"]["containers"][0]["env"] = [{"name": "A", "value": "1"}]
    two_env = deployment("frontend", "false")
    two_env["spec"]["template"]["spec"]["containers"][0]["env"] = [
        {"name": "A", "value": "1"},
        {"name": "B", "value": "2"},
    ]
    four_env = deployment("frontend", "false")
    four_env["spec"]["template"]["spec"]["containers"][0]["env"] = [
        {"name": "A", "value": "1"},
        {"name": "B", "value": "2"},
        {"name": "C", "value": "3"},
        {"name": "D", "value": "4"},
    ]

    for before in (two_env, four_env):
        changes = net_diff(
            capture(FakeClient({"Deployment": {"frontend": before}}), NAMESPACE),
            capture(FakeClient({"Deployment": {"frontend": one_env}}), NAMESPACE),
        )
        client = FakeClient({"Deployment": {"frontend": before}})
        apply_diff(client, NAMESPACE, changes)

        resource = client.get("Deployment", NAMESPACE, "frontend")
        assert resource is not None
        env = resource["spec"]["template"]["spec"]["containers"][0]["env"]
        assert env == [{"name": "A", "value": "1"}]


def test_added_key_inverted_restores_absence() -> None:
    before = config_map("flags", "off")
    after = config_map("flags", "off")
    after["data"]["junk"] = "extra"

    before_snapshot = capture(FakeClient({"ConfigMap": {"flags": before}}), NAMESPACE)
    after_snapshot = capture(FakeClient({"ConfigMap": {"flags": after}}), NAMESPACE)

    client = FakeClient({"ConfigMap": {"flags": after}})
    apply_diff(client, NAMESPACE, invert_diff(net_diff(before_snapshot, after_snapshot)))

    state = client.get("ConfigMap", NAMESPACE, "flags")
    assert state is not None
    assert "junk" not in state["data"]
    assert net_diff(capture(client, NAMESPACE), before_snapshot) == []


def test_delete_of_a_missing_resource_is_refused() -> None:
    change: dict[str, Any] = {"op": "delete", "kind": "ConfigMap", "name": "ghost", "fields": {}}

    with pytest.raises(ValueError, match="ConfigMap/ghost"):
        apply_diff(FakeClient({"ConfigMap": {}}), NAMESPACE, [change])


def test_missing_ok_skips_a_delete_of_a_resource_already_gone() -> None:
    change: dict[str, Any] = {"op": "delete", "kind": "ConfigMap", "name": "ghost", "fields": {}}

    apply_diff(FakeClient({"ConfigMap": {}}), NAMESPACE, [change], missing_ok=True)


def test_capture_strips_null_values() -> None:
    resource = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "flags", "namespace": NAMESPACE},
        "data": {"mode": "off", "absent": None},
        "immutable": None,
    }

    snapshot = capture(FakeClient({"ConfigMap": {"flags": resource}}), NAMESPACE)

    assert snapshot == {
        "ConfigMap/flags": {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {"name": "flags", "namespace": NAMESPACE},
            "data": {"mode": "off"},
        }
    }


def test_capture_lists_only_the_four_kinds() -> None:
    client = FakeClient(
        {
            "Deployment": {"frontend": deployment("frontend", "false")},
            "Service": {"frontend": service("frontend", 8000)},
            "ConfigMap": {"flags": config_map("flags", "off")},
            "Secret": {"db": {"metadata": {"name": "db"}, "data": {"password": "hunter2"}}},
        }
    )

    snapshot = capture(client, NAMESPACE)

    assert set(snapshot) == {"Deployment/frontend", "Service/frontend", "ConfigMap/flags"}
