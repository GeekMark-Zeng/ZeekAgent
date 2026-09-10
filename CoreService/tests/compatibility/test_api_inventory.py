"""The exported API must preserve the reviewed routes and client invocation contract."""

import json
from pathlib import Path

from zeekagent.api.app import create_app

METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}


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


def test_every_reviewed_operation_has_the_same_client_invocation_contract():
    specification = json.loads(
        (Path(__file__).parents[2] / "docs/api/openapi/openapi.json").read_text(encoding="utf-8")
    )
    expected = invocation_contract(specification)
    actual = invocation_contract(create_app(start_executor=False).openapi())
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
