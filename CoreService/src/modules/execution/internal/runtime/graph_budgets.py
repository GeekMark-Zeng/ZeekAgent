"""Keep orchestration bounds separate from checkpointed agent execution segments."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from langchain_core.runnables import Runnable, RunnableConfig
from langgraph.errors import GraphRecursionError

from zeekagent.modules.contracts.api.protection import MAX_STRATEGY_RECOVERIES

# A last-resort bound per explicit execution segment, close to LangGraph's default.
# Tool timeouts, repeated-observation checks and repair budgets normally act first.
AGENT_STEP_LIMIT = 10_000
MAX_COMMAND_ROUNDS = 3
MAX_STABILIZATION_PASSES = 3


class GraphStepBudgetExceeded(GraphRecursionError):
    def __init__(self, scope: str, limit: int) -> None:
        self.scope, self.limit = scope, limit
        super().__init__(f"The {scope} execution segment reached its {limit}-step safety budget.")


def agent_config(config: RunnableConfig | None = None) -> RunnableConfig:
    # Do not replace checkpoint coordinates, callbacks, ownership or resume values.
    return {**(config or {}), "recursion_limit": AGENT_STEP_LIMIT}


def verification_step_limit(check_count: int, max_repairs: int) -> int:
    # Allow every bounded round even when all checks must run serially. Six nodes
    # cover selection, dispatch, assessment, adjustment and final decision overhead.
    rounds = (
        1
        + max_repairs
        + MAX_STRATEGY_RECOVERIES
        + MAX_COMMAND_ROUNDS
        + MAX_STABILIZATION_PASSES
        - 1
    )
    return max(100, rounds * (check_count + 6) + 8)


@contextmanager
def budget_boundary(scope: str, limit: int) -> Iterator[None]:
    try:
        yield
    except GraphStepBudgetExceeded:
        raise
    except GraphRecursionError as error:
        raise GraphStepBudgetExceeded(scope, limit) from error


async def invoke_agent(
    graph: Runnable[Any, Any], value: Any, config: RunnableConfig | None = None
) -> Any:
    selected = agent_config(config)
    with budget_boundary("agent", selected["recursion_limit"]):
        return await graph.ainvoke(value, selected)
