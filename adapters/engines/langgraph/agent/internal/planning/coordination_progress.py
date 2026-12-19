"""Checkpoint unchanged coordination boundaries without penalizing active child waits."""

from collections.abc import Mapping, Sequence
from typing import Any, NotRequired, TypedDict, cast

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.execution.api.human_tools import ask_user
from zeekagent.adapters.engines.langgraph.execution.api.run_inputs import RunInputService
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest


class CoordinationProgressState(TypedDict):
    coordination_task_digest: NotRequired[str]
    coordination_observations: NotRequired[list[str]]
    coordination_message_count: NotRequired[int]
    coordination_stalls: NotRequired[int]
    coordination_round: NotRequired[int]
    coordination_stalled: NotRequired[bool]


class CoordinationProgress:
    def __init__(self, inputs: RunInputService, run: Run, *, scope: str) -> None:
        self.inputs, self.run, self.scope = inputs, run, scope

    def observe(
        self,
        state: Mapping[str, Any],
        messages: Sequence[BaseMessage],
        tasks: list[dict[str, Any]],
    ) -> dict[str, Any]:
        digest = content_digest(
            cast(
                JsonValue,
                sorted(
                    [
                        {key: task.get(key) for key in ("task_id", "status", "revision")}
                        for task in tasks
                    ],
                    key=lambda task: str(task["task_id"]),
                ),
            )
        )
        previous = state.get("coordination_task_digest")
        progressed = previous is not None and previous != digest
        observations = list(state.get("coordination_observations", []))
        calls: dict[str, Any] = {}
        offset = min(state.get("coordination_message_count", 0), len(messages))
        for message in messages[offset:]:
            if isinstance(message, AIMessage):
                calls.update(
                    {call["id"]: call for call in message.tool_calls if call["id"] is not None}
                )
            elif isinstance(message, ToolMessage) and message.tool_call_id in calls:
                call = calls[message.tool_call_id]
                if message.status == "error":
                    continue
                observation = content_digest(
                    cast(
                        JsonValue,
                        {
                            "call": {"name": call["name"], "args": call["args"]},
                            "result": message.content,
                        },
                    )
                )
                if (
                    call["name"] == "wait_agent_tasks"
                    and float(call["args"].get("timeout_seconds", 30)) > 0
                    and any(task.get("status") == "running" for task in tasks)
                ):
                    # Waiting is productive only while a real child is still executing.
                    progressed = True
                elif observation not in observations:
                    progressed = True
                observations.append(observation)
        stalls = 0 if progressed else state.get("coordination_stalls", 0) + 1
        return {
            "coordination_task_digest": digest,
            "coordination_observations": observations[-24:],
            "coordination_message_count": len(messages),
            "coordination_stalls": stalls,
            "coordination_round": state.get("coordination_round", 0) + 1,
            "coordination_stalled": stalls >= 2,
        }

    async def guidance(self, state: Mapping[str, Any]) -> dict[str, Any]:
        if state.get("coordination_stalls") == 2:
            messages = [
                *state["messages"],
                HumanMessage(
                    content="Change the coordination strategy before ending again. Inspect the "
                    "outstanding task evidence, resolve a concrete blocker, or accept verified "
                    "results. Do not repeat the same failed request or an unsupported completion "
                    "claim. This is one bounded internal recovery attempt; ask for user guidance "
                    "only if the outstanding work still cannot advance."
                ),
            ]
            return {"messages": messages, "coordination_message_count": len(messages)}
        answer = await ask_user(
            self.inputs,
            self.run.id,
            self.run.generation,
            f"coordination-progress:{self.run.id}:{self.run.generation}:"
            f"{self.scope}:{state.get('coordination_round', 0)}",
            {
                "prompt": "Delegated work remains unaccepted, but the agent repeatedly ended "
                "without new evidence or effective coordination. Saved changes and task records "
                "are retained. Provide guidance to resolve the outstanding work before finishing.",
                "options": ["Inspect the outstanding tasks and complete their acceptance checks"],
            },
            decision_kind="implementation_stalled",
        )
        messages = [
            *state["messages"],
            HumanMessage(content="User coordination guidance: " + str(answer["answer"])),
        ]
        return {
            "messages": messages,
            "coordination_stalls": 0,
            "coordination_stalled": False,
            "coordination_message_count": len(messages),
        }
