"""Durable process API behavior using actual native commands and immutable output."""

import asyncio
import io
import json
import sys
import zipfile

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_exports import accept as accept_export
from tests.api.test_exports import execute as execute_export
from tests.api.test_operations import app as app
from tests.api.test_operations import client as client
from tests.api.test_operations import register
from tests.api.test_operations import running as running
from zeekagent.adapters.engines.langgraph.agent.internal.tools.process_tools import process_tool
from zeekagent.adapters.storage.internal.persistence.event_log import EventLog, EventScope
from zeekagent.domain.errors import ServiceError


async def launch(app, run, tmp_path, code, key="process"):
    operation = await register(app, run, key=key)

    async def authorize():
        assert (await app.state.runs.get(run.id)).status == "running"

    resource = await app.state.processes.launch(
        operation,
        run,
        "attempt-process",
        [sys.executable, "-c", code],
        tmp_path,
        10,
        authorize,
    )
    return resource, operation


async def test_process_output_events_artifacts_and_stable_readback(app, client, running, tmp_path):
    resource, operation = await launch(
        app, running, tmp_path, "import sys; print('out'); print('err', file=sys.stderr)"
    )
    result = await app.state.processes.wait(resource.id)
    assert result.status == "exited"
    assert result.exit_code == 0
    assert_design_schema("Process", result.model_dump(mode="json"))
    response = await client.get(f"/api/v1/processes/{resource.id}")
    assert response.status_code == 200
    assert response.json() == result.model_dump(mode="json")
    page = (await client.get(f"/api/v1/runs/{running.id}/processes")).json()
    assert_design_schema("ProcessPage", page)
    assert page["items"] == [response.json()]
    for name, expected in [("stdout", b"out"), ("stderr", b"err")]:
        artifact = getattr(result, f"{name}_artifact_id")
        content = await client.get(f"/api/v1/artifacts/{artifact}/content")
        assert content.content.strip() == expected
    recorded = await app.state.operations.get(operation.id)
    assert recorded.status == "succeeded"
    assert recorded.result["process_id"] == resource.id
    log = EventLog(app.state.connections.business)
    scope = EventScope(run_id=running.id)
    cursor = await log.start(scope, cursor=None, initial="replay")
    events = (await log.read(scope, cursor)).events
    output = [event for event in events if event.type == "process.output"]
    assert {item.payload["stream"] for item in output} == {"stdout", "stderr"}
    collected = {"stdout": b"", "stderr": b""}
    for item in output:
        assert_design_schema("ProcessOutputEvent", item.model_dump(mode="json"))
        stream = item.payload["stream"]
        assert item.payload["output_offset"] == len(collected[stream])
        content = await client.get(f"/api/v1/artifacts/{item.payload['artifact_id']}/content")
        assert content.status_code == 200
        collected[stream] += content.content
    assert collected["stdout"].strip() == b"out"
    assert collected["stderr"].strip() == b"err"
    generated = (await client.get(f"/api/v1/runs/{running.id}/artifacts")).json()["items"]
    assert {item["id"] for item in generated} == {
        result.stdout_artifact_id,
        result.stderr_artifact_id,
    }


async def test_stop_is_versioned_idempotent_and_terminates_owned_process(
    app, client, running, tmp_path
):
    resource, _ = await launch(app, running, tmp_path, "import time; time.sleep(20)")
    for _ in range(100):
        current = await app.state.processes.get(resource.id)
        if current.status == "running":
            break
        await asyncio.sleep(0.02)
    assert current.status == "running"
    headers = {"If-Match": f'"{current.version}"', "Idempotency-Key": "stop"}
    body = {"expected_version": current.version, "expected_generation": current.generation}
    wrong = await client.post(
        f"/api/v1/processes/{resource.id}/stop",
        headers=headers,
        json={**body, "expected_generation": 99},
    )
    assert wrong.status_code == 409
    response = await client.post(
        f"/api/v1/processes/{resource.id}/stop", headers=headers, json=body
    )
    assert response.status_code == 202, response.text
    assert response.headers["Location"] == f"/api/v1/processes/{resource.id}"
    assert response.headers["ETag"] == f'"{response.json()["version"]}"'
    result = await app.state.processes.wait(resource.id)
    assert result.status == "exited"
    assert result.termination_reason == "cancelled"
    assert result.exit_code != 0
    assert (
        await client.post(f"/api/v1/processes/{resource.id}/stop", headers=headers, json=body)
    ).json() == response.json()


async def test_capacity_admission_is_atomic_across_concurrent_launches(app, running, tmp_path):
    app.state.processes.settings.max_processes = 1
    outcomes = await asyncio.gather(
        launch(app, running, tmp_path, "import time; time.sleep(20)", "one"),
        launch(app, running, tmp_path, "import time; time.sleep(20)", "two"),
        return_exceptions=True,
    )
    try:
        assert len([item for item in outcomes if isinstance(item, tuple)]) == 1
        errors = [item for item in outcomes if isinstance(item, ServiceError)]
        assert len(errors) == 1
        assert "process limit" in errors[0].message
    finally:
        await app.state.processes.stop_run(running.id)


async def test_unknown_process_is_not_controlled_by_a_stale_os_pid(app, client):
    response = await client.get("/api/v1/processes/999999")
    assert response.status_code == 404


async def test_cancelled_run_waiter_cleans_up_its_processes(app, running, tmp_path):
    resource, _ = await launch(app, running, tmp_path, "import time; time.sleep(20)")
    waiter = asyncio.create_task(app.state.processes.wait_run(running.id))
    await asyncio.sleep(0.05)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    assert resource.id not in app.state.processes.active


async def test_process_tools_wait_without_cancelling_and_enforce_run_ownership(
    app, running, tmp_path
):
    resource, _ = await launch(app, running, tmp_path, "import time; time.sleep(20)")
    with pytest.raises(ServiceError) as error:
        await process_tool(app.state.processes, "other-run", "stop_process", resource.id, "wrong")
    assert error.value.status_code == 403
    waiting = await process_tool(
        app.state.processes, running.id, "get_process", resource.id, "get", 1
    )
    assert waiting["status"] == "running"
    await process_tool(app.state.processes, running.id, "stop_process", resource.id, "stop-tool")
    result = await app.state.processes.wait(resource.id)
    assert result.termination_reason == "cancelled"


async def test_trailing_invalid_output_is_visible_and_raw_bytes_are_preserved(
    app, running, tmp_path
):
    resource, _ = await launch(
        app,
        running,
        tmp_path,
        "import sys; sys.stdout.buffer.write(bytes([226])); sys.stdout.flush()",
    )
    result = await app.state.processes.wait(resource.id)
    _, raw = await app.state.artifacts.content(result.stdout_artifact_id)
    assert raw == b"\xe2"
    log = EventLog(app.state.connections.business)
    scope = EventScope(run_id=running.id)
    cursor = await log.start(scope, cursor=None, initial="replay")
    events = (await log.read(scope, cursor)).events
    assert (
        "".join(event.payload["text"] for event in events if event.type == "process.output")
        == "\ufffd"
    )


async def test_export_includes_complete_command_output_and_excludes_stream_chunks(
    app, client, running, tmp_path
):
    resource, _ = await launch(
        app, running, tmp_path, "import sys; print('out'); print('err', file=sys.stderr)"
    )
    result = await app.state.processes.wait(resource.id)
    response = await accept_export(client, running.session_id, include_artifacts=True)
    assert response.status_code == 202, response.text
    _, job = await execute_export(app)
    _, data = await app.state.artifacts.content(job.result.artifact_id)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        attached = [name for name in archive.namelist() if name.startswith("attachments/")]
        assert len(attached) == 2
        assert {archive.read(name).strip() for name in attached} == {b"out", b"err"}
        manifest = json.loads(archive.read("manifest.json"))
        assert {item["id"] for item in manifest["artifacts"]} == {
            result.stdout_artifact_id,
            result.stderr_artifact_id,
        }
