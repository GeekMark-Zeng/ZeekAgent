"""The exported API must preserve the reviewed routes and client invocation contract."""

import json
from pathlib import Path

import pytest

from zeekagent.modules.service.bootstrap import create_app

METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}


@pytest.fixture(scope="module")
def specifications():
    design = json.loads(
        (Path(__file__).parents[3] / "Docs/reference/api/openapi/openapi.json").read_text(
            encoding="utf-8"
        )
    )
    return design, create_app(start_executor=False).openapi()


def dereference(value, specification):
    while "$ref" in value:
        reference = value["$ref"]
        assert reference.startswith("#/"), reference
        value = specification
        for name in reference[2:].split("/"):
            value = value[name.replace("~1", "/").replace("~0", "~")]
    return value


def invocation_contract(specification):
    contract = {}
    for path, reference in specification["paths"].items():
        item = dereference(reference, specification)
        for method in METHODS & item.keys():
            operation = dereference(item[method], specification)
            parameters = {}
            for reference in [*item.get("parameters", []), *operation.get("parameters", [])]:
                parameter = dereference(reference, specification)
                name = parameter["name"]
                if parameter["in"] == "header":
                    name = name.lower()
                parameters[parameter["in"], name] = parameter.get("required", False)
            body = dereference(operation.get("requestBody", {}), specification)
            contract[method, path] = {
                "operation_id": operation["operationId"],
                "parameters": parameters,
                "body_required": body.get("required", False),
                "body_media": set(body.get("content", {})),
                "success_media": {
                    status: set(dereference(response, specification).get("content", {}))
                    for status, response in operation["responses"].items()
                    if status.startswith("2")
                },
            }
    return contract


def test_every_reviewed_operation_has_the_same_client_invocation_contract(specifications):
    design, runtime = specifications
    expected = invocation_contract(design)
    actual = invocation_contract(runtime)
    assert actual.keys() == expected.keys()
    differences = {
        f"{method.upper()} {path}": {
            "design": expected[method, path],
            "runtime": actual[method, path],
        }
        for method, path in expected
        if expected[method, path] != actual[method, path]
    }
    assert not differences, differences


def json_types(schema, specification):
    schema = dereference(schema, specification)
    kind = schema.get("type")
    if kind is not None:
        return set(kind if isinstance(kind, list) else [kind])
    values = schema.get("enum", [schema["const"]] if "const" in schema else [])
    if values:
        kinds = {
            type(None): "null",
            str: "string",
            bool: "boolean",
            int: "integer",
            float: "number",
        }
        return {kinds[type(value)] for value in values}
    result = set()
    for alternative in schema.get("anyOf", schema.get("oneOf", [])):
        result |= json_types(alternative, specification)
    return result


def test_shared_named_models_document_actual_fields_and_match_basic_json_types(specifications):
    design, runtime = specifications
    actual = runtime["components"]["schemas"]
    expected = design["components"]["schemas"]
    differences = []
    for name in sorted(actual.keys() & expected.keys()):
        left = dereference(expected[name], design).get("properties", {})
        right = dereference(actual[name], runtime).get("properties", {})
        if right.keys() - left.keys():
            differences.append((name, "undocumented fields", sorted(right.keys() - left.keys())))
        for field in sorted(left.keys() & right.keys()):
            declared = json_types(left[field], design)
            exported = json_types(right[field], runtime)
            if declared and exported and declared != exported:
                differences.append((name + "." + field, declared, exported))
    assert not differences, differences
