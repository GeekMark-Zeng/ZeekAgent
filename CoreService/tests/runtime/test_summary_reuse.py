"""Reusable summaries retain exact scope, source identity, order, and projection bounds."""

import pytest
from langchain_core.messages import HumanMessage, message_to_dict

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import messages
from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.context_artifacts import publish_context_artifact
from zeekagent.application.context_pins import ContextPinService
from zeekagent.application.context_summaries import register_summary
from zeekagent.application.history import HistoryService
from zeekagent.domain.context_pins import ContextPinsUpdate
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.serialization import canonical_json
from zeekagent.runtime.context import ContextAssembler


@pytest.fixture
async def cached(execution):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("summary")
    owner = await driver.journal.begin_invocation(run.id, run.generation, "summary-test")
    source = (await messages(runs, session))[0]
    reference = ContextSource(
        id=source["id"], version=source["version"], digest=source["content_digest"]
    )
    artifacts = ArtifactService(runs.database, driver.settings)
    config = await runs.configuration(run.id)

    async def publish(references, *, nested=False, text="Retained requirement"):
        invocation = owner
        if nested:
            invocation = await driver.journal.begin_invocation(
                run.id, run.generation, "private-summary", kind="subagent", parent_id=owner.id
            )
        artifact = await publish_context_artifact(
            artifacts,
            run,
            invocation.id,
            "test-summary",
            canonical_json(
                {
                    "sources": [item.model_dump(mode="json") for item in references],
                    "message": message_to_dict(HumanMessage(content=text)),
                }
            ).encode(),
            "summary",
        )
        await register_summary(
            runs.database, artifact, run, invocation.id, config.context_epoch, references
        )
        return artifact

    return run, config.model_binding.profile, artifacts, reference, publish


@pytest.mark.parametrize("changed", ["version", "digest", "nested", "pinned", "corrupt"])
async def test_invalid_or_protected_summary_uses_original_history(execution, cached, changed):
    run, profile, artifacts, source, publish = cached
    if changed == "version":
        source = source.model_copy(update={"version": source.version + 1})
    if changed == "digest":
        source = source.model_copy(update={"digest": "sha256:" + "0" * 64})
    artifact = await publish([source], nested=changed == "nested")
    if changed == "pinned":
        await ContextPinService(artifacts.database, artifacts).replace(
            run.session_id, ContextPinsUpdate(message_ids=[source.id]), 1, "pin"
        )
    if changed == "corrupt":
        (artifacts.blobs.root / artifact.digest[7:]).write_bytes(b"corrupt")
    prepared = await ContextAssembler(artifacts.database, artifacts=artifacts).for_run(
        run.id, profile
    )
    assert [item.text for item in prepared.messages] == ["Hello"]
    assert not any(item.code == "context_summary_reused" for item in prepared.diagnostics)
    if changed == "corrupt":
        assert any(item.code == "summary_artifact_unavailable" for item in prepared.diagnostics)


async def test_summary_bytes_count_toward_projection_limit(cached):
    run, profile, artifacts, source, publish = cached
    await publish([source], text="Expanded summary " * 200)
    with pytest.raises(ServiceError) as failure:
        await ContextAssembler(
            artifacts.database, artifacts=artifacts, max_projection_bytes=1024
        ).for_run(run.id, profile)
    assert failure.value.code == ErrorCode.PAYLOAD_TOO_LARGE


async def test_middle_summary_cannot_move_before_earlier_original_messages(cached):
    run, profile, artifacts, _, publish = cached
    async with artifacts.database.transaction() as transaction:
        later = await HistoryService(artifacts.database).record_message(
            transaction,
            run.session_id,
            "assistant",
            [ContentBlock(type="text", text="Later answer")],
            turn_id=run.turn_id,
        )
    await publish([ContextSource(id=later.id, version=later.version, digest=later.content_digest)])
    prepared = await ContextAssembler(artifacts.database, artifacts=artifacts).for_run(
        run.id, profile
    )
    assert [item.text for item in prepared.messages] == ["Hello", "Later answer"]
