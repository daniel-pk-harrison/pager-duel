"""The resource-identity helper: the one spelling the allowlist, referee and inventory share."""

import pytest

from pager_duel.resources import parse_resource_id, resource_id


def test_round_trip() -> None:
    assert parse_resource_id(resource_id("Deployment", "frontend")) == ("Deployment", "frontend")


def test_kind_and_name_survive_dots_and_dashes() -> None:
    identity = resource_id("ConfigMap", "otel-demo-flagd-config")
    assert parse_resource_id(identity) == ("ConfigMap", "otel-demo-flagd-config")


@pytest.mark.parametrize(
    "identity",
    ["", "Deployment", "Deployment/", "/frontend", "Deployment/foo/bar", "a/b/c"],
)
def test_malformed_identities_are_errors(identity: str) -> None:
    with pytest.raises(ValueError, match="resource identity"):
        parse_resource_id(identity)
