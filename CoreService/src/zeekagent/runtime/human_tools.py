"""Durable questions backed by native LangGraph interrupts."""

from typing import Annotated, Any

from langgraph.types import interrupt
from pydantic import Field

from zeekagent.application.run_inputs import RunInputService
from zeekagent.domain.models import StrictModel


class AskUserInput(StrictModel):
    prompt: Annotated[str, Field(min_length=1, max_length=4000)]
    options: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=list, max_length=20
    )


async def ask_user(
    inputs: RunInputService,
    run_id: str,
    generation: int,
    logical_key: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    request = AskUserInput.model_validate(arguments)
    identifier = await inputs.request_question(
        run_id,
        generation,
        request.prompt,
        {
            "type": "object",
            "required": ["content_blocks"],
            "properties": {
                "attachments": {"type": "array", "maxItems": 0},
                "mentioned_agents": {"type": "array", "maxItems": 0},
                "content_blocks": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 1,
                    "items": {
                        "type": "object",
                        "required": ["type", "text"],
                        "properties": {
                            "type": {"const": "text"},
                            "text": {
                                "type": "string",
                                "minLength": 1,
                                "maxLength": 16384,
                                "examples": list(request.options),
                            },
                        },
                    },
                },
            },
        },
        "The agent requested user input.",
        request_key=logical_key,
    )
    answer = interrupt({"kind": "question", "question_id": identifier})
    return {"question_id": identifier, "answer": answer}
