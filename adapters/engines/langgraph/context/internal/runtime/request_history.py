"""One consistent snapshot per model dispatch. Never keep a read transaction across a call."""

from contextvars import ContextVar
from dataclasses import dataclass

from zeekagent.adapters.storage.api.context_history import ContextHistoryQueries, InputHistory
from zeekagent.domain.runs import Run, RunConfiguration


def includes_conversation(configuration: RunConfiguration | None) -> bool:
    return bool(
        configuration is not None
        and configuration.parent_agent_binding is None
        and configuration.task_binding is None
        and not configuration.workflow_parent
        and configuration.execution_scope_id is None
    )


@dataclass(frozen=True)
class RequestHistory:
    owner: tuple[str, str, str, int, str, int, bool]
    inputs: InputHistory

    @classmethod
    async def load(
        cls,
        history: ContextHistoryQueries,
        run: Run,
        invocation: str,
        epoch: int,
        configuration: RunConfiguration | None,
    ) -> "RequestHistory":
        prior = includes_conversation(configuration)
        key = (run.session_id, run.id, run.turn_id, run.generation, invocation, epoch, prior)
        cached = current_history.get()
        if cached is not None and cached.owner == key:
            return cached
        inputs = await history.input_history(run, epoch, prior_turns=prior)
        return cls(key, inputs)


current_history: ContextVar[RequestHistory | None] = ContextVar("request_history", default=None)
