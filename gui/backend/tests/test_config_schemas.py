"""The JSON schemas in schemas/ accept what the backend writes and the simulator reads.

References are resolved from a local registry built from schemas/, never fetched.
"""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry
from referencing.jsonschema import DRAFT202012

from services.configuration_resolver import resolve_configuration
from tests.test_configuration_resolver import _provider_request


REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_DIR = REPO_ROOT / "schemas"
FIXTURES = Path(__file__).parent / "fixtures"


def _schemas() -> dict[str, dict[str, Any]]:
    return {
        path.name: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(SCHEMA_DIR.glob("*.schema.json"))
    }


def _registry() -> Registry:
    return Registry().with_resources(
        (schema["$id"], DRAFT202012.create_resource(schema)) for schema in _schemas().values()
    )


def _validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(_schemas()[name], registry=_registry())


def _references(node: Any) -> list[str]:
    if isinstance(node, dict):
        found = [node["$ref"]] if isinstance(node.get("$ref"), str) else []
        return found + [ref for value in node.values() for ref in _references(value)]
    if isinstance(node, list):
        return [ref for value in node for ref in _references(value)]
    return []


def _v3_trace() -> dict[str, Any]:
    return json.loads((FIXTURES / "resource_trace_config.json").read_text())["taskTrace"]


def test_every_schema_is_valid_and_its_references_resolve_locally() -> None:
    registry = _registry()
    for name, schema in _schemas().items():
        Draft202012Validator.check_schema(schema)
        resolver = registry.resolver(base_uri=schema["$id"])
        for reference in _references(schema):
            assert resolver.lookup(reference).contents is not None, (name, reference)


def test_backend_provider_configuration_validates_against_the_resolved_schema() -> None:
    java = resolve_configuration(_provider_request()).java_config
    _validator("ces-resolved-config-v2.schema.json").validate(java)


def test_resolved_schema_accepts_every_key_the_simulator_loads() -> None:
    java = deepcopy(resolve_configuration(_provider_request()).java_config)
    java["execution"]["networkBypassReplay"] = True
    java["network"]["applicationTransportOverhead"] = {"mode": "NONE"}
    java["network"]["transportProtocol"] = {
        "mode": "TCP_SLOW_START",
        "initialCongestionWindowBytes": 14600,
    }
    java["taskTrace"] = _v3_trace()
    _validator("ces-resolved-config-v2.schema.json").validate(java)


def test_scenario_schema_accepts_a_v3_task_trace() -> None:
    schema = _schemas()["ces-scenario-v2.schema.json"]
    trace_schema = schema["properties"]["config"]["properties"]["taskTrace"]
    Draft202012Validator(
        {"$id": schema["$id"], **trace_schema}, registry=_registry()
    ).validate(_v3_trace())
