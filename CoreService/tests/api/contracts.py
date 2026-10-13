"""Validate concrete responses against the reviewed design specification."""

import json
from functools import cache
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012


@cache
def _registry() -> Registry:
    spec = json.loads(
        (Path(__file__).parents[3] / "Docs/reference/api/openapi/openapi.json").read_text(
            encoding="utf-8"
        )
    )
    return Registry().with_resource(
        "urn:zeek:design", Resource.from_contents(spec, default_specification=DRAFT202012)
    )


def assert_design_schema(name: str, value: object) -> None:
    Draft202012Validator(
        {"$ref": f"urn:zeek:design#/components/schemas/{name}"},
        registry=_registry(),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    ).validate(value)
