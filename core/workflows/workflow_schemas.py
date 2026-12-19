"""Bounded local expansion of the confirmed workflow JSON Schema subset."""

from typing import Any
from urllib.parse import unquote

from jsonschema import Draft202012Validator, SchemaError

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.schema_validation import schema_validation_message

ANNOTATIONS = {"title", "description", "default", "examples", "$schema"}
KEYWORDS = ANNOTATIONS | {
    "$ref",
    "$defs",
    "type",
    "properties",
    "required",
    "additionalProperties",
    "items",
    "minItems",
    "maxItems",
    "uniqueItems",
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "enum",
    "const",
}


def invalid(message: str, path: str) -> ServiceError:
    return ServiceError(ErrorCode.INVALID_WORKFLOW, message, 422, details={"path": path})


def pointer_parts(pointer: str) -> list[str]:
    if not pointer.startswith("/"):
        raise ValueError("A JSON Pointer must start with a slash.")
    parts = pointer[1:].split("/")
    for part in parts:
        position = 0
        while position < len(part):
            if part[position] == "~":
                if position + 1 == len(part) or part[position + 1] not in "01":
                    raise ValueError("Invalid JSON Pointer escape.")
                position += 1
            position += 1
    return [part.replace("~1", "/").replace("~0", "~") for part in parts]


class SchemaProfile:
    def __init__(self, definitions: dict[str, Any], max_depth: int, max_items: int) -> None:
        self.definitions = definitions
        self.max_depth = max_depth
        self.remaining = max_items

    def resolve(self, schema: dict[str, Any], path: str) -> dict[str, Any]:
        root = {**schema, "$defs": {**self.definitions, **schema.get("$defs", {})}}
        try:
            Draft202012Validator.check_schema(root)
        except SchemaError as error:
            raise invalid("A workflow JSON Schema is malformed.", path) from error
        result = self._walk(root, root, frozenset(), path, 0)
        assert isinstance(result, dict)
        return result

    def _walk(
        self,
        schema: Any,
        root: dict[str, Any],
        active: frozenset[int],
        path: str,
        depth: int,
    ) -> Any:
        self.remaining -= 1
        if depth > self.max_depth or self.remaining < 0:
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE, "Workflow schema expansion exceeded its limit.", 413
            )
        if isinstance(schema, bool):
            return schema
        if not isinstance(schema, dict):
            raise invalid("Expected a JSON Schema object.", path)
        if id(schema) in active:
            raise invalid("Recursive workflow schemas are not supported.", path)
        active = active | {id(schema)}
        unsupported = set(schema) - KEYWORDS
        if unsupported:
            raise invalid("Unsupported workflow schema keyword: " + sorted(unsupported)[0], path)
        if "$schema" in schema and schema["$schema"] not in {
            "https://json-schema.org/draft/2020-12/schema",
            "https://json-schema.org/draft/2020-12/schema#",
        }:
            raise invalid("Workflow schemas must use Draft 2020-12.", path)
        for name, definition in schema.get("$defs", {}).items():
            self._walk(definition, root, active, path + "/$defs/" + name, depth + 1)
        if "$ref" in schema:
            if set(schema) - ANNOTATIONS - {"$ref", "$defs"}:
                raise invalid(
                    "Combining a reference with constraint siblings is not supported.", path
                )
            reference = schema["$ref"]
            if not isinstance(reference, str) or not reference.startswith("#"):
                raise invalid("Workflow schemas cannot load remote or file references.", path)
            target: Any = root
            try:
                for part in pointer_parts(unquote(reference[1:])) if reference != "#" else []:
                    target = target[part]
            except (ValueError, KeyError, TypeError):
                raise invalid("The local workflow schema reference does not exist.", path) from None
            resolved = self._walk(target, root, active, path + "/$ref", depth + 1)
            if not isinstance(resolved, dict):
                raise invalid("A workflow reference must resolve to a schema object.", path)
            return {
                **resolved,
                **{key: value for key, value in schema.items() if key in ANNOTATIONS},
            }
        result = {}
        for key, value in schema.items():
            if key == "$defs":
                continue
            if key == "properties":
                result[key] = {
                    name: self._walk(child, root, active, path + "/properties/" + name, depth + 1)
                    for name, child in value.items()
                }
            elif key in {"items", "additionalProperties"}:
                result[key] = self._walk(value, root, active, path + "/" + key, depth + 1)
            else:
                result[key] = value
        return result


def validate_value(schema: dict[str, Any], value: Any, path: str) -> None:
    problem = schema_validation_message(schema, value, path=path)
    if problem is not None:
        raise invalid("The value does not match its workflow schema. " + problem, path)
