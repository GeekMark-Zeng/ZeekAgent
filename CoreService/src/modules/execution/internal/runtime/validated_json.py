"""Validate final JSON locally when native structured-output combinations are unavailable."""

import json
from collections.abc import Awaitable, Callable
from typing import Any, cast

from jsonschema import Draft202012Validator
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain.agents.structured_output import ToolStrategy
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from pydantic import ValidationError

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.api.sdk_error_details import safe_error_details
from zeekagent.modules.execution.internal.runtime.model_contract_diagnostics import (
    LOCAL_JSON_INSTRUCTION,
    observe_local_output_contract,
    observe_output_contract,
)


async def validated_json(
    request: ModelRequest[Any],
    handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    schema: dict[str, Any],
    *,
    json_mode: bool,
    report_recovery: bool,
    report_tool: bool = False,
    validate: Callable[[Any], dict[str, Any]] | None = None,
    initial_response: ModelResponse[Any] | None = None,
) -> ModelResponse[Any]:
    validator = Draft202012Validator(schema)
    name = str(schema.get("title", "response_format"))
    report_tool = report_tool and report_recovery
    directive = HumanMessage(
        content=(
            f"Call {name} once with only the fields requested, based on the recorded evidence. "
            "No execution tools are available."
            if report_tool and not request.tools
            else f"Use the available execution tools only when needed. When the assigned work is "
            f"concluded, call {name} once with the complete observed report. It returns data "
            "to the coordinator and has no execution authority. Preserve every requirement, "
            "finding, limitation and actual receipt. Do not repeat source code or tool logs "
            "in the report; cite the relevant evidence and explain its coverage."
            if report_tool
            else LOCAL_JSON_INSTRUCTION
            + json.dumps(schema, ensure_ascii=True, separators=(",", ":"))
        )
    )
    settings = dict(request.model_settings)
    if report_tool:
        # Automatic tool choice is supported even when reasoning models reject forced tools
        # or native JSON schemas. This result channel is consumed here, never dispatched.
        json_mode = False
        settings.pop("response_format", None)
    tools = list(request.tools)
    if report_tool:
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": "Return the completed task report; no action is executed.",
                    "parameters": schema,
                },
            }
        )
    if json_mode:
        settings["response_format"] = {"type": "json_object"}
    prepared = request.override(
        response_format=None,
        tools=tools,
        tool_choice="auto" if tools else None,
        model_settings=settings,
        messages=[*request.messages, directive],
    )
    # The report middleware owns its existing evidence-preserving formatting retries.
    attempts = 1 if report_recovery else 3
    for attempt in range(attempts):
        try:
            if attempt == 0 and initial_response is not None:
                response = initial_response
            else:
                with (
                    observe_output_contract(ToolStrategy(schema, handle_errors=False))
                    if report_tool
                    else observe_local_output_contract(name)
                ):
                    response = await handler(prepared)
        except Exception as error:
            details = safe_error_details(error)
            if (
                not json_mode
                or details.get("http_status") not in {400, 422}
                or not (
                    details.get("reason") == "invalid_json_schema"
                    or details.get("reason") == "unsupported_parameter"
                    and details.get("parameter") == "response_format"
                )
            ):
                raise
            json_mode = False
            settings = {
                key: value
                for key, value in prepared.model_settings.items()
                if key != "response_format"
            }
            prepared = prepared.override(model_settings=settings)
            with observe_local_output_contract(str(schema.get("title", "response_format"))):
                response = await handler(prepared)
        output = next(
            (item for item in reversed(response.result) if isinstance(item, AIMessage)), None
        )
        report_calls = (
            [call for call in output.tool_calls if call["name"] == schema.get("title")]
            if output
            else []
        )
        if output is not None and (output.tool_calls or output.invalid_tool_calls):
            if len(report_calls) != 1 or len(output.tool_calls) != 1 or output.invalid_tool_calls:
                if attempt == 0 and (request.tools or report_recovery):
                    return response
                raise ServiceError(
                    ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                    "Formatting recovery returned an execution tool call; no tool was executed.",
                    422,
                    details={"reason": "unexpected_format_tool_call"},
                )
        feedback = ""
        try:
            text = output.text.strip() if output is not None else ""
            if text.startswith("```json\n") and text.endswith("\n```"):
                text = text[8:-4]
            candidate = (
                response.structured_response
                if attempt == 0 and initial_response is not None
                else report_calls[0]["args"]
                if report_calls
                else json.loads(text)
            )
            if not isinstance(candidate, dict) or not validator.is_valid(candidate):
                raise ValueError("The structured reply does not satisfy its schema.")
            if validate is not None:
                candidate = validate(candidate)
            messages = list(response.result)
            if report_calls:
                messages.append(
                    ToolMessage(
                        content="Structured result validated locally.",
                        tool_call_id=report_calls[0]["id"],
                    )
                )
            return ModelResponse(result=messages, structured_response=candidate)
        except (ValueError, TypeError) as error:
            if report_recovery:
                return response
            if attempt + 1 == attempts:
                break
            if isinstance(error, ValidationError):
                fields = [
                    ".".join(str(part) for part in item["loc"]) or "result"
                    for item in error.errors(include_input=False, include_context=False)[:8]
                ]
                feedback = " Invalid fields: " + ", ".join(fields) + "."
        prepared = prepared.override(
            tools=[],
            tool_choice=None,
            messages=[
                *prepared.messages,
                *cast(list[AnyMessage], response.result),
                HumanMessage(
                    content=(
                        "The final JSON was invalid. Correct only its format and schema. "
                        "Keep all original constraints and facts. No execution tools are available."
                        + feedback
                    )
                ),
            ],
        )
    raise ServiceError(
        ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
        "The model did not return a schema-valid result after two formatting retries. "
        "Progress is retained; no completed tool operation was repeated.",
        422,
        details={"reason": "structured_validation_failed", "formatting_retries": 2},
    )
