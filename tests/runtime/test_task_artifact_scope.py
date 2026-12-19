"""Artifact identifiers cannot silently widen a worker's admitted inputs."""

import pytest
from sqlalchemy import insert

from tests.runtime.task_security_support import candidate
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.engines.langgraph.context.internal.application.context_artifacts import (
    publish_context_artifact,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.tool_artifacts import (
    publish_tool_artifact,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.artifact_tools import (
    read_artifact,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.errors import ErrorCode, ServiceError


async def test_missing_artifact_explains_reference_kinds_without_resolving_guessed_ids(execution):
    runs, driver, session, *_ = execution
    service = ArtifactService(runs.database, driver.settings)
    with pytest.raises(ServiceError) as failure:
        await read_artifact(service, session, {"artifact_id": "artifact_guessed_from_process"})
    assert failure.value.code == ErrorCode.RESOURCE_NOT_FOUND
    assert "stdout_artifact_id" in failure.value.message
    assert "process ID" in failure.value.message
    assert "changing its prefix" in failure.value.message


@pytest.mark.asyncio
async def test_same_session_sibling_artifact_requires_an_explicit_grant(pipeline):
    _, reader = await candidate(pipeline, "a.py")
    writer, _ = await candidate(pipeline, "b.py")
    await pipeline.write(writer, "b.py", b"b = 987\n")
    parent = pipeline.parent
    service = ArtifactService(parent.journal.database, parent.settings)
    operation = await parent.processes.operations.find_run_operation(
        parent.run.id, "candidate-write:1"
    )
    artifact = await publish_tool_artifact(
        service, operation, parent.run, b"Unshared sibling input.", "text/plain", "sibling.txt"
    )
    with pytest.raises(ServiceError) as error:
        await read_artifact(
            service,
            parent.run.session_id,
            {"artifact_id": artifact.id},
            invocation_id=reader.invocation_id,
        )
    assert error.value.code == ErrorCode.PERMISSION_DENIED


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [False, True])
async def test_worker_reads_own_outputs_or_explicit_parent_input(pipeline, explicit):
    parent = pipeline.parent
    service = ArtifactService(parent.journal.database, parent.settings)
    if explicit:
        artifact = await publish_context_artifact(
            service,
            parent.run,
            parent.observer.invocation_id,
            "admitted",
            b"Reusable proof.",
            "tool_output",
        )
        _, task = await candidate(pipeline, "a.py", input_artifact_ids=[artifact.id])
    else:
        _, task = await candidate(pipeline, "a.py")
        artifact = await publish_context_artifact(
            service, parent.run, task.invocation_id, "own", b"Reusable proof.", "tool_output"
        )
    result = await read_artifact(
        service,
        parent.run.session_id,
        {"artifact_id": artifact.id},
        invocation_id=task.invocation_id,
    )
    assert result["text"] == "Reusable proof."
    assert result["digest"] == artifact.digest


@pytest.mark.asyncio
@pytest.mark.parametrize("accepted", [False, True])
async def test_dependency_artifacts_require_accepted_declared_owner(pipeline, accepted):
    parent = pipeline.parent
    service = ArtifactService(parent.journal.database, parent.settings)
    _, dependency = await candidate(pipeline, "b.py")
    artifact = await publish_context_artifact(
        service,
        parent.run,
        dependency.invocation_id,
        "dependency",
        b"Dependency proof.",
        "tool_output",
    )
    await pipeline.repository.change(
        dependency.id,
        dependency.revision,
        status="accepted" if accepted else "succeeded",
        result={"artifact_ids": [artifact.id]},
    )
    _, task = await candidate(pipeline, "a.py", depends_on=[dependency.id])
    if accepted:
        result = await read_artifact(
            service,
            parent.run.session_id,
            {"artifact_id": artifact.id},
            invocation_id=task.invocation_id,
        )
        assert result["text"] == "Dependency proof."
    else:
        with pytest.raises(ServiceError) as error:
            await read_artifact(
                service,
                parent.run.session_id,
                {"artifact_id": artifact.id},
                invocation_id=task.invocation_id,
            )
        assert error.value.code == ErrorCode.PERMISSION_DENIED


@pytest.mark.asyncio
async def test_task_history_cannot_be_delegated_as_an_artifact(pipeline):
    parent = pipeline.parent
    service = ArtifactService(parent.journal.database, parent.settings)
    artifact = await publish_context_artifact(
        service,
        parent.run,
        parent.observer.invocation_id,
        "private-history",
        b"Parent history.",
        "task_history",
    )
    with pytest.raises(ServiceError) as error:
        await candidate(pipeline, "a.py", input_artifact_ids=[artifact.id])
    assert error.value.code == ErrorCode.PERMISSION_DENIED


async def test_long_verification_input_preserves_every_explicit_grant_and_rejects_unlisted_data(
    pipeline,
):
    parent = pipeline.parent
    service = ArtifactService(parent.journal.database, parent.settings)
    artifacts = []
    for index in range(258):
        artifacts.append(
            await publish_context_artifact(
                service,
                parent.run,
                parent.observer.invocation_id,
                f"long-evidence:{index}",
                f"Saved proof {index}".encode(),
                "tool_output",
            )
        )
    _, task = await candidate(pipeline, "a.py", input_artifact_ids=[a.id for a in artifacts[:257]])
    result = await read_artifact(
        service,
        parent.run.session_id,
        {"artifact_id": artifacts[256].id},
        invocation_id=task.invocation_id,
    )
    assert result["text"] == "Saved proof 256"
    assert len(task.contract.input_artifact_ids) == 257
    with pytest.raises(ServiceError) as failure:
        await read_artifact(
            service,
            parent.run.session_id,
            {"artifact_id": artifacts[257].id},
            invocation_id=task.invocation_id,
        )
    assert failure.value.code == ErrorCode.PERMISSION_DENIED


@pytest.mark.asyncio
@pytest.mark.parametrize("own_output", [True, False])
async def test_browser_evidence_uses_its_durable_operation_owner(pipeline, own_output):
    tools, task = await candidate(pipeline, "a.py")
    writer = tools if own_output else (await candidate(pipeline, "b.py"))[0]
    await pipeline.write(writer, "a.py" if own_output else "b.py", b"value = 3\n")
    parent = pipeline.parent
    service = ArtifactService(parent.journal.database, parent.settings)
    operation = await parent.processes.operations.find_run_operation(
        parent.run.id, "candidate-write:1"
    )
    uploaded = await service.upload(
        b"[]",
        "text/plain",
        ArtifactUploadMetadata(
            purpose="evidence", session_id=parent.run.session_id, filename="console.jsonl"
        ),
        "browser-evidence",
    )
    identifier = uploaded.body["id"]
    async with service.database.transaction() as transaction:
        await transaction.connection.execute(
            insert(retention_pins).values(
                target_kind="artifact",
                target_id=identifier,
                owner_kind="operation",
                owner_id=operation.id,
                reason="Fixed browser SDK evidence",
            )
        )
    if own_output:
        result = await read_artifact(
            service,
            parent.run.session_id,
            {"artifact_id": identifier},
            invocation_id=task.invocation_id,
        )
        assert result["text"] == "[]"
    else:
        with pytest.raises(ServiceError) as error:
            await read_artifact(
                service,
                parent.run.session_id,
                {"artifact_id": identifier},
                invocation_id=task.invocation_id,
            )
        assert error.value.code == ErrorCode.PERMISSION_DENIED
