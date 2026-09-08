"""Choose native structured-output strategies for each actual model candidate."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.structured_output import ProviderStrategy, ToolStrategy
from pydantic import BaseModel

from zeekagent.domain.errors import ErrorCode, ServiceError


class StructuredOutputFormat(AgentMiddleware[AgentState[Any], Any]):
    def __init__(self, schema: type[BaseModel]) -> None:
        self.schema = schema.model_json_schema()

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
        return await handler(request.override(response_format=strategy))
