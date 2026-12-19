"""Reject unrelated or invalid checkpoint evidence at the steering boundary."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from zeekagent.adapters.engines.langgraph.verification.verification_baseline import steered_baseline
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import utc_now


@pytest.mark.parametrize(
    ("scope", "key", "value"),
    [
        ("values", "run_id", "other-run"),
        ("values", "config_digest", "other-config"),
        ("values", "generation", 3),
        ("config", "checkpoint_id", "other-checkpoint"),
        ("config", "thread_id", "other-thread"),
        ("run", "checkpoint_sync", "mismatch"),
        ("values", "verification_baseline", {"snapshot_id": "incomplete"}),
    ],
)
async def test_steered_baseline_requires_owned_confirmed_checkpoint_evidence(scope, key, value):
    now = utc_now()
    run = Run(
        id="run",
        turn_id="turn",
        session_id="session",
        status="running",
        generation=2,
        thread_id="thread",
        config_digest="config",
        graph_version="graph",
        created_at=now,
        updated_at=now,
        checkpoint_sync="confirmed",
        checkpoint_ref={
            "thread_id": "thread",
            "checkpoint_ns": "",
            "checkpoint_id": "checkpoint",
            "graph_version": "graph",
            "config_digest": "config",
        },
    )
    values = {
        "run_id": run.id,
        "config_digest": run.config_digest,
        "generation": 1,
        "verification_baseline": {
            "snapshot_id": "snapshot",
            "digest": "digest",
            "capture_config_digest": "capture-config",
        },
    }
    config = {"thread_id": "thread", "checkpoint_id": "checkpoint"}
    if scope == "run":
        run = run.model_copy(update={key: value})
    else:
        (values if scope == "values" else config)[key] = value
    graph = SimpleNamespace(
        aget_state=AsyncMock(
            return_value=SimpleNamespace(values=values, config={"configurable": config})
        )
    )
    with pytest.raises(ServiceError) as error:
        await steered_baseline(graph, run)
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert error.value.details == {"recovery_required": True}


@pytest.mark.parametrize("generation", [1, 2])
async def test_scoped_steering_retains_the_original_baseline_in_the_same_generation(generation):
    baseline = {
        "snapshot_id": "original-snapshot",
        "digest": "original-tree",
        "capture_config_digest": "capture-policy",
    }
    reference = SimpleNamespace(
        thread_id="thread",
        checkpoint_ns="",
        checkpoint_id="checkpoint",
        graph_version="graph",
        config_digest="config",
        model_dump=lambda **kwargs: {
            "thread_id": "thread",
            "checkpoint_ns": "",
            "checkpoint_id": "checkpoint",
        },
    )
    run = SimpleNamespace(
        id="run",
        generation=generation,
        checkpoint_ref=reference,
        checkpoint_sync="confirmed",
        thread_id="thread",
        graph_version="graph",
        config_digest="config",
    )
    graph = SimpleNamespace(
        aget_state=AsyncMock(
            return_value=SimpleNamespace(
                config={"configurable": {"thread_id": "thread", "checkpoint_id": "checkpoint"}},
                values={
                    "run_id": "run",
                    "generation": generation,
                    "config_digest": "config",
                    "verification_baseline": baseline,
                },
            )
        )
    )
    restored = await steered_baseline(graph, run)
    assert restored == baseline
    assert restored is not baseline
