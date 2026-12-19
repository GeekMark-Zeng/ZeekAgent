"""Bounded, value-free diagnostics for local JSON Schema validation."""

import json
from itertools import islice
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry


def schema_validation_message(
    schema: dict[str, Any], value: Any, *, path: str = "arguments"
) -> str | None:
    """Describe local JSON Schema failures without echoing data or retrieving foreign references."""
    try:
        errors = list(
            islice(Draft202012Validator(schema, registry=Registry()).iter_errors(value), 9)
        )
    except Exception:
        return (
            "The declared input schema could not be resolved locally. Refresh or repair the "
            "tool/workflow catalog; do not guess arguments or retry unchanged input."
        )
    if not errors:
        return None
    lines = []
    for error in errors[:8]:
        location = path + "".join("." + str(part) for part in error.absolute_path)
        constraint = error.validator
        if constraint == "required" and isinstance(error.instance, dict):
            missing = [name for name in error.validator_value if name not in error.instance]
            message = "Missing required fields: " + ", ".join(str(name) for name in missing[:4])
        elif constraint == "type":
            message = "Expected JSON type: " + str(error.validator_value)
        elif constraint == "additionalProperties":
            message = "Remove fields not declared by this object's schema."
            properties = error.schema.get("properties", {})
            if isinstance(properties, dict):
                names = ", ".join(json.dumps(name) for name in list(properties)[:8])
                message += " Declared fields: " + (names or "(none)")
                message += " (more fields in schema)." if len(properties) > 8 else "."
            if error.schema.get("patternProperties"):
                message += " Keys may also match the declared patternProperties."
        elif constraint in {"enum", "const", "pattern", "format"}:
            message = f"Use a value matching the schema's {constraint} constraint."
        elif constraint in {
            "minimum",
            "maximum",
            "exclusiveMinimum",
            "exclusiveMaximum",
            "minLength",
            "maxLength",
            "minItems",
            "maxItems",
            "minProperties",
            "maxProperties",
        }:
            message = f"Required constraint: {constraint}={error.validator_value}."
        elif constraint == "uniqueItems":
            message = "Array items must be unique."
        else:
            message = f"The value must satisfy the schema's {constraint} constraint."
        line = f"- {location[:160]}: {message[:512]}"
        if line not in lines:
            lines.append(line)
    if len(errors) > 8:
        lines.append("- Additional schema errors omitted.")
    return (
        "Schema validation failed:\n"
        + "\n".join(lines)
        + "\nCorrect the value to match the declared schema."
    )
