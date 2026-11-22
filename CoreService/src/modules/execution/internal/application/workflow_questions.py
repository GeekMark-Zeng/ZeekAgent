"""Persist workflow interrupts as typed user inputs without granting tool permissions."""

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
from zeekagent.modules.capabilities.web.api.web_content import response_value

if TYPE_CHECKING:
    from zeekagent.modules.execution.internal.application.run_inputs import RunInputService
    from zeekagent.modules.storage.api.transactions import Transaction

KINDS = frozenset({"workflow_approval", "workflow_node_pause", "workflow_loop_limit"})


def question_id(run_id: str, generation: int, interrupt_id: str) -> str:
    return "question_" + content_digest([run_id, generation, "workflow:" + interrupt_id])[7:39]


def resume_schema(payload: dict[str, Any]) -> dict[str, Any]:
    if payload["type"] == "workflow_approval":
        return cast(dict[str, Any], payload["response_schema"])
    alternatives = []
    for action in payload["actions"]:
        properties = {"action": {"const": action}}
        required = ["action"]
        if action == "replace":
            properties["output"] = payload["response_schema"]
            required.append("output")
        alternatives.append(
            {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            }
        )
    return {"oneOf": alternatives}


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
            "x-zeek-workflow-resume-schema": resume_schema(payload),
        },
    )


def answer(schema: dict[str, Any], value: UserInput) -> JsonValue:
    try:
        text = "\n".join(block.text for block in value.content_blocks if block.type == "text")
        decoded = response_value(text.encode("utf-8"))
        Draft202012Validator(schema["x-zeek-workflow-resume-schema"], registry=Registry()).validate(
            decoded
        )
        return cast(JsonValue, decoded)
    except Exception as error:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "Answer the workflow question with JSON matching its response schema.",
            422,
        ) from error


async def publish_questions(
    inputs: "RunInputService",
    run: Run,
    interrupts: Iterable[Interrupt],
    *,
    recovery: bool = False,
    within: "Transaction | None" = None,
) -> None:
    for item in interrupts:
        if not isinstance(item.value, dict) or item.value.get("type") not in KINDS:
            continue
        await inputs.request_question(
            run.id,
            run.generation,
            str(item.value.get("prompt", "The workflow requires a decision."))
            + "\n"
            + canonical_json(item.value),
            input_schema(item.value),
            "workflow",
            request_key="workflow:" + item.id,
            recovery=recovery,
            within=within,
        )
