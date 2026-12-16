"""The real client adapter against a fake REST layer: no cluster, no network, no models.

The library's REST client is the seam: these tests stand in for it and pin what
the adapter adds on top — path quoting, the 404 mapping, create-or-replace with
the live resourceVersion and the known-good restore. The live RBAC proof of the
two-client wiring is `tests/cluster/test_kubeclient.py`, which CI's cluster job
runs; the protocol-superset assignment below is checked by pyright, not at runtime.
"""

import json
from collections.abc import Sequence
from typing import Any

from kubernetes import client

from pager_duel import kubeclient, snapshot, tools

type ResourceState = snapshot.ResourceState


class _FakeResponse:
    """What the adapter reads back: a status and the raw body bytes."""

    def __init__(self, status: int, payload: bytes) -> None:
        self.status = status
        self._payload = payload

    def read(self) -> bytes:
        return self._payload


class _FakeRest:
    """Stands in for `RESTClientObject`: answers queued routes and records every call.

    Routes are keyed by (method, path) and consumed in order, so a test can say
    "the first GET answers 404, then the POST answers 201" without a server.
    """

    def __init__(self) -> None:
        # One entry per request: (method, path, query or None, body or None).
        self.calls: list[tuple[str, str, str | None, dict[str, Any] | None]] = []
        self._routes: dict[tuple[str, str], list[tuple[int, bytes]]] = {}

    def route(self, method: str, path: str, status: int, body: dict[str, Any]) -> None:
        self._routes.setdefault((method, path), []).append((status, json.dumps(body).encode("utf-8")))

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
        _request_timeout: float | None = None,
    ) -> _FakeResponse:
        path, _, query = url.partition("?")
        self.calls.append((method, path, query or None, body))
        try:
            status, payload = self._routes[(method, path)].pop(0)
        except KeyError, IndexError:
            raise AssertionError(f"the fake REST layer has no route left for {method} {url}") from None
        return _FakeResponse(status, payload)


def _adapter(rest: _FakeRest, *, known_good: Sequence[ResourceState] = ()) -> kubeclient.KubernetesClient:
    return kubeclient.KubernetesClient(client.Configuration(), known_good=known_good, rest=rest)


def test_kubernetes_client_satisfies_both_protocols() -> None:
    """The pin: pyright strict refuses these assignments if the adapter's superset drifts."""
    real = _adapter(_FakeRest())
    snapshot_client: snapshot.Client = real
    kube_client: tools.KubeClient = real
    assert snapshot_client is kube_client


def test_get_quotes_the_path_parameters() -> None:
    """The generated clients do not encode path parameters; a name with '/' or ' ' must still arrive quoted."""
    rest = _FakeRest()
    state: ResourceState = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "weird/name x"}}
    rest.route("GET", "/api/v1/namespaces/shop/configmaps/weird%2Fname%20x", 200, state)
    assert _adapter(rest).get("ConfigMap", "shop", "weird/name x") == state
    assert rest.calls == [("GET", "/api/v1/namespaces/shop/configmaps/weird%2Fname%20x", None, None)]


def test_get_maps_404_to_none() -> None:
    """`snapshot.apply_diff` refuses on a resource that does not exist; that refusal is this mapping."""
    rest = _FakeRest()
    rest.route("GET", "/api/v1/namespaces/shop/configmaps/gone", 404, {"message": 'configmaps "gone" not found'})
    assert _adapter(rest).get("ConfigMap", "shop", "gone") is None


def test_restore_reapplies_the_known_good_manifest_without_status() -> None:
    """The breaker deleted the resource, so the restore arrives as a create — and never carries the old status."""
    manifest: ResourceState = {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": "frontend"},
        "spec": {"replicas": 2},
        "status": {"replicas": 0},
    }
    rest = _FakeRest()
    rest.route("GET", "/apis/apps/v1/namespaces/shop/deployments/frontend", 404, {"message": "not found"})
    rest.route("POST", "/apis/apps/v1/namespaces/shop/deployments", 201, manifest)
    _adapter(rest, known_good=[manifest]).restore("Deployment", "shop", "frontend")
    method, path, _, body = rest.calls[-1]
    assert (method, path) == ("POST", "/apis/apps/v1/namespaces/shop/deployments")
    assert body is not None
    assert "status" not in body
    assert body["kind"] == "Deployment"
    assert body["spec"] == {"replicas": 2}


def test_apply_replaces_an_existing_resource_with_its_live_resource_version() -> None:
    """Create-or-replace: the resource exists, so the write is a PUT carrying the version the API server gave."""
    live: ResourceState = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "shop-config", "resourceVersion": "999"},
        "data": {"app.ini": "port = 8000"},
    }
    desired: ResourceState = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "shop-config"},
        "data": {"app.ini": "port = 9090"},
    }
    rest = _FakeRest()
    rest.route("GET", "/api/v1/namespaces/shop/configmaps/shop-config", 200, live)
    rest.route("PUT", "/api/v1/namespaces/shop/configmaps/shop-config", 200, desired)
    _adapter(rest).apply("ConfigMap", "shop", desired)
    method, path, _, body = rest.calls[-1]
    assert (method, path) == ("PUT", "/api/v1/namespaces/shop/configmaps/shop-config")
    assert body is not None
    assert body["metadata"]["resourceVersion"] == "999"
    assert body["data"] == {"app.ini": "port = 9090"}
