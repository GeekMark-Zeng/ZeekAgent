"""Service-owned capabilities for independently admitted complete Agent executions."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, cast
from uuid import uuid4

from langchain_core.runnables import Runnable, RunnableConfig
from langgraph.runtime import get_runtime

from zeekagent.adapters.engines.langgraph.execution.api.graph_budgets import agent_config
from zeekagent.domain.agents import AgentBinding
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import content_digest

Stage = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass
class AgentExecution:
    """Live resources belong to one invocation; never cache these in a compiled graph."""

    run: Run
    configuration: RunConfiguration
    nodes: dict[str, Stage | Runnable[Any, Any]]
    guard: Callable[[], Awaitable[None]]
    scope_id: str
    invocation_id: str
    initial: dict[str, Any] = field(default_factory=dict)
    requested: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AgentRunContext:
    runtime: "ZeekRuntime"
    admission_id: str


@dataclass(frozen=True)
class AdmittedAgentRun:
    input: dict[str, Any]
    context: AgentRunContext
    config: dict[str, Any]


class ZeekRuntime:
    """Compose existing service resources without creating storage, models, or permissions."""

    def __init__(self) -> None:
        self._admissions: dict[str, AgentExecution] = {}

    async def admit(
        self,
        execution: AgentExecution,
        *,
        task: str = "",
        config: dict[str, Any] | None = None,
    ) -> AdmittedAgentRun:
        # Admission is a host API, never a model tool or a serializable grant.
        await execution.guard()
        identifier = uuid4().hex
        self._admissions[identifier] = execution
        return AdmittedAgentRun(
            {
                "task": task,
                "run_id": execution.run.id,
                "invocation_id": execution.invocation_id,
                "generation": execution.run.generation,
                "config_digest": execution.run.config_digest,
            },
            AgentRunContext(self, identifier),
            dict(
                agent_config(
                    cast(
                        RunnableConfig,
                        config or {"configurable": {"thread_id": execution.run.thread_id}},
                    )
                )
            ),
        )

    def release(self, admitted: AdmittedAgentRun) -> None:
        self._admissions.pop(admitted.context.admission_id, None)

    async def resolve(self, definition: AgentBinding | None) -> AgentExecution:
        context = get_runtime(AgentRunContext).context
        if not isinstance(context, AgentRunContext) or context.runtime is not self:
            raise admission_error()
        execution = self._admissions.get(context.admission_id)
        if execution is None or binding_digest(definition) != binding_digest(
            execution.configuration.agent_binding
        ):
            raise admission_error()
        await execution.guard()
        return execution


def binding_digest(binding: AgentBinding | None) -> str:
    return content_digest(binding.model_dump(mode="json") if binding is not None else {})


def admission_error() -> ServiceError:
    return ServiceError(
        ErrorCode.PERMISSION_DENIED,
        "This Agent invocation has no matching live service admission.",
        403,
        details={"reason": "agent_admission_required"},
    )
