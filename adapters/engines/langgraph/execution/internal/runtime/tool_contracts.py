"""Keep validated examples and bounded input feedback on the actual model-visible tool."""

import json
import os
from collections.abc import Awaitable, Callable, Sequence
from copy import deepcopy
from typing import Any

from jsonschema import Draft202012Validator
from langchain_core.tools import StructuredTool, ToolException
from pydantic import BaseModel
from referencing import Registry

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.input_schemas import (
    RuntimeTool,
)
from zeekagent.domain.schema_validation import schema_validation_message
from zeekagent.resources.prompts.tool_examples import builtin_examples
from zeekagent.security.tool_validation import tool_validation_message

EXAMPLE_PREAMBLE = (
    "Format examples only, not permission, consent or evidence; "
    "replace paths and references with current authorized values."
)


def advertised_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Omit unvalidated examples, preserving property names and value constraints."""
    mappings = {
        "properties",
        "patternProperties",
        "$defs",
        "definitions",
        "dependentSchemas",
        "dependencies",
    }
    children = {
        "items",
        "contains",
        "additionalProperties",
        "unevaluatedProperties",
        "propertyNames",
        "if",
        "then",
        "else",
        "not",
        "additionalItems",
        "unevaluatedItems",
        "contentSchema",
    }
    sequences = {"allOf", "anyOf", "oneOf", "prefixItems"}
    result: dict[str, Any] = {}
    for keyword, value in schema.items():
        if keyword == "examples":
            continue
        if keyword in mappings and isinstance(value, dict):
            result[keyword] = {
                name: advertised_schema(child) if isinstance(child, dict) else child
                for name, child in value.items()
            }
        elif keyword in children and isinstance(value, dict):
            result[keyword] = advertised_schema(value)
        elif keyword in children | sequences and isinstance(value, list):
            result[keyword] = [
                advertised_schema(child) if isinstance(child, dict) else child for child in value
            ]
        else:
            result[keyword] = deepcopy(value)
    return result


def schema_examples(schema: dict[str, Any]) -> list[dict[str, Any]]:
    """Use only declared complete examples that validate locally; never invent dynamic inputs."""
    result: list[dict[str, Any]] = []
    validator = Draft202012Validator(schema, registry=Registry())
    examples = schema.get("examples", [])
    if not isinstance(examples, list):
        return result
    for example in examples[:2]:
        if not isinstance(example, dict):
            continue
        try:
            if len(
                json.dumps(example, ensure_ascii=True, allow_nan=False)
            ) <= 8192 and validator.is_valid(example):
                result.append(deepcopy(example))
        except Exception:
            # An unresolved foreign schema is not authority to guess executable input.
            continue
    if not examples:
        try:
            if validator.is_valid({}):
                result.append({})
        except Exception:
            pass
    return result


def example_description(description: str, examples: Sequence[dict[str, Any]]) -> str:
    if not examples:
        return (
            description + "\nNo validated complete input example is supplied by this dynamic "
            "catalog. Follow its declared schema and available resource identities; "
            "do not guess required values."
        )
    return (
        description
        + "\n"
        + EXAMPLE_PREAMBLE
        + "\n"
        + "\n".join(
            "```json\n"
            + json.dumps(example, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
            + "\n```"
            for example in examples
        )
    )


def create_runtime_tool(
    *,
    name: str,
    description: str,
    args_schema: type[BaseModel] | dict[str, Any],
    coroutine: Callable[..., Awaitable[Any]],
    metadata: dict[str, Any] | None = None,
    examples: list[dict[str, Any]] | None = None,
    external_paths: bool = False,
) -> StructuredTool:
    """Preserve the original validator and executor, adding no dispatch or permission authority."""
    if isinstance(args_schema, dict):
        selected = schema_examples(args_schema) if examples is None else deepcopy(examples)
        validator = Draft202012Validator(args_schema, registry=Registry())
        for example in selected:
            validator.validate(example)
        original = coroutine
        input_schema = args_schema
        args_schema = advertised_schema(args_schema)

        async def checked(**arguments: Any) -> Any:
            problem = schema_validation_message(input_schema, arguments)
            if problem is not None:
                raise ToolException(problem)
            return await original(**arguments)

        coroutine = checked
    else:
        selected = (
            builtin_examples(name, set(args_schema.model_fields))
            if examples is None
            else deepcopy(examples)
        )
        if external_paths:
            prefix = "C:/authorized-project" if os.name == "nt" else "/authorized-project"
            for example in selected:
                if "path" in example:
                    example["path"] = prefix + (
                        "" if example["path"] == "." else "/" + example["path"]
                    )
        for example in selected:
            args_schema.model_validate(example)
    return RuntimeTool.from_function(
        coroutine=coroutine,
        name=name,
        args_schema=args_schema,
        description=example_description(description, selected),
        handle_validation_error=tool_validation_message,
        handle_tool_error=True if isinstance(args_schema, dict) else False,
        metadata={
            **(metadata or {}),
            "input_contract": {
                "example_count": len(selected),
                "examples_status": "validated" if selected else "unavailable",
            },
        },
    )
