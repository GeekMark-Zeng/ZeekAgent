"""Model input archives superseded edits without changing durable conversation evidence."""

import json

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from sqlalchemy import insert, update

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.history import HistoryService
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.file_tools import BatchedEditFileInput
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.serialization import utc_now
from zeekagent.persistence.artifact_tables import artifacts as artifact_table
from zeekagent.persistence.blobs import content_digest
from zeekagent.persistence.conversation_tables import session_messages
from zeekagent.runtime.artifact_tools import read_artifact
from zeekagent.runtime.context_tool_middleware import ContextToolMiddleware
from zeekagent.runtime.model_observer import ModelObserver


def exchange(index, *, name="write_file", path="game.js", args=None, receipt=None):
    arguments = args or {"path": path, "content": f"// revision {index}\n" + "x" * 10000}
    result = receipt or {
        "status": "succeeded",
        "path": path,
        "digest": f"sha256:{index:064x}",
        "after_file_artifact_id": f"snapshot-file-{index}",
        "after_snapshot_id": f"snapshot-{index}",
    }
    return [
        AIMessage(
            content=f"Implement revision {index}.",
            id=f"assistant-{index}",
            tool_calls=[{"name": name, "id": f"call-{index}", "args": arguments}],
        ),
        ToolMessage(json.dumps(result), tool_call_id=f"call-{index}", id=f"result-{index}"),
    ]


async def capture(execution, values, *, version=36, setup=None):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("projection")
    invocation = await driver.journal.begin_invocation(run.id, run.generation, "projection")
    artifacts = ArtifactService(runs.database, driver.settings)
    observer = ModelObserver(driver.journal, invocation.id)
    if setup is not None:
        await setup(artifacts, run, observer)
    observed = []

    async def handle(request):
        observed.extend(request.messages)
        return ModelResponse(result=[AIMessage(content="done")])

    await ContextToolMiddleware(
        artifacts, run, observer, 0, 2000, file_tool_version=version
    ).awrap_model_call(
        ModelRequest(model=FakeListChatModel(responses=["done"]), messages=values), handle
    )
    return observed, artifacts, observer


async def test_repeated_full_writes_keep_latest_code_and_archive_old_payloads(execution):
    values = [HumanMessage("Keep keyboard controls and collision tests.", id="goal")]
    for index in range(10):
        values.extend(exchange(index))
    originals = [message.model_dump() for message in values]
    projected, artifacts, observer = await capture(execution, values)
    original_chars = len(json.dumps(originals))
    projected_chars = len(json.dumps([message.model_dump() for message in projected]))
    assert projected_chars < original_chars * 0.4
    assert projected[-2:] == values[-2:]
    assert projected[0] == values[0]
    assert [message.id for message in projected] == [message.id for message in values]
    assert [message.model_dump() for message in values] == originals
    detail = next(item for item in observer.context_diagnostics if item.code == "write_history")
    artifact, data = await artifacts.content(detail.details["artifact_id"])
    assert artifact.origin["purpose"] == "tool_input"
    assert json.loads(data)["args"] == values[1].tool_calls[0]["args"]
    recovered = await read_artifact(
        artifacts,
        artifact.origin["session_id"],
        {
            "artifact_id": artifact.id,
            "max_chars": 16384,
        },
    )
    assert json.loads(recovered["text"])["args"] == values[1].tool_calls[0]["args"]
    print(f"Full write projection: {original_chars} -> {projected_chars} chars")


def edits():
    return [
        message
        for index in range(8)
        for message in exchange(
            index,
            name="edit_file",
            args={
                "path": "game.js",
                "old_text": "old" * 3000,
                "new_text": "new" * 3000,
                "expected_digest": f"sha256:{index:064x}",
            },
        )
    ]


async def store_snapshot(artifacts, run, content, **overrides):
    data = content if isinstance(content, bytes) else content.encode("utf-8")
    digest = artifacts.blobs.put(data)
    now = utc_now()
    artifact = Artifact(
        id="snapshot-file-7",
        created_at=now,
        updated_at=now,
        digest=digest,
        byte_length=len(data),
        filename="game.js",
        media_type="text/plain",
        status="ready",
        content_url="/api/v1/artifacts/snapshot-file-7/content",
        origin={
            "kind": "snapshot",
            "snapshot_role": "file",
            "session_id": run.session_id,
            "snapshot_id": "snapshot-7",
        },
    ).model_copy(update=overrides)
    async with artifacts.database.transaction() as transaction:
        await transaction.connection.execute(
            insert(artifact_table).values(
                id=artifact.id, snapshot_json=artifact.model_dump(mode="json")
            )
        )


async def test_repeated_edits_keep_verified_latest_complete_file_and_receipt(execution):
    current = "const game = 'verified current version';\n" * 200
    values = edits()
    latest = json.loads(values[-1].content)
    latest["digest"] = content_digest(current.encode())
    values[-1] = values[-1].model_copy(update={"content": json.dumps(latest)})

    async def setup(artifacts, run, _observer):
        await store_snapshot(artifacts, run, current)

    projected, _, _ = await capture(execution, values, setup=setup)
    current_receipt = json.loads(projected[-1].content)
    assert current_receipt.pop("file_snapshot")["text"] == current
    assert current_receipt == latest
    assert projected[-2] == values[-2]
    assert (
        len(json.dumps([message.model_dump() for message in projected]))
        < len(json.dumps([message.model_dump() for message in values])) * 0.3
    )
    print(
        "Edit projection:",
        len(json.dumps([message.model_dump() for message in values])),
        "->",
        len(json.dumps([message.model_dump() for message in projected])),
        "chars",
    )


@pytest.mark.parametrize("version", [36, 37, 38])
async def test_large_file_projection_preserves_complete_source_and_frozen_versions(
    execution, version
):
    current = "const current = 'verified complete file';\n" * 1024
    values = edits()
    latest = json.loads(values[-1].content)
    latest["digest"] = content_digest(current.encode())
    values[-1] = values[-1].model_copy(update={"content": json.dumps(latest)})
    originals = [message.model_dump() for message in values]

    async def setup(artifacts, run, _observer):
        await store_snapshot(artifacts, run, current)

    projected, artifacts, observer = await capture(execution, values, version=version, setup=setup)
    if version < 38:
        assert projected == values
        assert not any(item.code == "write_history" for item in observer.context_diagnostics)
        return
    assert json.loads(projected[-1].content)["file_snapshot"]["text"] == current
    assert projected[-2] == values[-2]
    assert [message.model_dump() for message in values] == originals
    assert (
        len(json.dumps([message.model_dump() for message in projected]))
        < len(json.dumps(originals)) * 0.6
    )
    detail = next(item for item in observer.context_diagnostics if item.code == "write_history")
    artifact, data = await artifacts.content(detail.details["artifact_id"])
    assert artifact.origin["purpose"] == "tool_input"
    assert json.loads(data)["args"] == values[0].tool_calls[0]["args"]


async def test_large_snapshot_is_not_inlined_when_it_would_increase_context(execution):
    current = "const current = 'complete file';\n" * 1400
    values = edits()[-4:]
    latest = json.loads(values[-1].content)
    latest["digest"] = content_digest(current.encode())
    values[-1] = values[-1].model_copy(update={"content": json.dumps(latest)})

    async def setup(artifacts, run, _observer):
        await store_snapshot(artifacts, run, current)

    projected, _, observer = await capture(execution, values, version=38, setup=setup)
    assert projected == values
    assert not any(item.code == "write_history" for item in observer.context_diagnostics)


async def test_batched_edit_projection_keeps_valid_arguments_and_recoverable_originals(execution):
    current = "const game = 'current batched changes';\n" * 50
    values = []
    for index in range(8):
        values.extend(
            exchange(
                index,
                name="edit_file",
                args={
                    "path": "game.js",
                    "expected_digest": f"sha256:{index:064x}",
                    "edits": [
                        {"old_text": "old" * 800, "new_text": "new" * 800, "replace_all": True},
                        {"old_text": "before" * 200, "new_text": "after" * 200},
                    ],
                    "old_text": None,
                    "new_text": None,
                    "replace_all": None,
                },
            )
        )
    latest = json.loads(values[-1].content)
    latest["digest"] = content_digest(current.encode())
    values[-1] = values[-1].model_copy(update={"content": json.dumps(latest)})
    originals = [message.model_dump() for message in values]

    async def setup(artifacts, run, _observer):
        await store_snapshot(artifacts, run, current)

    projected, artifacts, observer = await capture(execution, values, setup=setup)
    for message in projected:
        if isinstance(message, AIMessage):
            BatchedEditFileInput.model_validate(message.tool_calls[0]["args"])
    assert json.loads(projected[-1].content)["file_snapshot"]["text"] == current
    assert projected[-2] == values[-2]
    assert [message.model_dump() for message in values] == originals
    assert (
        len(json.dumps([message.model_dump() for message in projected]))
        < len(json.dumps(originals)) * 0.4
    )
    detail = next(item for item in observer.context_diagnostics if item.code == "write_history")
    artifact, _ = await artifacts.content(detail.details["artifact_id"])
    recovered = await read_artifact(
        artifacts,
        artifact.origin["session_id"],
        {
            "artifact_id": artifact.id,
            "max_chars": 16384,
        },
    )
    assert json.loads(recovered["text"])["args"] == values[0].tool_calls[0]["args"]


@pytest.mark.parametrize("mismatch", ["path", "session", "digest", "snapshot", "large", "binary"])
@pytest.mark.parametrize("version", [36, 38])
async def test_unverified_or_unbounded_snapshot_does_not_archive_edit_chain(
    execution, mismatch, version
):
    max_bytes = 65536 if version >= 38 else 32768
    current = (
        b"\xff" * 2000
        if mismatch == "binary"
        else b"x" * (max_bytes + 1 if mismatch == "large" else 2000)
    )
    values = edits()
    latest = json.loads(values[-1].content)
    latest["digest"] = content_digest(current)
    values[-1] = values[-1].model_copy(update={"content": json.dumps(latest)})

    async def setup(artifacts, run, _observer):
        overrides = {}
        if mismatch == "path":
            overrides["filename"] = "another.js"
        elif mismatch in {"session", "snapshot"}:
            overrides["origin"] = {
                "kind": "snapshot",
                "snapshot_role": "file",
                "session_id": run.session_id,
                "snapshot_id": "snapshot-7",
                f"{mismatch}_id": "another-owner",
            }
        elif mismatch == "digest":
            overrides["digest"] = content_digest(b"different content")
        await store_snapshot(artifacts, run, current, **overrides)

    projected, _, observer = await capture(execution, values, version=version, setup=setup)
    assert projected == values
    assert not any(item.code == "write_history" for item in observer.context_diagnostics)


async def test_failures_unresolved_calls_user_constraints_and_pins_remain_verbatim(execution):
    constraint = SystemMessage("Preserve the requested behavior and passing tests.")
    goal = HumanMessage("Do not remove touch controls.")
    failed = exchange(1, receipt={"status": "failed", "error": "Digest conflict"})
    unresolved = exchange(2)[:1]
    pinned = exchange(3)
    values = [constraint, goal, *exchange(0), *failed, *unresolved, *pinned, *exchange(4)]

    async def setup(artifacts, run, observer):
        async with artifacts.database.transaction() as transaction:
            record = await HistoryService(artifacts.database).record_message(
                transaction, run.session_id, "assistant", [ContentBlock(type="text", text="Pinned")]
            )
            await transaction.connection.execute(
                update(session_messages)
                .where(session_messages.c.message_id == record.id)
                .values(pinned=True)
            )
        observer.source_aliases[pinned[0].id] = record.id

    projected, _, _ = await capture(execution, values, setup=setup)
    assert projected[0:2] == values[0:2]
    assert projected[4:] == values[4:]
    assert projected[2].tool_calls[0]["args"] != values[2].tool_calls[0]["args"]


async def test_frozen_older_tool_version_keeps_original_history(execution):
    values = [*exchange(0), *exchange(1), *exchange(2)]
    projected, _, observer = await capture(execution, values, version=35)
    assert projected == values
    assert not any(item.code == "write_history" for item in observer.context_diagnostics)


async def test_missing_snapshot_keeps_full_write_anchor_and_all_later_edits(execution):
    values = [*exchange(0), *exchange(1), *edits()[4:]]
    projected, _, _ = await capture(execution, values)
    assert projected[0].tool_calls[0]["args"] != values[0].tool_calls[0]["args"]
    assert projected[1:] == values[1:]


@pytest.mark.parametrize("batch", ["unresolved", "same_path"])
async def test_ambiguous_or_partially_resolved_batch_is_retained(execution, batch):
    first, first_result = exchange(0)
    second, second_result = exchange(1, path="other.js" if batch == "unresolved" else "game.js")
    first = first.model_copy(update={"tool_calls": [*first.tool_calls, *second.tool_calls]})
    values = [first, first_result]
    if batch == "same_path":
        values.append(second_result)
    values.extend(exchange(2))
    projected, _, _ = await capture(execution, values)
    assert projected == values


@pytest.mark.parametrize("provider", ["anthropic", "openai", "responses"])
async def test_archived_call_replaces_duplicated_provider_arguments(execution, provider):
    values = [*exchange(0), *exchange(1)]
    original = values[0]
    call = original.tool_calls[0]
    if provider == "anthropic":
        values[0] = original.model_copy(
            update={
                "content": [
                    {"type": "text", "text": "Keep existing controls."},
                    {
                        "type": "tool_use",
                        "id": call["id"],
                        "name": call["name"],
                        "input": call["args"],
                    },
                ]
            }
        )
    elif provider == "responses":
        values[0] = original.model_copy(
            update={
                "content": [
                    {
                        "type": "function_call",
                        "call_id": call["id"],
                        "name": call["name"],
                        "arguments": json.dumps(call["args"]),
                    }
                ]
            }
        )
    else:
        values[0] = original.model_copy(
            update={
                "additional_kwargs": {
                    "tool_calls": [
                        {
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": json.dumps(call["args"]),
                            },
                        }
                    ]
                }
            }
        )
    projected, _, _ = await capture(execution, values)
    archived = projected[0].tool_calls[0]["args"]
    if provider == "anthropic":
        assert projected[0].content[1]["input"] == archived
        assert projected[0].content[0] == values[0].content[0]
    elif provider == "responses":
        assert json.loads(projected[0].content[0]["arguments"]) == archived
    else:
        assert (
            json.loads(projected[0].additional_kwargs["tool_calls"][0]["function"]["arguments"])
            == archived
        )
    assert "x" * 1000 not in json.dumps(projected[0].model_dump())
