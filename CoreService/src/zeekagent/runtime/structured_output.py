"""Choose native structured-output strategies for each actual model candidate."""

from collections.abc import Awaitable, Callable
from copy import deepcopy
from typing import Any

from jsonschema import Draft202012Validator
from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.structured_output import ProviderStrategy, ToolStrategy
from pydantic import BaseModel

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.runtime.model_contract_diagnostics import observe_output_contract


class StructuredResultSchema:
    def __init__(self, schema: type[BaseModel] | dict[str, Any]) -> None:
        self.model = None if isinstance(schema, dict) else schema
        self.schema = deepcopy(schema) if isinstance(schema, dict) else schema.model_json_schema()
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


class StructuredOutputFormat(AgentMiddleware[AgentState[Any], Any]):
    def __init__(self, schema: type[BaseModel] | dict[str, Any]) -> None:
        self.schema = StructuredResultSchema(schema).schema

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        profile = request.model.profile or {}
        if profile.get("structured_output") is True:
            strategy: Any = ProviderStrategy(self.schema, strict=True)
        elif profile.get("tool_calling") is True:
            strategy = ToolStrategy(self.schema, handle_errors=False)
        else:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "This stage requires structured output or tool calling support.",
                422,
            )
        with observe_output_contract(strategy):
            return await handler(request.override(response_format=strategy))
