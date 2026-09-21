"""Retain the original run tree when ordinary steering starts another graph generation."""

from typing import Any

from langgraph.graph.state import CompiledStateGraph

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run


async def steered_baseline(
    graph: CompiledStateGraph[Any, Any, Any, Any], run: Run
) -> dict[str, Any] | None:
    reference = run.checkpoint_ref
    if run.generation == 1 or reference is None:
        return None
    config: Any = {
        "configurable": reference.model_dump(
            include={"thread_id", "checkpoint_ns", "checkpoint_id"}
        )
    }
    state = await graph.aget_state(config)
    saved = state.config.get("configurable", {})
    values = state.values
    generation = values.get("generation")
    if (
        run.checkpoint_sync != "confirmed"
        or reference.thread_id != run.thread_id
        or reference.config_digest != run.config_digest
        or reference.graph_version != run.graph_version
        or reference.checkpoint_ns
        or saved.get("checkpoint_id") != reference.checkpoint_id
        or saved.get("thread_id") != run.thread_id
        or values.get("run_id") != run.id
        or values.get("config_digest") != run.config_digest
        or not isinstance(generation, int)
        or not 1 <= generation < run.generation
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The steering verification baseline requires checkpoint reconciliation.",
            409,
            details={"recovery_required": True},
        )
    baseline = values.get("verification_baseline")
    if baseline is None:
        return None
    if not isinstance(baseline, dict) or any(
        not isinstance(baseline.get(key), str) or not baseline[key]
        for key in ("snapshot_id", "digest", "capture_config_digest")
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The saved verification baseline is invalid.",
            409,
            details={"recovery_required": True},
        )
    return dict(baseline)
