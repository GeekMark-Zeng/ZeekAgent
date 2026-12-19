"""Module follow-up contracts retain their immutable review baseline across interruption."""

import json

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import architecture
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_check_contract import (
    build_check_contract,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_pipeline import ModulePipeline
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.artifact_tools import (
    read_artifact,
)
from zeekagent.adapters.engines.langgraph.verification.verification_delta import review_context
from zeekagent.adapters.engines.langgraph.verification.verification_evidence import (
    observed_dependencies,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.resources import ContentBlock


async def test_module_followup_contract_survives_enqueue_interruption_without_scope_leak(pipeline):
    await pipeline.pipeline.configure(architecture(), None)
    tools, _ = await pipeline.owner("a")
    await pipeline.write(tools, "a.py", b"a = 1\n")
    await pipeline.publish(tools, "a")
    await pipeline.pipeline.reconcile()
    await pipeline.finish_check("a-local", "failed")
    previous = (await pipeline.pipeline.load()).checks["a-local"]

    await pipeline.write(tools, "a.py", b"a = 2\n")
    await pipeline.publish(tools, "a", "repair-a")
    pipeline.fail_start_once = True
    with pytest.raises(ServiceError, match="Injected enqueue interruption"):
        await pipeline.pipeline.reconcile()
    interrupted = (await pipeline.pipeline.load()).checks["a-local"]
    assert interrupted.snapshot["review_previous"]["task_id"] == previous.task_id
    assert interrupted.task_id is None

    pipeline.pipeline = ModulePipeline(pipeline)
    await pipeline.pipeline.reconcile()
    record = (await pipeline.pipeline.load()).checks["a-local"]
    task = await pipeline.repository.get(record.task_id)
    context = json.loads(task.contract.context)["review"]
    assert context["review_mode"] == "follow_up"
    assert context["before"]["snapshot_id"] == previous.snapshot["snapshot_id"]
    assert context["previous_report"]["findings"] == ["The combined behavior is incorrect."]
    assert [entry["path"] for entry in context["delta"]["files"]] == ["a.py"]
    assert "-a = 1\n+a = 2\n" in context["delta"]["files"][0]["patch"]
    await pipeline.pipeline.reconcile()
    restored = await pipeline.repository.get(record.task_id)
    assert restored.contract == task.contract
    assert len(await pipeline.repository.list()) == 3


async def test_large_review_context_preserves_complete_delta_in_owned_artifact(pipeline):
    snapshots = PipelineSnapshots(pipeline.parent)
    before = await snapshots.capture(include_paths=("a.py",))
    content = "".join(f"value_{index} = {index}\n" for index in range(2000))
    (pipeline.parent.files.root / "a.py").write_text(content, encoding="utf-8")
    after = await snapshots.capture(include_paths=("a.py",))
    previous = {
        "status": "failed",
        "summary": "Fix the observed values.",
        "findings": ["All changed values need inspection."],
        "affected_paths": ["a.py"],
        "dependency_paths": ["a.py"],
        "process_ids": [],
    }

    first = await review_context(pipeline.parent, before, after, previous_report=previous)
    second = await review_context(pipeline.parent, before, after, previous_report=previous)
    assert first == second
    assert len(first) <= 24000
    preview = json.loads(first)
    assert preview["preview_only"] is True
    assert preview["delta"]["complete"] is False
    assert "unverified" in preview["required_action"]
    service = ArtifactService(pipeline.parent.journal.database, pipeline.parent.settings)
    artifact, data = await service.content(preview["details_artifact_id"])
    complete = json.loads(data)
    assert complete["delta"]["complete"] is True
    assert "+value_1999 = 1999" in complete["delta"]["files"][0]["patch"]
    assert complete["previous_report"] == previous
    assert artifact.origin["run_id"] == pipeline.parent.run.id
    assert artifact.origin["invocation_id"] == pipeline.parent.observer.invocation_id
    identity = (artifact.id, artifact.digest, len(data.decode("utf-8")))
    first_chunk = await read_artifact(
        service, pipeline.parent.run.session_id, {"artifact_id": artifact.id, "max_chars": 500}
    )

    async def observe(chunk):
        async with pipeline.parent.journal.database.transaction() as transaction:
            await HistoryService(pipeline.parent.journal.database).record_message(
                transaction,
                pipeline.parent.run.session_id,
                "tool",
                [
                    ContentBlock(
                        type="tool_result",
                        tool_name="read_artifact",
                        text=json.dumps(chunk),
                        data={"status": "success"},
                    )
                ],
                turn_id=pipeline.parent.run.turn_id,
                invocation_id=pipeline.parent.observer.invocation_id,
            )
        return await observed_dependencies(
            pipeline.parent.journal.database,
            pipeline.parent.run.session_id,
            pipeline.parent.observer.invocation_id,
            evidence_artifact=identity,
        )

    assert await observe(first_chunk) == (False, [])
    offset = first_chunk["next_offset"]
    while offset is not None:
        chunk = await read_artifact(
            service,
            pipeline.parent.run.session_id,
            {"artifact_id": artifact.id, "offset": offset, "max_chars": 16000},
        )
        observation = await observe(chunk)
        offset = chunk["next_offset"]
    assert observation == (True, None)
    wrong_digest = (artifact.id, "sha256:" + "0" * 64, identity[2])
    assert await observed_dependencies(
        pipeline.parent.journal.database,
        pipeline.parent.run.session_id,
        pipeline.parent.observer.invocation_id,
        evidence_artifact=wrong_digest,
    ) == (False, [])


async def test_admitted_module_check_reuses_legacy_contract_after_upgrade(pipeline, monkeypatch):
    await pipeline.pipeline.configure(architecture(), None)
    tools, _ = await pipeline.owner("a")
    await pipeline.publish(tools, "a")
    original_start = pipeline.start

    async def legacy_contract(state, scope, record):
        return build_check_contract(state, scope, record)

    async def interrupted_start(*args, **kwargs):
        await original_start(*args, **kwargs)
        raise ServiceError("dependency_unavailable", "Interrupted after task admission.", 409)

    monkeypatch.setattr(pipeline.pipeline, "check_contract", legacy_contract)
    monkeypatch.setattr(pipeline, "start", interrupted_start)
    with pytest.raises(ServiceError, match="Interrupted after task admission"):
        await pipeline.pipeline.reconcile()
    original = next(
        task for task in await pipeline.repository.list() if task.managed_by == "verification"
    )
    assert "review" not in json.loads(original.contract.context)

    monkeypatch.setattr(pipeline, "start", original_start)
    pipeline.pipeline = ModulePipeline(pipeline)
    await pipeline.pipeline.reconcile()
    current = (await pipeline.pipeline.load()).checks["a-local"]
    assert current.task_id == original.id
    assert await pipeline.repository.get(original.id) == original
