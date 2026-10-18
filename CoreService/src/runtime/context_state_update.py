"""Persist projected model input with native reducers while retaining the fresh response."""

from typing import Any

from langchain.agents.middleware.types import ExtendedModelResponse, ModelResponse
from langchain_core.messages import AnyMessage, RemoveMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.types import Command


def replace_model_context(
    response: ModelResponse[Any],
    messages: list[AnyMessage],
    *,
    updates: dict[str, Any] | None = None,
) -> ExtendedModelResponse[Any]:
    return ExtendedModelResponse(
        model_response=response,
        command=Command(
            update={
                **(updates or {}),
                "messages": [
                    RemoveMessage(id=REMOVE_ALL_MESSAGES),
                    *messages,
                    *response.result,
                ],
            }
        ),
    )
