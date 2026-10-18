"""Keep workflow coordination inside the same native agent until its admitted tasks settle."""

from typing import Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, AgentState, hook_config
from langchain_core.messages import HumanMessage
from langgraph.runtime import Runtime
from pydantic import JsonValue

from zeekagent.application.run_inputs import RunInputService
from zeekagent.domain.agent_tasks import needs_task_acceptance
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.runtime.agent_task_tools import AgentTaskTools, task_view
from zeekagent.runtime.human_tools import ask_user


class WorkflowTaskState(AgentState[Any]):
    zeek_task_completion_fingerprint: NotRequired[str]
    zeek_task_completion_repeats: NotRequired[int]


class WorkflowTaskGate(AgentMiddleware[WorkflowTaskState, Any]):
    state_schema = WorkflowTaskState

    def __init__(self, tasks: AgentTaskTools, parent_invocation_id: str) -> None:
        self.tasks, self.parent_invocation_id = tasks, parent_invocation_id

    @hook_config(can_jump_to=["model"])
    async def aafter_agent(
        self, state: WorkflowTaskState, runtime: Runtime[Any]
    ) -> dict[str, Any] | None:
        cursor = 0
        while True:
            await self.tasks.parent.check_generation()
            pending = [
                task
                for task in await self.tasks.repository.list()
                if (task.execution_binding or {}).get("parent_invocation_id")
                == self.parent_invocation_id
                and needs_task_acceptance(task)
            ]
            if not pending:
                return None
            if any(task.status not in {"running", "queued", "cancelling"} for task in pending):
                break
            cursor = (await self.tasks.coordinator.wait(cursor, 30))["cursor"]
        views: list[JsonValue] = [task_view(task) for task in pending]
        fingerprint = content_digest(views)
        repeats = (
            state.get("zeek_task_completion_repeats", 0) + 1
            if fingerprint == state.get("zeek_task_completion_fingerprint")
            else 1
        )
        guidance = ""
        if repeats >= 3:
            answer = await ask_user(
                RunInputService(self.tasks.parent.journal.database),
                self.tasks.parent.run.id,
                self.tasks.parent.run.generation,
                "workflow-task-completion:" + fingerprint,
                {
                    "prompt": "The workflow still has unresolved task acceptance or blockers. "
                    "Progress is saved. Provide the missing decision or clarify how to finish.",
                    "options": ["Resolve the original task blockers and continue"],
                },
            )
            guidance = "\nUser guidance: " + str(answer.get("answer", ""))
            repeats = 0
        return {
            "structured_response": None,
            "jump_to": "model",
            "zeek_task_completion_fingerprint": fingerprint,
            "zeek_task_completion_repeats": repeats,
            "messages": [
                HumanMessage(
                    content="The workflow result is not yet complete. "
                    "Handle these original durable tasks using their allowed actions; inspect "
                    "their actual evidence before acceptance. Do not restart completed tasks.\n"
                    + canonical_json(views)
                    + guidance
                )
            ],
        }
