"""The real Kubernetes client: the cluster access behind the referee's snapshot and the tools.

`KubernetesClient` is the one adapter for both `snapshot.Client` and
`tools.KubeClient`; `build_clients` issues the two identities of design section
18 — an admin for the referee's work and an agent that is not one.
"""

import copy
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast
from urllib.parse import quote, urlencode

from kubernetes import client
from kubernetes import config as kube_config

from pager_duel import cluster
from pager_duel.snapshot import ResourceState


class KubernetesError(RuntimeError):
    """The Kubernetes API server answered with an error; `status` is its HTTP status."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


_KIND_PATHS: dict[str, tuple[str, str, str]] = {
    "ConfigMap": ("/api/v1", "configmaps", "v1"),
    "Deployment": ("/apis/apps/v1", "deployments", "apps/v1"),
    "NetworkPolicy": ("/apis/networking.k8s.io/v1", "networkpolicies", "networking.k8s.io/v1"),
    "Pod": ("/api/v1", "pods", "v1"),
    "Service": ("/api/v1", "services", "v1"),
}


def _paths(kind: str) -> tuple[str, str, str]:
    paths = _KIND_PATHS.get(kind)
    if paths is None:
        raise KubernetesError(0, f"{kind!r} is not a kind this client serves")
    return paths


def serves(kind: str) -> bool:
    """Whether this client can read or apply the kind."""
    return kind in _KIND_PATHS


class KubernetesClient:
    """The real cluster client: one adapter for the referee's `Client` and the tools' `KubeClient`.

    Built on the kubernetes client's REST layer — kubeconfig parsing and TLS come
    from the library, whose annotations stop at that untyped layer, so the seam
    is cast through `Any`. Every path parameter is URL-quoted here: the generated
    clients do not encode them.
    """

    def __init__(
        self,
        configuration: client.Configuration,
        *,
        token: str | None = None,
        known_good: Sequence[ResourceState] = (),
        timeout_s: float = 30.0,
        rest: object = None,
    ) -> None:
        # `rest` stands in for the library's REST client; production never passes it,
        # the unit tests do, so the adapter is testable without a cluster.
        self._rest: Any = rest if rest is not None else cast("Any", client.ApiClient(configuration).rest_client)
        self._host: str = configuration.host
        self._token = token
        self._known_good = {(str(item["kind"]), str(item["metadata"]["name"])): item for item in known_good}
        self._timeout_s = timeout_s

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        content_type: str = "application/json",
        query: dict[str, str] | None = None,
        json_response: bool = True,
    ) -> tuple[int, Any]:
        url = self._host + path
        if query:
            url = f"{url}?{urlencode(query)}"
        headers = {"Accept": "application/json", "Content-Type": content_type}
        if self._token is not None:
            headers["Authorization"] = f"Bearer {self._token}"
        response = self._rest.request(method, url, headers=headers, body=body, _request_timeout=self._timeout_s)
        raw = response.read()
        text = raw.decode("utf-8", errors="replace") if raw else ""
        if response.status >= 400:
            raise KubernetesError(response.status, f"{method} {path} answered {response.status}: {text[:200]}")
        if not json_response or not text:
            return response.status, text
        return response.status, json.loads(text)

    def request(self, method: str, path: str, *, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return cast("dict[str, Any]", self._request(method, path, body=body)[1])

    def _collection(self, kind: str, namespace: str) -> str:
        prefix, plural, _ = _paths(kind)
        return f"{prefix}/namespaces/{quote(namespace, safe='')}/{plural}"

    def get(self, kind: str, namespace: str, name: str) -> ResourceState | None:
        try:
            _, body = self._request("GET", f"{self._collection(kind, namespace)}/{quote(name, safe='')}")
        except KubernetesError as err:
            if err.status == 404:
                return None
            raise
        return cast("ResourceState", body)

    def list(self, kind: str, namespace: str) -> list[ResourceState]:
        _, body = self._request("GET", self._collection(kind, namespace))
        return cast("list[ResourceState]", body["items"])

    def apply(self, kind: str, namespace: str, resource: ResourceState) -> None:
        name = str(resource["metadata"]["name"])
        body = self._complete(kind, resource)
        current = self.get(kind, namespace, name)
        if current is None:
            self._request("POST", self._collection(kind, namespace), body=body)
        else:
            body["metadata"]["resourceVersion"] = current["metadata"]["resourceVersion"]
            self._request("PUT", f"{self._collection(kind, namespace)}/{quote(name, safe='')}", body=body)

    def patch(self, kind: str, namespace: str, name: str, patch: dict[str, Any]) -> None:
        self._request(
            "PATCH",
            f"{self._collection(kind, namespace)}/{quote(name, safe='')}",
            body=patch,
            content_type="application/merge-patch+json",
        )

    def delete(self, kind: str, namespace: str, name: str) -> None:
        self._request("DELETE", f"{self._collection(kind, namespace)}/{quote(name, safe='')}")

    def restore(self, kind: str, namespace: str, name: str) -> None:
        resource = self._known_good.get((kind, name))
        if resource is None:
            raise KubernetesError(0, f"no known-good manifest for {kind}/{name}")
        self.apply(kind, namespace, {key: value for key, value in resource.items() if key != "status"})

    def logs(self, namespace: str, name: str, container: str | None = None) -> str:
        query = {"container": container} if container else None
        _, text = self._request(
            "GET", f"{self._collection('Pod', namespace)}/{quote(name, safe='')}/log", query=query, json_response=False
        )
        return cast("str", text)

    def events(self, namespace: str, name: str | None = None) -> list[dict[str, Any]]:
        query = {"fieldSelector": f"involvedObject.name={name}"} if name else None
        _, body = self._request("GET", f"/api/v1/namespaces/{quote(namespace, safe='')}/events", query=query)
        return cast("list[dict[str, Any]]", body["items"])

    def _complete(self, kind: str, resource: ResourceState) -> dict[str, Any]:
        _, _, api_version = _paths(kind)
        body = copy.deepcopy(resource)
        body.setdefault("apiVersion", api_version)
        body["kind"] = kind
        return body


def _admin_configuration(kubeconfig: Path) -> client.Configuration:
    configuration = client.Configuration()
    cast("Any", kube_config).load_kube_config(
        config_file=str(kubeconfig), client_configuration=configuration, persist_config=False
    )
    return configuration


def build_clients(kubeconfig: Path, namespace: str, *, lifetime_s: int) -> tuple[KubernetesClient, KubernetesClient]:
    """The two clients, pinned: an admin for the referee's work, and an agent that is not one.

    The agent's token is issued with `kubectl create token` as an argument array,
    and its configuration carries no client certificate: a certificate would win
    the API server's authentication and hand the agent the admin identity — the
    boundary design section 18 puts in the cluster, not in prompts.
    """
    token = cluster.agent_token(kubeconfig, namespace, lifetime_s=lifetime_s)
    agent_configuration = _admin_configuration(kubeconfig)
    agent_configuration.cert_file = None
    agent_configuration.key_file = None
    return KubernetesClient(_admin_configuration(kubeconfig)), KubernetesClient(agent_configuration, token=token)
