"""External file reconciliation validates evidence without repeating the effect."""

import copy
import json

import pytest
from sqlalchemy import select, update

from tests.api.test_artifacts import upload
from tests.api.test_external_reads import decision
from tests.api.test_external_writes import external_writer as external_writer
from tests.api.test_external_writes import running_service as running_service
from tests.api.test_external_writes import write_turn
from tests.api.test_operation_receipts import resolve_receipt
from tests.api.test_operations import evidence
from tests.api.test_run_execution import wait_status
from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
    OperationService,
)
from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins


@pytest.fixture
async def unknown_external(external_writer, monkeypatch, request):
    app, client, probe, _, target, _ = external_writer
    kind = getattr(request.node, "callspec", None)
    kind = kind.params.get("kind", "overwrite") if kind else "overwrite"
    arguments = {"path": str(target), "expected_digest": content_digest(b"original content")}
    name = "write_file"
    if kind == "create":
        target = target.parent / "new.bin"
        arguments = {"path": str(target), "content": "AP8=", "encoding": "base64"}
    elif kind == "edit":
        name = "edit_file"
        arguments["edits"] = [{"old_text": "original", "new_text": "new"}]
    elif kind == "batch":
        name = "edit_file"
        arguments["edits"] = [
            {"old_text": "original", "new_text": "intermediate"},
            {"old_text": "intermediate", "new_text": "new"},
        ]
    elif kind == "delete":
        name = "delete_file"
    else:
        arguments["content"] = "new content"
    saved = []
    record = OperationService.record_result

    async def lose_receipt(self, lease, status, result):
        if (
            lease.operation.normalized_action.get("kind") == "external_file"
            and status == "succeeded"
        ):
            saved.append(copy.deepcopy(result))
            raise OSError("The external file receipt was lost.")
        return await record(self, lease, status, result)

    monkeypatch.setattr(OperationService, "record_result", lose_receipt)
    run = await write_turn(external_writer, arguments, name=name)
    assert run["status"] == "waiting_approval", run
    await decision(client, run)
    stopped = await wait_status(client, run["id"], {"recovery_required", "succeeded", "failed"})
    assert stopped["status"] == "recovery_required", stopped
    monkeypatch.setattr(OperationService, "record_result", record)
    operations = await client.get(f"/api/v1/runs/{run['id']}/operations")
    assert operations.status_code == 200, operations.text
    (operation,) = operations.json()["items"]
    assert operation["status"] == "unknown" and len(probe.requests) == 1
    return app, client, probe, stopped, operation, saved[0], await evidence(client), target


@pytest.mark.parametrize(
    "invalid", ["missing", "path", "root", "identity", "digest", "stage", "null", "extra"]
)
async def test_external_receipt_rejects_mismatched_fields_and_can_be_corrected(
    unknown_external, invalid
):
    _, client, _, _, operation, good, proof, _ = unknown_external
    bad = copy.deepcopy(good)
    if invalid == "missing":
        bad = None
    elif invalid in {"path", "root", "identity", "digest"}:
        field = {"root": "root_path", "identity": "operation_id"}.get(invalid, invalid)
        bad[field] = "incorrect"
    elif invalid == "stage":
        bad["after_file_artifact_id"] = good["before_file_artifact_id"]
    elif invalid == "null":
        bad["before_file_artifact_id"] = None
    else:
        bad["invented"] = True
    rejected = await resolve_receipt(client, operation, proof, bad)
    assert rejected.status_code == 422, rejected.text
    assert (await client.get(f"/api/v1/operations/{operation['id']}")).json() == operation
    accepted = await resolve_receipt(client, operation, proof, good)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["result"] == good
    assert (await resolve_receipt(client, operation, proof, good)).json() == accepted.json()


@pytest.mark.parametrize("kind", ["create", "overwrite", "edit", "batch", "delete"])
@pytest.mark.parametrize("available", [True, False])
async def test_external_receipt_resumes_with_truthful_evidence_and_preserves_later_edits(
    unknown_external, kind, available
):
    app, client, probe, run, operation, receipt, proof, target = unknown_external
    if not available:
        receipt.update(
            artifact_status="unavailable", before_file_artifact_id=None, after_file_artifact_id=None
        )
    accepted = await resolve_receipt(client, operation, proof, receipt)
    assert accepted.status_code == 200, accepted.text
    target.write_text("later user edit")

    async def resume(version, key):
        return await client.post(
            f"/api/v1/runs/{run['id']}/resume",
            headers={"If-Match": f'"{version}"', "Idempotency-Key": key},
            json={
                "expected_version": version,
                "expected_generation": run["generation"],
                "action": "continue",
                "checkpoint_ref": run["checkpoint_ref"],
            },
        )

    stale = await resume(run["version"], "stale-resume")
    assert stale.status_code == 412 and stale.json()["error"]["code"] == "version_conflict"
    reviewed = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert reviewed["version"] == run["version"] + 1
    assert reviewed["generation"] == run["generation"]
    assert reviewed["checkpoint_ref"] == run["checkpoint_ref"]
    assert reviewed["status"] == "recovery_required"
    resumed = await resume(reviewed["version"], "resume")
    assert resumed.status_code == 202, resumed.text
    final = await wait_status(client, run["id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded", final
    assert target.read_text() == "later user edit" and len(probe.requests) == 2
    tool = next(item for item in probe.requests[-1]["messages"] if item["role"] == "tool")
    assert json.loads(tool["content"]) == receipt
    async with app.state.connections.business.engine.connect() as connection:
        pinned = set(
            await connection.scalars(
                select(retention_pins.c.target_id).where(
                    retention_pins.c.owner_kind == "operation_resolution"
                )
            )
        )
    assert {
        value for key, value in receipt.items() if key.endswith("artifact_id") and value
    } <= pinned


@pytest.mark.parametrize("failure,expected", [("missing", 404), ("corrupt", 503), ("origin", 422)])
async def test_external_receipt_requires_readable_matching_artifacts(
    unknown_external, failure, expected
):
    app, client, _, _, operation, good, proof, _ = unknown_external
    artifact = await app.state.artifacts.get(good["after_file_artifact_id"])
    if failure == "missing":
        good["after_file_artifact_id"] = "missing-artifact"
    elif failure == "corrupt":
        (app.state.artifacts.blobs.root / artifact.digest[7:]).write_bytes(b"damaged")
    else:
        snapshot = artifact.model_dump(mode="json")
        snapshot["origin"]["operation_id"] = "other-operation"
        async with app.state.connections.business.transaction() as transaction:
            await transaction.connection.execute(
                update(artifacts)
                .where(artifacts.c.id == artifact.id)
                .values(snapshot_json=snapshot)
            )
    rejected = await resolve_receipt(client, operation, proof, good)
    assert rejected.status_code == expected, rejected.text
    assert (await client.get(f"/api/v1/operations/{operation['id']}")).json() == operation


async def test_external_evidence_is_discoverable_and_uploaded_replacement_has_provenance(
    unknown_external,
):
    app, client, _, run, operation, good, proof, _ = unknown_external
    listed = (await client.get(f"/api/v1/runs/{run['id']}/artifacts")).json()["items"]
    assert {good["before_file_artifact_id"], good["after_file_artifact_id"]} <= {
        item["id"] for item in listed
    }
    replacement = (
        await upload(client, data=b"new content", purpose="evidence", key="replacement")
    ).json()
    good["after_file_artifact_id"] = replacement["id"]
    accepted = await resolve_receipt(client, operation, proof, good)
    assert accepted.status_code == 200, accepted.text
    result_id = accepted.json()["result"]["after_file_artifact_id"]
    assert result_id != replacement["id"]
    resource = await app.state.artifacts.get(result_id)
    assert resource.origin["reconciled_from"] == replacement["id"]
    assert (
        resource.origin["operation_id"] == operation["id"]
        and resource.origin["file_stage"] == "after"
    )
    assert (await client.get(f"/api/v1/artifacts/{result_id}/content")).content == b"new content"
    listed = (await client.get(f"/api/v1/runs/{run['id']}/artifacts")).json()["items"]
    assert result_id in {item["id"] for item in listed}


@pytest.mark.parametrize("kind", ["overwrite", "edit", "batch"])
async def test_consistent_uploaded_bytes_must_match_the_frozen_write_or_edit(
    unknown_external, kind
):
    _, client, _, _, operation, good, proof, _ = unknown_external
    replacement = (
        await upload(client, data=b"different content", purpose="evidence", key="wrong")
    ).json()
    good.update(after_file_artifact_id=replacement["id"], digest=replacement["digest"])
    rejected = await resolve_receipt(client, operation, proof, good)
    assert rejected.status_code == 422, rejected.text
    assert (await client.get(f"/api/v1/operations/{operation['id']}")).json() == operation


async def test_external_receipt_rechecks_evidence_before_committing(unknown_external, monkeypatch):
    app, client, _, _, operation, good, proof, _ = unknown_external
    service = app.state.operations.artifacts
    read = service.content

    async def change_after_read(identifier):
        resource, data = await read(identifier)
        if identifier == good["after_file_artifact_id"]:
            snapshot = resource.model_dump(mode="json")
            snapshot["origin"]["run_id"] = "changed-run"
            async with service.database.transaction() as transaction:
                await transaction.connection.execute(
                    update(artifacts)
                    .where(artifacts.c.id == identifier)
                    .values(snapshot_json=snapshot)
                )
        return resource, data

    monkeypatch.setattr(service, "content", change_after_read)
    rejected = await resolve_receipt(client, operation, proof, good)
    assert rejected.status_code == 409, rejected.text
    assert (await client.get(f"/api/v1/operations/{operation['id']}")).json() == operation
    async with service.database.engine.connect() as connection:
        assert not await connection.scalar(
            select(retention_pins.c.target_id).where(
                retention_pins.c.owner_kind == "operation_resolution"
            )
        )
