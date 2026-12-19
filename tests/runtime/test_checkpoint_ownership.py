"""Checkpoint lookup verifies state identity even when a reference names a shared thread."""

import pytest
from langgraph.checkpoint.base import CheckpointTuple

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.agent.internal.application.checkpoint_progress import (
    saved_progress,
    task_excerpt,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.checkpoints import (
    CheckpointService,
)
from zeekagent.domain.errors import ErrorCode, ServiceError


async def test_lookup_rejects_cross_run_forgery_and_expired_checkpoint(execution):
    runs, driver, session, *_ = execution
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    first = await runs.get(accepted.id)
    service = CheckpointService(runs.database, driver.connections.saver)
    saved = await service.owned(first, first.checkpoint_ref)
    assert saved.checkpoint["channel_values"]["run_id"] == first.id
    forged = first.model_copy(update={"id": "another-run"})
    with pytest.raises(ServiceError) as error:
        await service.owned(forged, first.checkpoint_ref)
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    with pytest.raises(ServiceError) as error:
        await service.owned(
            first, first.checkpoint_ref.model_copy(update={"checkpoint_id": "expired"})
        )
    assert error.value.code == ErrorCode.CHECKPOINT_EXPIRED


def test_saved_progress_only_lists_recorded_relative_paths_and_required_verdicts():
    saved = CheckpointTuple(
        {},
        {
            "ts": "2026-11-11T10:14:37+00:00",
            "channel_values": {
                "branch:to:verify": None,
                "zeek_workflow_stage": "implementation",
                "messages": ["Private graph content"],
                "verification_cursor": {
                    "recovery_round": 3,
                    "changed_paths": [
                        "one",
                        "../escape",
                        "two",
                        "three",
                        "four",
                        "five",
                        "one",
                        "C:/outside",
                    ],
                    "reports": {
                        "acceptance": {
                            "required": True,
                            "report": {
                                "acceptance_items": [
                                    {"status": "passed"},
                                    {"status": "failed"},
                                    {"status": "blocked", "note": "Private evidence"},
                                ]
                            },
                        },
                        "optional": {
                            "required": False,
                            "report": {"acceptance_items": [{"status": "passed"}]},
                        },
                    },
                },
            },
        },
        {},
    )
    result = saved_progress(saved, workflow=False)
    assert result.pop("saved_at").isoformat() == "2026-11-11T10:14:37+00:00"
    assert result == {
        "position": "verification",
        "evidence_round": 3,
        "changed_paths": ["one", "two", "three", "four"],
        "changed_path_count": 5,
        "outcome_counts": {"passed": 1, "failed": 1, "blocked": 1},
    }


def test_legacy_progress_keeps_missing_facts_unknown():
    saved = CheckpointTuple(
        {},
        {
            "ts": "old",
            "channel_values": {
                "branch:to:custom": True,
                "verification_cursor": {
                    "reports": [],
                    "changed_paths": "old",
                    "recovery_round": True,
                },
            },
        },
        {},
    )
    result = saved_progress(saved, workflow=False)
    assert result == {
        "position": None,
        "saved_at": None,
        "changed_path_count": 0,
        "changed_paths": [],
        "outcome_counts": {},
    }
    assert saved_progress(saved, workflow=True)["position"] == "workflow"


def test_task_label_uses_only_bounded_user_text():
    assert (
        task_excerpt({"content_blocks": [{"type": "image", "text": "private image data"}]}) is None
    )
    assert task_excerpt({"content_blocks": None}) is None
    prompt = {
        "content_blocks": [
            {"type": "text", "text": "Test\n\nreturns."},
            {"type": "text", "text": "x" * 10000},
        ]
    }
    assert task_excerpt(prompt) == "Test returns. " + "x" * 145 + "…"
