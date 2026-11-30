"""Generated harness wire schema invariants."""

from __future__ import annotations

from typing import Any

from ikaros_runtime.protocol.spec import protocol_manifest
from ikaros_runtime.protocol.wire_schema import WIRE_TYPES


def _references(schema: dict[str, Any]) -> set[str]:
    kind = schema["kind"]
    if kind == "ref":
        return {str(schema["name"])}
    if kind == "array":
        return _references(schema["items"])
    if kind == "union":
        references: set[str] = set()
        for option in schema["options"]:
            references.update(_references(option))
        return references
    if kind == "object":
        references = set()
        for field in schema["fields"].values():
            references.update(_references(field["schema"]))
        return references
    return set()


def test_wire_schema_references_resolve() -> None:
    for name, schema in WIRE_TYPES.items():
        assert _references(schema) <= set(WIRE_TYPES), name


def test_protocol_manifest_publishes_the_wire_schema() -> None:
    assert protocol_manifest()["wireTypes"] == WIRE_TYPES
    assert "RuntimeThreadSummary" in WIRE_TYPES
    assert "RuntimeAgentTreeResult" in WIRE_TYPES
    assert "RuntimeTurnHistory" in WIRE_TYPES
