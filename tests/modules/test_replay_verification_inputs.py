"""Historical verification inputs require checkpoint, run, generation and session ownership."""

from datetime import timedelta

import pytest
from sqlalchemy import insert

from tests.runtime.test_agent_task_coordinator import repository as repository
from zeekagent.adapters.storage.api.replay_tables import replay_previews
from zeekagent.adapters.storage.api.verification_inputs import replay_verification_targets
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.replays import ResumePreview
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.task_constraints import ScopeTarget


@pytest.fixture
async def replay_inputs(repository):
    preview = ResumePreview(
        id="preview",
        created_at=utc_now(),
        updated_at=utc_now(),
        preview_id="preview",
        side_effects=[],
        file_differences=[],
        source_run_id="source-run",
        source_version=1,
        session_id="source-session",
        checkpoint_ref={
            "thread_id": "thread",
            "checkpoint_ns": "",
            "checkpoint_id": "checkpoint",
            "graph_version": "graph",
            "config_digest": "configuration",
        },
        checkpoint_generation=1,
        impact_digest="sha256:" + "a" * 64,
        expires_at=utc_now() + timedelta(minutes=1),
        comparison_kind="no_workspace",
    )
    async with repository.database.engine.begin() as connection:
        await connection.run_sync(replay_previews.create)
        await connection.execute(
            insert(replay_previews).values(
                id=preview.id,
                source_run_id=preview.source_run_id,
                expires_at=preview.expires_at.isoformat(),
                snapshot_json=preview.model_dump(mode="json"),
                payload_json={},
            )
        )
    return repository, preview


async def test_replay_restores_only_checkpoint_owned_verification_inputs(replay_inputs):
    repository, preview = replay_inputs
    for name, run_id, generation, managed_by in (
        ("owned", "source-run", 1, "verification"),
        ("foreign", "foreign-run", 1, "verification"),
        ("future", "source-run", 2, "verification"),
        ("helper", "source-run", 1, "coordinator"),
        ("later", "source-run", 1, "verification"),
    ):
        task = await repository.create(
            name,
            AgentTaskContract(
                title=name,
                task="Inspect the assigned input.",
                acceptance_criteria=["Return evidence from the assigned file."],
                purpose="verification",
                read_paths=[ScopeTarget(kind="file", path=name + ".py")],
            ),
            run_id,
            generation,
            managed_by=managed_by,
        )
        await repository.change(task.id, task.revision, invocation_id=name)

    targets = await replay_verification_targets(
        repository.database,
        preview.id,
        preview.session_id,
        ["owned", "foreign", "future", "helper"],
    )

    assert targets == [ScopeTarget(kind="file", path="owned.py")]


async def test_replay_input_reader_rejects_another_session(replay_inputs):
    repository, preview = replay_inputs

    with pytest.raises(ServiceError) as failure:
        await replay_verification_targets(
            repository.database, preview.id, "another-session", ["claimed-check"]
        )

    assert failure.value.code == ErrorCode.PERMISSION_DENIED
