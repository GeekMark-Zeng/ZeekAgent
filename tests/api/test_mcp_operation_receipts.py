"""MCP reconciliation rejects broken references before changing operation state."""

import json

import pytest
from mcp.types import InputRequiredResult
from sqlalchemy import update

from tests.api.test_artifacts import upload
from tests.api.test_operation_receipts import resolve_receipt
from tests.api.test_operations import app as app
from tests.api.test_operations import client as client
from tests.api.test_operations import register
from tests.api.test_operations import running as running
from zeekagent.adapters.engines.langgraph.execution.internal.application.tool_artifacts import (
    publish_tool_artifact,
)
from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts


@pytest.fixture
async def round_receipt(app, client, running):
    action = {"kind": "mcp_round", "parent_operation_id": "parent", "round": 0}
    operation = await register(app, running, action=action)
    lease = await app.state.operations.record_start(operation.id, operation.version)
    operation = await app.state.operations.record_result(lease, "unknown", None)
    artifact = (
        await upload(client, data=b'{"content": []}', purpose="evidence", key="receipt")
    ).json()
    return operation.model_dump(mode="json"), artifact


@pytest.mark.parametrize(
    "invalid", ["null", "missing-id", "empty-id", "missing-type", "string-type"]
)
async def test_mcp_round_requires_artifact_reference_and_boolean_discriminator(
    app, client, round_receipt, invalid
):
    operation, artifact = round_receipt
    receipt = {
        "null": None,
        "missing-id": {"input_required": False},
        "empty-id": {"artifact_id": "", "input_required": False},
        "missing-type": {"artifact_id": artifact["id"]},
        "string-type": {"artifact_id": artifact["id"], "input_required": "false"},
    }[invalid]
    rejected = await resolve_receipt(client, operation, artifact, receipt)
    assert rejected.status_code == 422, rejected.text
    assert (await app.state.operations.get(operation["id"])).model_dump(mode="json") == operation


@pytest.mark.parametrize(
    "failure,expected", [("missing", 404), ("bytes-missing", 503), ("corrupt", 503)]
)
async def test_mcp_receipt_requires_available_verified_bytes(
    app, client, round_receipt, failure, expected
):
    operation, artifact = round_receipt
    if failure != "missing":
        path = app.state.artifacts.blobs.root / artifact["digest"][7:]
        if failure == "bytes-missing":
            path.unlink()
        else:
            path.write_bytes(b"corrupt")
    receipt = {
        "artifact_id": "missing-artifact" if failure == "missing" else artifact["id"],
        "input_required": False,
    }
    rejected = await resolve_receipt(client, operation, artifact, receipt)
    assert rejected.status_code == expected, rejected.text
    assert (await app.state.operations.get(operation["id"])).status == "unknown"


async def test_mcp_receipt_rejects_result_generated_for_another_operation(
    app, client, running, round_receipt
):
    operation, evidence = round_receipt
    other = await register(app, running, key="other")
    artifact = await publish_tool_artifact(
        app.state.artifacts, other, running, b'{"content": []}', "application/json", "result.json"
    )
    rejected = await resolve_receipt(
        client, operation, evidence, {"artifact_id": artifact.id, "input_required": False}
    )
    assert rejected.status_code == 422, rejected.text
    assert (await app.state.operations.get(operation["id"])).status == "unknown"


async def test_mcp_receipt_rechecks_metadata_before_committing_resolution(
    app, client, round_receipt, monkeypatch
):
    operation, artifact = round_receipt
    content = app.state.artifacts.content

    async def replaced(identifier):
        saved, data = await content(identifier)
        changed = saved.model_copy(update={"status": "unavailable"})
        async with app.state.connections.business.engine.begin() as connection:
            await connection.execute(
                update(artifacts)
                .where(artifacts.c.id == identifier)
                .values(snapshot_json=changed.model_dump(mode="json"))
            )
        return saved, data

    evidence = (
        await upload(client, data=b"Verified manually", purpose="evidence", key="evidence")
    ).json()

    async def replace_result(identifier):
        return (
            await replaced(identifier)
            if identifier == artifact["id"]
            else await content(identifier)
        )

    monkeypatch.setattr(app.state.artifacts, "content", replace_result)
    rejected = await resolve_receipt(
        client, operation, evidence, {"artifact_id": artifact["id"], "input_required": False}
    )
    assert rejected.status_code == 409, rejected.text
    assert (await app.state.operations.get(operation["id"])).model_dump(mode="json") == operation


@pytest.mark.parametrize("wire_names", [False, True])
async def test_mcp_receipt_rejects_state_only_round_unsupported_by_the_adapter(
    app, client, round_receipt, wire_names
):
    operation, evidence = round_receipt
    native = InputRequiredResult(requestState="opaque-server-state")
    artifact = (
        await upload(
            client,
            data=native.model_dump_json(by_alias=wire_names).encode(),
            purpose="evidence",
            key="continuation",
        )
    ).json()
    rejected = await resolve_receipt(
        client, operation, evidence, {"artifact_id": artifact["id"], "input_required": True}
    )
    assert rejected.status_code == 422, rejected.text
    assert (await app.state.operations.get(operation["id"])).status == "unknown"


@pytest.mark.parametrize(
    "value,flag",
    [
        ({"resultType": "input_required", "inputRequests": {}}, True),
        ({"resultType": "input_required", "requestState": "state", "content": []}, False),
        ({"result_type": "input_required", "request_state": "state", "content": []}, False),
        (
            {"resultType": "input_required", "result_type": "different", "requestState": "state"},
            True,
        ),
        (
            {"resultType": "input_required", "inputRequests": {"roots": {"method": "roots/list"}}},
            True,
        ),
    ],
)
async def test_mcp_receipt_rejects_inconsistent_or_empty_input_required_result(
    app, client, round_receipt, value, flag
):
    operation, evidence = round_receipt
    artifact = (
        await upload(
            client, data=json.dumps(value).encode(), purpose="evidence", key="invalid-required"
        )
    ).json()
    rejected = await resolve_receipt(
        client, operation, evidence, {"artifact_id": artifact["id"], "input_required": flag}
    )
    assert rejected.status_code == 422, rejected.text
    assert (await app.state.operations.get(operation["id"])).status == "unknown"
