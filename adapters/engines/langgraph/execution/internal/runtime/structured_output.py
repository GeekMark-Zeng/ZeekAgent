"""Choose native structured-output strategies for each actual model candidate."""

import importlib
from collections.abc import Awaitable, Callable
from contextlib import suppress
from copy import deepcopy
from typing import Any

from jsonschema import Draft202012Validator
from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.structured_output import ProviderStrategy, ToolStrategy
from pydantic import BaseModel

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.input_schemas import (
    model_schema,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.validated_json import (
    validated_json,
)
from zeekagent.adapters.models.api.sdk_error_details import safe_error_details
from zeekagent.domain.agent_reports import AgentReport, require_completion_answer
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.ports.api.threads import joined_thread

from .conditional_schema import object_variants
from .model_contract_diagnostics import (
    observe_output_contract,
)


class StructuredResultSchema:
    def __init__(self, schema: type[BaseModel] | dict[str, Any]) -> None:
        self.model = None if isinstance(schema, dict) else schema
        self.schema = deepcopy(schema) if isinstance(schema, dict) else model_schema(schema)
        if self.model is not None and issubclass(self.model, AgentReport):
            require_completion_answer(self.schema)
        self.name = str(self.schema.get("title", "response_format"))

    def validate(self, value: Any) -> dict[str, Any]:
        if self.model is not None:
            return self.model.model_validate(value).model_dump(mode="json")
        if not isinstance(value, dict) or not Draft202012Validator(self.schema).is_valid(value):
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "The model result does not match its structured output schema.",
                422,
            )
        return deepcopy(value)


async def report_only_response(
    request: ModelRequest[Any],
    handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    schema: type[BaseModel],
    *,
    restrict_schema: Callable[[dict[str, Any]], None] | None = None,
) -> ModelResponse[Any]:
    """Consume a correction result locally without changing graph-bound output tool names."""
    request = request.override(tools=[])
    output = StructuredOutputFormat(schema, repair_locally=False)
    if restrict_schema:
        # Constrain this request's provider view. Keep the canonical validator and
        # all evidence guards even for providers with no native schema support.
        restrict_schema(output.schema)
    if (request.model.profile or {}).get("tool_calling") is True:
        result = output.result_schema
        return await validated_json(
            request,
            handler,
            result.schema,
            json_mode=False,
            report_recovery=True,
            result_tool=True,
            validate=result.validate,
        )
    return await output.awrap_model_call(request, handler)


class StructuredOutputFormat(AgentMiddleware[AgentState[Any], Any]):
    def __init__(
        self,
        schema: type[BaseModel] | dict[str, Any],
        *,
        prefer_tool: bool = False,
        repair_locally: bool = True,
        job_result_tool: bool = False,
    ) -> None:
        self.result_schema = StructuredResultSchema(schema)
        self.schema = self.result_schema.schema
        self.prefer_tool = prefer_tool
        self.repair_locally = repair_locally
        self.job_result_tool = job_result_tool
        self._provider_strategies: dict[bool, ProviderStrategy[Any] | None] = {}

    def _prepare_provider_strategy(self, variants: bool) -> ProviderStrategy[Any] | None:
        # LangChain checks this optional integration even for native Anthropic output.
        # Complete its cold import off the service loop before binding the actual model.
        with suppress(ImportError):
            importlib.import_module("langchain_openai.chat_models.base")
        schema = object_variants(self.schema) if variants else self.schema
        return ProviderStrategy(schema, strict=True) if schema is not None else None

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        profile = request.model.profile or {}
        capabilities = (request.model.metadata or {}).get("zeek_capabilities")
        if isinstance(capabilities, dict) and not capabilities.get("native_schema"):
            if not (
                self.prefer_tool
                and capabilities.get("forced_tools")
                and profile.get("tool_calling")
            ):
                return await validated_json(
                    request,
                    handler,
                    self.schema,
                    json_mode=capabilities.get("json_mode") is True,
                    report_recovery=not self.repair_locally,
                    result_tool=profile.get("tool_calling") is True
                    and (
                        (self.job_result_tool and not request.tools)
                        or (self.prefer_tool and not self.repair_locally)
                    ),
                    validate=self.result_schema.validate,
                )
        prefer_tool = self.prefer_tool and (
            not isinstance(capabilities, dict) or capabilities.get("forced_tools") is True
        )
        if prefer_tool and profile.get("tool_calling") is True:
            strategy: Any = ToolStrategy(self.schema, handle_errors=False)
        elif profile.get("structured_output") is True:
            variants = (
                isinstance(capabilities, dict)
                and capabilities.get("requires_object_variants") is True
            )
            if variants not in self._provider_strategies:
                self._provider_strategies[variants] = await joined_thread(
                    self._prepare_provider_strategy, variants
                )
            strategy = self._provider_strategies[variants]
            if strategy is None:
                return await validated_json(
                    request,
                    handler,
                    self.schema,
                    json_mode=False,
                    report_recovery=not self.repair_locally,
                    validate=self.result_schema.validate,
                )
        elif profile.get("tool_calling") is True:
            strategy = ToolStrategy(self.schema, handle_errors=False)
        else:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "This stage requires structured output or tool calling support.",
                422,
            )
        with observe_output_contract(strategy):
            try:
                response = await handler(request.override(response_format=strategy))
            except Exception as error:
                details = safe_error_details(error)
                if details.get("http_status") not in {400, 422} or not (
                    details.get("reason") in {"unsupported_tool_choice", "invalid_json_schema"}
                    or details.get("reason") == "unsupported_parameter"
                    and details.get("parameter") in {"response_format", "strict", "tool_choice"}
                ):
                    raise
            else:
                if response.structured_response is None:
                    return response
                try:
                    validated = self.result_schema.validate(response.structured_response)
                except (ValueError, ServiceError):
                    if not self.repair_locally:
                        return response
                    return await validated_json(
                        request,
                        handler,
                        self.schema,
                        json_mode=False,
                        report_recovery=False,
                        validate=self.result_schema.validate,
                        initial_response=response,
                    )
                return ModelResponse(result=response.result, structured_response=validated)
        return await validated_json(
            request,
            handler,
            self.schema,
            json_mode=False,
            report_recovery=not self.repair_locally,
            validate=self.result_schema.validate,
        )
