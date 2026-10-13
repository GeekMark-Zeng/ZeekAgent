"""Interrupt demonstrably repeated observations without limiting productive implementation."""

from collections.abc import Awaitable, Callable, Sequence
from typing import Any, NotRequired, cast

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.messages.tool import ToolCall
from langgraph.runtime import Runtime
from pydantic import JsonValue

from zeekagent.application.run_inputs import RunInputService
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest
from zeekagent.runtime.human_tools import ask_user

OBSERVATION_TOOLS = frozenset(
    {
        "read_file",
        "read_artifact",
        "list_directory",
        "search_files",
        "search_content",
        "git_status",
        "git_diff",
        "git_log",
    }
)


class BuildProgressState(AgentState[Any]):
    zeek_progress_notice: NotRequired[str]
    zeek_progress_acknowledged_at: NotRequired[int]


def repeated_observations(messages: Sequence[BaseMessage]) -> tuple[int, int]:
    """Count identical one-to-three-turn cycles, resetting on new user input or effects."""
    turns: list[str] = []
    calls: dict[str, ToolCall] = {}
    results: dict[str, ToolMessage] = {}
    completed = 0
    for message in messages:
        if isinstance(message, HumanMessage):
            turns.clear()
            calls, results = {}, {}
        elif isinstance(message, AIMessage):
            calls = {call["id"]: call for call in message.tool_calls if call["id"] is not None}
            results = {}
        elif isinstance(message, ToolMessage) and message.tool_call_id in calls:
            results[message.tool_call_id] = message
            if results.keys() != calls.keys():
                continue
            completed += 1
            if any(
                call["name"] not in OBSERVATION_TOOLS and results[identifier].status != "error"
                for identifier, call in calls.items()
            ):
                # Successful effects, process polling, and delegation may make real progress.
                turns.clear()
                continue
            turns.append(
                content_digest(
                    [
                        {
                            "tool": call["name"],
                            "args": call["args"],
                            "status": results[identifier].status,
                            "result": cast(JsonValue, results[identifier].content),
                        }
                        for identifier, call in calls.items()
                    ]
                )
            )
    cycles = 0
    for period in (1, 2, 3):
        if len(turns) < period:
            continue
        tail, count = turns[-period:], 1
        for offset in range(2 * period, len(turns) + 1, period):
            if turns[-offset : -offset + period] != tail:
                break
            count += 1
        cycles = max(cycles, count)
    return cycles, completed


class BuildProgressMiddleware(AgentMiddleware[BuildProgressState, Any]):
    state_schema = BuildProgressState

    def __init__(self, inputs: RunInputService, run: Run) -> None:
        self.inputs, self.run = inputs, run

    async def abefore_model(
        self, state: BuildProgressState, runtime: Runtime[Any]
    ) -> dict[str, Any] | None:
        cycles, completed = repeated_observations(state["messages"])
        acknowledged = state.get("zeek_progress_acknowledged_at", 0)
        if cycles < 6 or completed - acknowledged < 6:
            return {"zeek_progress_notice": ""}
        notice = (
            "Implementation progress checkpoint: the recent tool-call cycle repeats the same "
            "arguments and unchanged results, without new file or process evidence. Change your "
            "approach now. Identify the remaining acceptance condition and obtain one concrete "
            "new piece of evidence, perform the required targeted check, or report the actual "
            "blocker. If implementation is ready, return it so configured verification can begin. "
            "Do not invent completion, skip required checks, or repeat broad static reviews."
        )
        if cycles >= 12 and completed - acknowledged >= 12:
            answer = await ask_user(
                self.inputs,
                self.run.id,
                self.run.generation,
                f"build-progress:{self.run.id}:{self.run.generation}:{completed}",
                {
                    "prompt": "Implementation has repeated the same tool calls and unchanged "
                    "results despite a progress checkpoint. No new evidence supports completion. "
                    "Work is saved; provide guidance to change the approach "
                    "or resolve the blocker.",
                    "options": ["Use a different approach and complete the required checks"],
                },
                decision_kind="implementation_stalled",
            )
            return {
                "zeek_progress_acknowledged_at": completed,
                "zeek_progress_notice": notice + "\nUser guidance: " + str(answer["answer"]),
            }
        return {"zeek_progress_notice": notice}

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        notice = request.state.get("zeek_progress_notice")
        if isinstance(notice, str) and notice:
            original = request.system_message
            blocks: list[Any] = list(original.content_blocks) if original else []
            blocks.append({"type": "text", "text": notice})
            request = request.override(
                system_message=SystemMessage(
                    content=blocks,
                    additional_kwargs=dict(original.additional_kwargs) if original else {},
                )
            )
        return await handler(request)
