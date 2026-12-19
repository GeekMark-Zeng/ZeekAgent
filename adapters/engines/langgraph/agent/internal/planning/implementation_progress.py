"""Interrupt demonstrably repeated observations without limiting productive implementation."""

from collections.abc import Awaitable, Callable, Collection, Sequence
from typing import Any, NotRequired, cast

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.messages.tool import ToolCall
from langgraph.runtime import Runtime
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.context.api.context_partition import runtime_context
from zeekagent.adapters.engines.langgraph.execution.api.human_tools import ask_user
from zeekagent.adapters.engines.langgraph.execution.api.run_inputs import RunInputService
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest

OBSERVATION_TOOLS = frozenset(
    {
        "search_tools",
        "manage_context",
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


class ImplementationProgressState(AgentState[Any]):
    zeek_progress_notice: NotRequired[str]
    zeek_progress_acknowledged_at: NotRequired[int]
    zeek_progress_completed: NotRequired[int]
    zeek_progress_tail: NotRequired[str]


def observation_progress(
    messages: Sequence[BaseMessage], *, observation_tools: Collection[str] = OBSERVATION_TOOLS
) -> tuple[int, list[str]]:
    """Count identical one-to-three-turn cycles, resetting on new user input or effects."""
    turns: list[str] = []
    calls: dict[str, ToolCall] = {}
    results: dict[str, ToolMessage] = {}
    completed: list[str] = []
    assistant_id: str | None = None
    for message in messages:
        if isinstance(message, HumanMessage) and (
            not runtime_context(message)
            or (
                message.additional_kwargs.get("zeek_runtime_context") == "task_mail"
                and message.additional_kwargs.get("zeek_task_message_kind")
                in {"clarification", "guidance"}
            )
        ):
            turns.clear()
            calls, results = {}, {}
        elif isinstance(message, AIMessage):
            assistant_id = message.id
            calls = {call["id"]: call for call in message.tool_calls if call["id"] is not None}
            results = {}
        elif isinstance(message, ToolMessage) and message.tool_call_id in calls:
            results[message.tool_call_id] = message
            if results.keys() != calls.keys():
                continue
            completed.append(
                content_digest(
                    {
                        "assistant_id": assistant_id,
                        "tool_call_ids": cast(JsonValue, sorted(calls)),
                        "result_ids": [results[key].id for key in sorted(calls)],
                    }
                )
            )
            if any(
                call["name"] not in observation_tools and results[identifier].status != "error"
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


def repeated_observations(
    messages: Sequence[BaseMessage], *, observation_tools: Collection[str] = OBSERVATION_TOOLS
) -> tuple[int, int]:
    cycles, completed = observation_progress(messages, observation_tools=observation_tools)
    return cycles, len(completed)


class ImplementationProgressMiddleware(AgentMiddleware[ImplementationProgressState, Any]):
    state_schema = ImplementationProgressState

    def __init__(
        self,
        inputs: RunInputService,
        run: Run,
        *,
        report_blocker: Callable[[str], Awaitable[str | None]] | None = None,
        scope_id: str | None = None,
    ) -> None:
        self.inputs, self.run = inputs, run
        self.report_blocker = report_blocker
        self.scope_id = scope_id or run.id

    async def abefore_model(
        self, state: ImplementationProgressState, runtime: Runtime[Any]
    ) -> dict[str, Any] | None:
        cycles, groups = observation_progress(state["messages"])
        tail = state.get("zeek_progress_tail")
        previous = state.get("zeek_progress_completed", 0)
        # Message groups retain their native identities across projection, previews,
        # and checkpoint replay. A shrinking transcript never rewinds this counter.
        boundary = next(
            (index for index in range(len(groups) - 1, -1, -1) if groups[index] == tail), -1
        )
        completed = previous + len(groups) - boundary - 1
        progress = {
            "zeek_progress_completed": completed,
            "zeek_progress_tail": groups[-1] if groups else tail or "",
        }
        acknowledged = state.get("zeek_progress_acknowledged_at", 0)
        if cycles < 6 or completed - acknowledged < 6:
            return {**progress, "zeek_progress_notice": ""}
        notice = (
            "Implementation progress checkpoint: the recent tool-call cycle repeats the same "
            "arguments and unchanged results, without new file or process evidence. Change your "
            "approach now. Identify the remaining acceptance condition and obtain one concrete "
            "new piece of evidence, perform the required targeted check, or report the actual "
            "blocker. If implementation is ready, return it so configured verification can begin. "
            "Do not invent completion, skip required checks, or repeat broad static reviews."
        )
        if cycles >= 12 and completed - acknowledged >= 12:
            if self.report_blocker is not None:
                reply = await self.report_blocker(notice)
                return {
                    **progress,
                    "zeek_progress_acknowledged_at": completed,
                    "zeek_progress_notice": notice
                    + ("\nCoordinator guidance: " + reply if isinstance(reply, str) else ""),
                }
            answer = await ask_user(
                self.inputs,
                self.run.id,
                self.run.generation,
                f"implementation-progress:{self.scope_id}:{self.run.generation}:{completed}",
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
                **progress,
                "zeek_progress_acknowledged_at": completed,
                "zeek_progress_notice": notice + "\nUser guidance: " + str(answer["answer"]),
            }
        return {**progress, "zeek_progress_notice": notice}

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
