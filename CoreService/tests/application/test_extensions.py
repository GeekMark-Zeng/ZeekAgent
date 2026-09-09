"""The reserved extension API is deterministic, namespaced, and never activates code."""

from importlib.metadata import EntryPoint

import pytest
from pydantic import ValidationError

from zeekagent.extensions import ENTRY_POINT_GROUP, ExtensionManifest, ExtensionRegistry, discover


def manifest(namespace="example"):
    return ExtensionManifest.model_validate(
        {
            "namespace": namespace,
            "contributions": [
                {
                    "kind": kind,
                    "name": "build",
                    "description": "Example contribution",
                    "input_schema": {"type": "object"},
                }
                for kind in ("tool", "agent_mode", "command", "workflow_node")
            ],
        }
    )


def test_registry_preserves_all_four_kinds_and_isolates_mutable_declarations():
    registry = ExtensionRegistry()
    declaration = manifest()
    keys = registry.register(declaration)
    assert len(keys) == 4
    assert set(registry.list("command")) == {"extension:example/command/build"}
    declaration.contributions[0].input_schema["type"] = "string"
    read = registry.get(keys[0])
    assert read.input_schema == {"type": "object"}
    read.input_schema.clear()
    assert registry.get(keys[0]).input_schema == {"type": "object"}
    assert len(registry.register(manifest("another"))) == 4
    assert len(registry.list()) == 8


def test_duplicate_contributions_fail_atomically_and_cannot_replace_namespaces():
    registry = ExtensionRegistry()
    invalid = manifest()
    invalid.contributions.append(invalid.contributions[0])
    with pytest.raises(ValueError, match="more than once"):
        registry.register(invalid)
    assert registry.list() == {}
    registry.register(manifest())
    with pytest.raises(ValueError, match="already registered"):
        registry.register(manifest())
    assert len(registry.list()) == 4


def test_discovery_reads_metadata_without_importing_entry_point_targets():
    entries = [
        EntryPoint(name="second", value="nonexistent_second:register", group=ENTRY_POINT_GROUP),
        EntryPoint(name="first", value="nonexistent_first:register", group=ENTRY_POINT_GROUP),
        EntryPoint(name="unrelated", value="nonexistent_other:register", group="other"),
    ]
    found = discover(lambda: entries)
    assert [item.name for item in found] == ["first", "second"]
    assert found[0].target == "nonexistent_first:register"
    assert all(item.distribution is None for item in found)


def test_unsupported_extension_api_version_is_rejected():
    declaration = manifest().model_dump()
    declaration["api_version"] = 2
    with pytest.raises(ValidationError):
        ExtensionManifest.model_validate(declaration)
