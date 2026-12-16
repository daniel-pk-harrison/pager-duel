"""Fast tests over the committed real-shop data files — no Docker, no cluster.

The install record and the inventory are what later tasks feed into match
events, the MCP allowlist and the referee's rule 5. A wrong entry is a
functional failure (over-refusal or an unenforced surface) that nothing
downstream would catch until a match, so the drift is caught here, in both
directions.
"""

import json
from pathlib import Path
from typing import Any, cast

import yaml

from pager_duel.checks import load_checks
from pager_duel.referee import FLAGD_SURFACE
from pager_duel.resources import parse_resource_id, resource_id
from pager_duel.tools import MONITORING_ENDPOINTS

REAL_DIR = Path(__file__).resolve().parents[1] / "shop" / "real"


def _record() -> dict[str, Any]:
    return cast("dict[str, Any]", json.loads((REAL_DIR / "install-record.json").read_text("utf-8")))


def _inventory() -> list[str]:
    data = yaml.safe_load((REAL_DIR / "inventory.yaml").read_text("utf-8"))
    return cast("list[str]", data["offLimits"])


def test_record_pins_the_chart_and_the_namespace() -> None:
    record = _record()
    assert record["chart"] == "open-telemetry/opentelemetry-demo"
    assert record["chartVersion"] == "0.43.1"
    assert record["namespace"] == "shop"


def test_record_pins_the_overrides() -> None:
    overrides = _record()["overrides"]
    assert "components.flagd.enabled" not in overrides, "flagd is kept, not overridden (design section 6 fallback)"
    assert overrides["components.load-generator.enabled"] is False


def test_flagd_decision_is_recorded_with_evidence() -> None:
    flagd = _record()["flagd"]
    assert flagd["enabled"] is True
    assert len(str(flagd["evidence"])) > 40


def test_inventory_covers_the_flagd_surface() -> None:
    """The referee refuses flagd diffs unconditionally; the inventory must name them too."""
    inventory = set(_inventory())
    missing = sorted(FLAGD_SURFACE - inventory)
    assert not missing, f"flagd resources are not off limits: {missing}"
    assert sorted(_record()["flagd"]["resources"]) == sorted(FLAGD_SURFACE)


def test_oom_workload_is_recorded_with_its_value_and_evidence() -> None:
    oom = _record()["oomWorkload"]
    assert oom["workload"]
    assert oom["defaultLimit"]
    assert oom["raisedLimit"]
    assert oom["defaultLimit"] != oom["raisedLimit"]
    assert len(str(oom["evidence"])) > 40


def test_the_oom_record_claims_the_limit_the_install_applies() -> None:
    """values.yaml is what Helm applies; the record feeds match events, so they must not drift."""
    workload = parse_resource_id(_record()["oomWorkload"]["workload"])[1]
    values = yaml.safe_load((REAL_DIR / "values.yaml").read_text("utf-8"))
    applied = values["components"][workload]["resources"]["limits"]["memory"]
    assert _record()["oomWorkload"]["raisedLimit"] == applied


def test_every_monitoring_endpoint_appears_in_the_record() -> None:
    """Neither direction drifts: the record and the server's fixed list must agree exactly."""
    recorded = {(entry["tool"], endpoint) for entry in _record()["monitoring"] for endpoint in entry["endpoints"]}
    served = {(tool, endpoint) for tool, endpoints in MONITORING_ENDPOINTS.items() for endpoint in endpoints}
    assert recorded == served


def test_every_record_component_carries_a_service_and_a_query_port() -> None:
    for entry in _record()["monitoring"]:
        assert entry["service"], entry
        if entry["tool"]:
            assert isinstance(entry["port"], int), entry
            assert entry["port"] > 0, entry


def test_every_record_component_is_on_the_inventory() -> None:
    inventory = set(_inventory())
    for entry in _record()["components"]:
        assert resource_id(entry["kind"], entry["name"]) in inventory, entry


def test_inventory_entries_round_trip_through_the_shared_spelling() -> None:
    """A format mismatch would fail the allowlist AND referee rule 5 together; this is the catch."""
    for entry in _inventory():
        kind, name = parse_resource_id(entry)
        assert resource_id(kind, name) == entry


def test_inventory_covers_the_secrets_and_the_monitoring_workloads() -> None:
    inventory = _inventory()
    kinds = {parse_resource_id(entry)[0] for entry in inventory}
    assert "Secret" in kinds, "the inventory must cover Secrets (design section 6)"
    assert {"Deployment", "StatefulSet", "DaemonSet"} <= kinds


def test_real_and_standin_checks_share_the_ten_names() -> None:
    """The same ten check names mapped onto the real routes; a rename in one file fails here, not live."""
    real = [check.name for check in load_checks(REAL_DIR / "checks.json")]
    standin = [check.name for check in load_checks(REAL_DIR.parent / "standin" / "checks.json")]
    assert real == standin
