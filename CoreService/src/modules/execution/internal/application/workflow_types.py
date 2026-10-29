"""Conservative schema inclusion for the bounded workflow schema profile."""

from typing import Any

from jsonschema import Draft202012Validator

from zeekagent.modules.execution.internal.application.workflow_schemas import invalid

Schema = dict[str, Any] | bool
ALL_TYPES = frozenset({"null", "boolean", "integer", "number", "string", "array", "object"})


def types(schema: Schema) -> frozenset[str]:
    if isinstance(schema, bool) or "type" not in schema:
        return ALL_TYPES
    value = schema["type"]
    result = frozenset([value] if isinstance(value, str) else value)
    return result | {"integer"} if "number" in result else result


def accepts(source: Schema, target: Schema) -> bool:
    """Prove inclusion; unsupported implications fail closed instead of coercing values."""
    if source is False or target is True or target == {}:
        return True
    if target is False:
        return False
    if source is True:
        source = {}
    assert isinstance(source, dict) and isinstance(target, dict)
    if "const" in source or "enum" in source:
        values = [source["const"]] if "const" in source else source["enum"]
        source_validator = Draft202012Validator(source)
        target_validator = Draft202012Validator(target)
        return all(
            target_validator.is_valid(value) for value in values if source_validator.is_valid(value)
        )
    if "const" in target or "enum" in target or not types(source) <= types(target):
        return False
    possible = types(source)
    if "string" in possible and not bounded(source, target, "minLength", "maxLength"):
        return False
    if possible & {"number", "integer"} and not numeric_bounds(source, target):
        return False
    if "array" in possible:
        if not bounded(source, target, "minItems", "maxItems"):
            return False
        if target.get("uniqueItems") and not source.get("uniqueItems"):
            if source.get("maxItems", float("inf")) > 1:
                return False
        if source.get("maxItems") != 0 and not accepts(
            source.get("items", True), target.get("items", True)
        ):
            return False
    if "object" in possible and not object_members(source, target):
        return False
    return True


def bounded(source: dict[str, Any], target: dict[str, Any], low: str, high: str) -> bool:
    return bool(
        source.get(low, 0) >= target.get(low, 0)
        and source.get(high, float("inf")) <= target.get(high, float("inf"))
    )


def numeric_bounds(source: dict[str, Any], target: dict[str, Any]) -> bool:
    for closed, exclusive, direction in (
        ("minimum", "exclusiveMinimum", 1),
        ("maximum", "exclusiveMaximum", -1),
    ):
        origin = max(
            [
                (source[key] * direction, key == exclusive)
                for key in (closed, exclusive)
                if key in source
            ],
            default=(float("-inf"), False),
        )
        required = max(
            [
                (target[key] * direction, key == exclusive)
                for key in (closed, exclusive)
                if key in target
            ],
            default=(float("-inf"), False),
        )
        if origin < required:
            return False
    return True


def object_members(source: dict[str, Any], target: dict[str, Any]) -> bool:
    source_properties = source.get("properties", {})
    target_properties = target.get("properties", {})
    source_extra = source.get("additionalProperties", True)
    target_extra = target.get("additionalProperties", True)
    if not set(target.get("required", [])) <= set(source.get("required", [])):
        return False
    for name in source_properties.keys() | target_properties.keys():
        if not accepts(
            source_properties.get(name, source_extra), target_properties.get(name, target_extra)
        ):
            return False
    return accepts(source_extra, target_extra)


def select(schema: Schema, parts: list[str], path: str) -> Schema:
    """Resolve a statically declared pointer; optional presence is checked at execution."""
    current = schema
    for part in parts:
        if not isinstance(current, dict):
            raise invalid("The binding traverses an undeclared value.", path)
        possible = types(current)
        if possible == {"object"}:
            properties = current.get("properties", {})
            if part in properties:
                current = properties[part]
            elif isinstance(current.get("additionalProperties"), dict):
                current = current["additionalProperties"]
            else:
                raise invalid("The binding references an undeclared object field.", path)
        elif possible == {"array"}:
            if not part.isascii() or not part.isdecimal() or str(int(part)) != part:
                raise invalid("Array bindings require a canonical nonnegative index.", path)
            if int(part) >= current.get("maxItems", float("inf")):
                raise invalid("The binding index exceeds the declared array bounds.", path)
            current = current.get("items", True)
        else:
            raise invalid("The binding traverses a scalar or ambiguous schema.", path)
    return current


def object_schema(properties: dict[str, Schema]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
