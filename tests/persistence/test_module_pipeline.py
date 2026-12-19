"""Pipeline persistence keeps progress and unrelated development state behind CAS."""

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from tests.persistence.test_transactions import connections as connections
from tests.persistence.test_transactions import database as database
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    activate_development_execution,
    admit_development,
    get_development,
    save,
)
from zeekagent.adapters.storage.internal.persistence.module_pipeline import (
    load_pipeline,
    save_pipeline,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.module_pipeline import ModulePipelinePlan
from zeekagent.domain.module_pipeline_state import (
    ModuleCheckRecord,
    ModuleDelivery,
    ModulePipelineState,
    ModuleRepairBatch,
)
from zeekagent.domain.resources import SessionCreate
from zeekagent.domain.verification import VerificationReport


def state() -> ModulePipelineState:
    plan = ModulePipelinePlan.model_validate(
        {
            "design_summary": "Use the existing single-file implementation.",
            "requirements": {"display": "Render the application."},
            "modules": [
                {
                    "id": "screen",
                    "owner_key": "ui",
                    "objective": "Render the application.",
                    "files": ["screen.js"],
                    "acceptance_criteria": ["The application renders."],
                    "parallel_notes": "One writer owns the implementation.",
                }
            ],
            "scopes": [
                {
                    "id": "application",
                    "level": "overall",
                    "module_ids": ["screen"],
                    "requirement_ids": ["display"],
                    "check": {
                        "name": "application",
                        "stage": "test",
                        "instructions": "Verify that the application renders.",
                    },
                }
            ],
        }
    )
    return ModulePipelineState(
        plan=plan,
        baseline_snapshot={"snapshot_id": "baseline"},
        owners={"ui": "developer-1"},
        repair_limit=3,
    )


async def development(database):
    response = await ResourceService(database).create_session(
        SessionCreate(
            workspace_id=None,
            execution_mode="trusted_local",
        ),
        "pipeline-session",
    )
    async with database.transaction() as transaction:
        admission = await admit_development(
            transaction.connection,
            session_id=response.body["id"],
            run_id="run-1",
            text="Render the application",
        )
        await activate_development_execution(
            transaction.connection, admission.development_id, "run-1", admission.execution_epoch
        )
    return admission.development_id


async def test_pipeline_creation_is_explicit_and_preserves_development_fields(database):
    identifier = await development(database)
    async with database.transaction() as transaction:
        before = await get_development(transaction.connection, identifier)
        assert await load_pipeline(transaction.connection, identifier) is None
        created = await save_pipeline(transaction.connection, identifier, state(), None)

    async with database.engine.connect() as connection:
        current = await get_development(connection, identifier)
        assert await load_pipeline(connection, identifier) == created
    assert created.revision == 1
    assert current.revision == before.revision + 1
    assert current.model_dump(exclude={"module_pipeline", "revision", "updated_at"}) == (
        before.model_dump(exclude={"module_pipeline", "revision", "updated_at"})
    )


async def test_existing_pipeline_cannot_be_recreated_or_overwritten_by_a_stale_revision(database):
    identifier = await development(database)
    async with database.transaction() as transaction:
        created = await save_pipeline(transaction.connection, identifier, state(), None)
        updated = await save_pipeline(transaction.connection, identifier, created, created.revision)

    for expected in (None, created.revision):
        with pytest.raises(ServiceError) as error:
            async with database.transaction() as transaction:
                await save_pipeline(transaction.connection, identifier, created, expected)
        assert error.value.code == ErrorCode.VERSION_CONFLICT
        assert error.value.status_code == 409
    async with database.engine.connect() as connection:
        assert await load_pipeline(connection, identifier) == updated


async def test_update_requires_an_existing_pipeline(database):
    identifier = await development(database)
    with pytest.raises(ServiceError) as error:
        async with database.transaction() as transaction:
            await save_pipeline(transaction.connection, identifier, state(), 1)
    assert error.value.code == ErrorCode.VERSION_CONFLICT
    async with database.engine.connect() as connection:
        assert await load_pipeline(connection, identifier) is None


async def test_pipeline_roundtrip_retains_versions_evidence_and_partial_repair_dispatch(database):
    identifier = await development(database)
    pipeline = state()
    pipeline.deliveries["screen"] = ModuleDelivery(
        module_id="screen",
        version=2,
        snapshot={"snapshot_id": "delivery-2"},
        dependency_versions={},
        status="accepted",
        summary="The view is implemented.",
        publication_key="delivery-event-2",
        owner_epoch=3,
    )
    pipeline.publication_receipts["old-publication"] = pipeline.deliveries["screen"].model_copy(
        update={"version": 1, "publication_key": "old-publication"}
    )
    pipeline.checks["application"] = ModuleCheckRecord(
        scope_id="application",
        fingerprint="inputs-2",
        snapshot={"snapshot_id": "check-2"},
        module_versions={"screen": 2},
        status="passed",
        task_id="tester-1",
        run_id="run-1",
        report=VerificationReport(
            status="passed",
            summary="Rendering was observed.",
            findings=[],
            affected_paths=[],
            dependency_paths=["screen.js"],
            process_ids=["process-1"],
        ),
        receipts=[{"id": "process-1", "exit_code": 0}],
        attempts=1,
    )
    pipeline.repair_batches.append(
        ModuleRepairBatch(
            id="batch-1",
            module_ids=["screen"],
            scope_ids=["application"],
            feedback="Fix the initial render before retrying.",
            dispatched=["developer-1"],
            fingerprint="failure-1",
            check_fingerprints={"application": "inputs-1"},
        )
    )
    pipeline.repair_requests["repair-call-1"] = "batch-1"
    async with database.transaction() as transaction:
        created = await save_pipeline(transaction.connection, identifier, pipeline, None)
    async with database.engine.connect() as connection:
        restored = await load_pipeline(connection, identifier)

    assert restored == created
    assert restored is not None
    assert restored.deliveries["screen"].version == 2
    assert restored.checks["application"].receipts == [{"id": "process-1", "exit_code": 0}]
    assert restored.repair_batches[0].dispatched == ["developer-1"]
    assert restored.owners == {"ui": "developer-1"}
    assert restored.publication_receipts["old-publication"].version == 1
    assert restored.repair_requests == {"repair-call-1": "batch-1"}
    assert restored.repair_batches[0].check_fingerprints == {"application": "inputs-1"}


async def test_unrelated_development_update_does_not_discard_pipeline_progress(database):
    identifier = await development(database)
    async with database.transaction() as transaction:
        created = await save_pipeline(transaction.connection, identifier, state(), None)
        current = await get_development(transaction.connection, identifier)
        await save(transaction.connection, current, status="paused", active_run_id=None)
    async with database.transaction() as transaction:
        updated = await save_pipeline(transaction.connection, identifier, created, created.revision)
    async with database.engine.connect() as connection:
        current = await get_development(connection, identifier)

    assert current.status == "paused"
    assert current.active_run_id is None
    assert current.module_pipeline == updated
    assert updated.revision == created.revision + 1


async def test_transaction_rollback_keeps_pipeline_absent(database):
    identifier = await development(database)
    with pytest.raises(RuntimeError, match="Abort"):
        async with database.transaction() as transaction:
            await save_pipeline(transaction.connection, identifier, state(), None)
            raise RuntimeError("Abort the transaction")
    async with database.engine.connect() as connection:
        assert await load_pipeline(connection, identifier) is None


async def test_saved_pipeline_pins_its_baseline_without_duplicate_pins(database):
    identifier = await development(database)
    async with database.transaction() as transaction:
        saved = await save_pipeline(transaction.connection, identifier, state(), None)
    async with database.transaction() as transaction:
        await save_pipeline(transaction.connection, identifier, saved, saved.revision)
    async with database.engine.connect() as connection:
        pins = list(
            await connection.scalars(
                select(retention_pins.c.target_id).where(
                    retention_pins.c.owner_kind == "development",
                    retention_pins.c.owner_id == identifier,
                )
            )
        )
    assert pins == ["baseline"]


def test_state_rejects_owner_bindings_outside_the_approved_plan():
    payload = state().model_dump()
    payload["owners"] = {"unknown": "developer-2"}

    with pytest.raises(ValidationError, match="owner keys"):
        ModulePipelineState.model_validate(payload)


def test_state_rejects_delivery_records_stored_under_another_module():
    payload = state().model_dump()
    payload["deliveries"] = {
        "other": {
            "module_id": "screen",
            "version": 1,
            "snapshot": {},
            "summary": "Delivered.",
            "publication_key": "publication-1",
        }
    }

    with pytest.raises(ValidationError, match="keyed"):
        ModulePipelineState.model_validate(payload)


def test_state_rejects_check_records_stored_under_another_scope():
    payload = state().model_dump()
    payload["checks"] = {
        "other": {
            "scope_id": "application",
            "fingerprint": "inputs-1",
            "snapshot": {},
            "module_versions": {"screen": 1},
            "run_id": "run-1",
        }
    }

    with pytest.raises(ValidationError, match="keyed"):
        ModulePipelineState.model_validate(payload)


def test_state_rejects_repair_batches_beyond_the_task_budget():
    payload = state().model_dump()
    payload["repair_limit"] = 0
    payload["repair_batches"] = [
        {
            "id": "batch-1",
            "module_ids": ["screen"],
            "scope_ids": ["application"],
            "feedback": "Fix rendering.",
            "fingerprint": "failure-1",
        }
    ]

    with pytest.raises(ValidationError, match="budget"):
        ModulePipelineState.model_validate(payload)


def test_state_rejects_receipts_that_reference_unknown_repair_batches():
    payload = state().model_dump()
    payload["repair_requests"] = {"request-1": "missing"}

    with pytest.raises(ValidationError, match="recorded repair batches"):
        ModulePipelineState.model_validate(payload)
