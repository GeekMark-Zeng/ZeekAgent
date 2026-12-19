"""Managed command evidence remains readable without replaying its execution."""

import pytest

from tests.api.test_processes import app as app
from tests.api.test_processes import client as client
from tests.api.test_processes import launch
from tests.api.test_processes import running as running
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.artifact_tools import (
    read_artifact,
)
from zeekagent.adapters.storage.internal.application.process_records import output_artifact
from zeekagent.domain.errors import ServiceError


@pytest.mark.parametrize("repetitions", [600, 4000])
async def test_default_artifact_pages_use_full_page_and_preserve_explicit_small_reads(
    app, running, tmp_path, repetitions
):
    process, _ = await launch(app, running, tmp_path, f"print('proof' * {repetitions}, end='')")
    completed = await app.state.processes.wait(process.id)
    arguments = {"artifact_id": completed.stdout_artifact_id}
    page = await read_artifact(app.state.artifacts, running.session_id, arguments)
    text = "proof" * repetitions
    assert page["text"] == text[:16384]
    assert page["next_offset"] == (None if len(text) <= 16384 else 16384)
    if page["next_offset"] is not None:
        rest = await read_artifact(
            app.state.artifacts, running.session_id, {**arguments, "offset": page["next_offset"]}
        )
        assert page["text"] + rest["text"] == text
        assert rest["next_offset"] is None
    explicit = await read_artifact(
        app.state.artifacts, running.session_id, {**arguments, "max_chars": 1000}
    )
    assert explicit["text"] == "proof" * 200
    assert explicit["next_offset"] == 1000
    with pytest.raises(ServiceError) as error:
        await read_artifact(
            app.state.artifacts, running.session_id, {**arguments, "offset": repetitions * 5 + 1}
        )
    assert error.value.status_code == 422


@pytest.mark.parametrize("stream,expected", [("stdout", "proof\n"), ("stderr", "warning\n")])
async def test_registered_output_is_readable_in_its_session_without_reexecution(
    app, running, tmp_path, stream, expected
):
    process, operation = await launch(
        app,
        running,
        tmp_path,
        "import sys; sys.stdout.buffer.write(b'proof\\n'); sys.stderr.buffer.write(b'warning\\n')",
    )
    completed = await app.state.processes.wait(process.id)
    identifier = getattr(completed, stream + "_artifact_id")
    artifact = await app.state.artifacts.get(identifier)
    assert "session_id" not in artifact.origin
    first = await read_artifact(
        app.state.artifacts, running.session_id, {"artifact_id": identifier, "max_chars": 3}
    )
    assert first["text"] == expected[:3]
    assert first["next_offset"] == 3
    rest = await read_artifact(
        app.state.artifacts,
        running.session_id,
        {"artifact_id": identifier, "offset": 3},
    )
    assert rest["text"] == expected[3:]
    assert rest["next_offset"] is None
    assert first["digest"] == rest["digest"] == artifact.digest
    assert (await app.state.operations.get(operation.id)).status == "succeeded"
    processes = await app.state.processes.list_run(
        running.id, limit=50, cursor=None, snapshot_cursor=None
    )
    assert [item["id"] for item in processes.items] == [process.id]


async def test_registered_output_stays_private_to_its_actual_session(app, running, tmp_path):
    process, _ = await launch(app, running, tmp_path, "print('private proof')")
    completed = await app.state.processes.wait(process.id)
    with pytest.raises(ServiceError) as caught:
        await read_artifact(
            app.state.artifacts, "other-session", {"artifact_id": completed.stdout_artifact_id}
        )
    assert caught.value.status_code == 403


async def test_process_origin_without_the_registered_output_identity_grants_no_access(
    app, running, tmp_path
):
    process, _ = await launch(app, running, tmp_path, "print('registered proof')")
    completed = await app.state.processes.wait(process.id)
    async with app.state.connections.business.transaction() as transaction:
        orphan = await output_artifact(
            app.state.artifacts,
            b"unregistered proof",
            completed,
            "stdout",
            transaction,
            complete=True,
        )
    with pytest.raises(ServiceError) as caught:
        await read_artifact(app.state.artifacts, running.session_id, {"artifact_id": orphan})
    assert caught.value.status_code == 403


async def test_registered_binary_output_is_not_presented_as_utf8_text(app, running, tmp_path):
    process, _ = await launch(
        app, running, tmp_path, "import sys; sys.stdout.buffer.write(bytes([255, 0]))"
    )
    completed = await app.state.processes.wait(process.id)
    with pytest.raises(ServiceError) as caught:
        await read_artifact(
            app.state.artifacts,
            running.session_id,
            {"artifact_id": completed.stdout_artifact_id},
        )
    assert caught.value.status_code == 415
