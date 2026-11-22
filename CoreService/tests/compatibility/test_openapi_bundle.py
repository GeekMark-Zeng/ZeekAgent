"""The modular design contract must bundle into its distributed JSON copy."""

import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote

import pytest
import yaml

from tests.api.contracts import assert_design_schema

ENTRY = Path(__file__).parents[3] / "Docs/reference/api/openapi/openapi.yaml"


@lru_cache
def document(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def bundle(value, source: Path):
    if isinstance(value, str) and value.startswith("../openapi.yaml#"):
        return "#" + value.split("#", 1)[1]
    if isinstance(value, list):
        return [bundle(item, source) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if key in {"$ref", "x-json-event-schema"} and isinstance(item, str) and "#" in item:
            name, fragment = item.split("#", 1)
            assert not fragment or fragment.startswith("/"), f"Expected a JSON Pointer in {item}"
            if not name:
                result[key] = item
                continue
            target = (source.parent / name).resolve()
            if target == ENTRY.resolve():
                result[key] = "#" + fragment
                continue
            assert key == "$ref", (key, item)
            resolved = document(target)
            for part in fragment.lstrip("/").split("/"):
                resolved = resolved[unquote(part).replace("~1", "/").replace("~0", "~")]
            result.update(bundle(resolved, target))
        else:
            result[key] = bundle(item, source)
    return result


def test_modular_openapi_bundles_to_the_distributed_json_contract():
    expected = json.loads(ENTRY.with_suffix(".json").read_text(encoding="utf-8"))
    assert bundle(document(ENTRY), ENTRY) == expected


@pytest.mark.parametrize(
    "schema, path",
    [
        ("TurnCreate", ["components", "schemas", "TurnCreate", "examples", 0]),
        (
            "WorkspaceConfigurationPatch",
            [
                "paths",
                "/api/v1/workspaces/{workspace_id}/configuration",
                "patch",
                "requestBody",
                "content",
                "application/json",
                "example",
            ],
        ),
        (
            "Session",
            [
                "paths",
                "/api/v1/sessions",
                "post",
                "responses",
                "201",
                "content",
                "application/json",
                "example",
                "session",
            ],
        ),
        (
            "Session",
            [
                "paths",
                "/api/v1/sessions/{session_id}",
                "get",
                "responses",
                "200",
                "content",
                "application/json",
                "example",
            ],
        ),
        (
            "Session",
            [
                "paths",
                "/api/v1/sessions/{session_id}",
                "patch",
                "responses",
                "200",
                "content",
                "application/json",
                "example",
            ],
        ),
        (
            "TurnCreate",
            [
                "paths",
                "/api/v1/sessions/{session_id}/turns",
                "post",
                "requestBody",
                "content",
                "application/json",
                "example",
            ],
        ),
    ],
)
def test_conversation_examples_match_the_mode_free_public_contracts(schema, path):
    example = json.loads(ENTRY.with_suffix(".json").read_text(encoding="utf-8"))
    for part in path:
        example = example[part]
    assert_design_schema(schema, example)
