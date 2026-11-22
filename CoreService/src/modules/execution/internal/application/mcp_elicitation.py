"""Project native MCP interrupts into durable questions and validate their JSON answers."""

import json
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, cast

from jsonschema import Draft202012Validator
from langgraph.types import Interrupt
from pydantic import JsonValue
from referencing import Registry

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import UserInput
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import canonical_json, content_digest

if TYPE_CHECKING:
    from zeekagent.modules.execution.internal.application.run_inputs import RunInputService
    from zeekagent.modules.storage.api.transactions import Transaction


async def publish_questions(
    inputs: "RunInputService",
    run: Run,
    interrupts: Iterable[Interrupt],
    *,
    recovery: bool = False,
    within: "Transaction | None" = None,
) -> None:
    for item in interrupts:
        if not isinstance(item.value, dict) or item.value.get("type") != "mcp_elicitation":
            continue
        await inputs.request_question(
            run.id,
            run.generation,
            "The MCP server requests input. Reply with JSON matching "
            "x-zeek-mcp-resume-schema; use decline or cancel to refuse.\n"
            + canonical_json(item.value),
            input_schema(item.value),
            "mcp_elicitation",
            request_key=question_key(item.id),
            recovery=recovery,
            within=within,
        )


def question_key(interrupt_id: str) -> str:
    return "mcp:" + interrupt_id


def question_id(run_id: str, generation: int, interrupt_id: str) -> str:
    return "question_" + content_digest([run_id, generation, question_key(interrupt_id)])[7:39]


def resume_schema(payload: dict[str, Any]) -> dict[str, Any]:
    requests = payload.get("requests")
    if not isinstance(requests, list) or not 1 <= len(requests) <= 100:
        raise ValueError("Invalid MCP elicitation request count.")
    properties = {}
    for request in requests:
        key = request["key"]
        if not isinstance(key, str) or key in properties:
            raise ValueError("MCP elicitation request keys must be unique strings.")
        accepted: dict[str, Any] = {
            "type": "object",
            "properties": {"action": {"const": "accept"}},
            "required": ["action"],
            "additionalProperties": False,
        }
        if request["mode"] == "form":
            schema = request["requested_schema"]
            Draft202012Validator.check_schema(schema)
            accepted["properties"]["content"] = {
                **schema,
                "$id": "urn:zeek:mcp-form:" + content_digest(schema)[7:],
            }
            accepted["required"].append("content")
        elif request["mode"] != "url":
            raise ValueError("Unsupported MCP elicitation mode.")
        properties[key] = {
            "oneOf": [
                accepted,
                {
                    "type": "object",
                    "properties": {"action": {"enum": ["decline", "cancel"]}},
                    "required": ["action"],
                    "additionalProperties": False,
                },
            ]
        }
    return {
        "type": "object",
        "required": ["responses"],
        "additionalProperties": False,
        "properties": {
            "responses": {
                "type": "object",
                "properties": properties,
                "required": list(properties),
                "additionalProperties": False,
            }
        },
    }


def input_schema(payload: dict[str, Any]) -> dict[str, JsonValue]:
    return cast(
        dict[str, JsonValue],
        {
            "type": "object",
            "required": ["content_blocks"],
            "properties": {
                "content_blocks": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 1,
                    "items": {
                        "type": "object",
                        "required": ["type", "text"],
                        "properties": {
                            "type": {"const": "text"},
                            "text": {"type": "string", "minLength": 1, "maxLength": 16384},
                        },
                    },
                },
                "attachments": {"maxItems": 0},
                "mentioned_agents": {"maxItems": 0},
                "selected_skill_ids": {"maxItems": 0},
            },
            "x-zeek-mcp-resume-schema": resume_schema(payload),
        },
    )


def answer(schema: dict[str, Any], value: UserInput) -> JsonValue:
    try:

        def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, item in pairs:
                if key in result:
                    raise ValueError("Duplicate response key.")
                result[key] = item
            return result

        text = "\n".join(block.text for block in value.content_blocks if block.type == "text")
        decoded = json.loads(text, object_pairs_hook=unique)
        canonical_json(decoded)
        Draft202012Validator(schema["x-zeek-mcp-resume-schema"], registry=Registry()).validate(
            decoded
        )
        return cast(JsonValue, decoded)
    except Exception as error:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "Answer the MCP question with valid JSON matching its response schema.",
            422,
        ) from error
