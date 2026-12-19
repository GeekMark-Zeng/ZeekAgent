"""Saved command outputs must satisfy current module constraints before live publication."""

import hashlib

import pytest

from tests.runtime.test_command_publication import publication as publication
from tests.runtime.test_command_publication import publish
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.storage.internal.persistence.module_pipeline import (
    load_pipeline,
    save_pipeline,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.module_pipeline import ModulePipelinePlan
from zeekagent.domain.module_pipeline_state import (
    ModuleCheckRecord,
    ModuleDelivery,
    ModulePipelineState,
)


async def configure(fixture, *, dependent=True):
    plan = ModulePipelinePlan.model_validate(
        {
            "design_summary": "Two main-owned modules with explicit accepted inputs.",
            "requirements": {"behavior": "Preserve the declared module behavior."},
            "modules": [
                {
                    "id": identifier,
                    "owner_key": "main",
                    "objective": "Implement " + identifier,
                    "files": [identifier + ".txt"],
                    "acceptance_criteria": ["The declared output is correct."],
                    "depends_on": ["second"] if dependent and identifier == "first" else [],
                    "dependency_notes": "Requires the accepted second module.",
                    "parallel_notes": "Only declared inputs constrain development.",
                }
                for identifier in ("first", "second")
            ],
            "scopes": [
                {
                    "id": identifier,
                    "level": "overall" if identifier == "overall" else "module",
                    "module_ids": ["first", "second"] if identifier == "overall" else [identifier],
                    "requirement_ids": ["behavior"],
                    "check": {
                        "name": identifier,
                        "stage": "review",
                        "instructions": "Check the declared behavior against the source.",
                    },
                }
                for identifier in ("first", "second", "overall")
            ],
        }
    )
    state = ModulePipelineState(
        plan=plan,
        baseline_snapshot={"snapshot_id": "before"},
        owners={"main": "main"},
        deliveries={
            identifier: ModuleDelivery(
                module_id=identifier,
                version=1,
                snapshot={
                    "snapshot_id": "before",
                    "file_digests": {
                        path: "sha256:" + hashlib.sha256(data).hexdigest()
                        for path, data in fixture.source.items()
                    },
                },
                dependency_versions={"second": 1} if dependent and identifier == "first" else {},
                status="accepted",
                summary="Accepted module " + identifier,
                publication_key="delivery:" + identifier,
            )
            for identifier in ("first", "second")
        },
        checks={
            identifier: ModuleCheckRecord(
                scope_id=identifier,
                fingerprint="check:" + identifier,
                snapshot={"snapshot_id": "before"},
                module_versions={identifier: 1},
                status="passed",
                run_id=fixture.tools.run.id,
            )
            for identifier in ("first", "second")
        },
    )
    fixture.tools.configuration.delegation_task_id = None
    async with fixture.tools.journal.database.transaction() as transaction:
        return await save_pipeline(
            transaction.connection, fixture.tools.run.development_id, state, None
        )


async def update(fixture, mutate):
    async with fixture.tools.journal.database.transaction() as transaction:
        state = await load_pipeline(transaction.connection, fixture.tools.run.development_id)
        mutate(state)
        return await save_pipeline(
            transaction.connection, fixture.tools.run.development_id, state, state.revision
        )


async def current(fixture):
    async with fixture.tools.journal.database.engine.connect() as connection:
        return await load_pipeline(connection, fixture.tools.run.development_id)


async def test_dependency_invalidated_during_command_blocks_saved_output_and_its_replay(
    publication,
):
    f = publication
    command, before, after = await f.command({**f.source, "first.txt": b"private output"})
    await configure(f)
    await update(f, lambda state: setattr(state.deliveries["second"], "status", "stale"))
    blocked = await current(f)

    with pytest.raises(ServiceError, match="dependencies") as error:
        await publish(f, command, before, after, ["first.txt"])
    assert error.value.code == ErrorCode.PERMISSION_DENIED
    assert (f.tools.files.root / "first.txt").read_bytes() == b"old first"
    assert await current(f) == blocked
    rejected = await f.service.find_run_operation(f.tools.run.id, "command:publish")
    assert rejected.status == "failed" and rejected.result["status"] == "rejected"
    assert await f.service.get(command.id) == command

    await update(f, lambda state: setattr(state.deliveries["second"], "status", "accepted"))
    with pytest.raises(ServiceError, match="dependencies"):
        await publish(f, command, before, after, ["first.txt"])
    assert await f.service.find_run_operation(f.tools.run.id, "command:publish") == rejected
    assert (f.tools.files.root / "first.txt").read_bytes() == b"old first"


async def test_successful_publication_invalidates_delivery_but_replay_keeps_its_receipt(
    publication,
):
    f = publication
    command, before, after = await f.command({**f.source, "first.txt": b"published output"})
    await configure(f)
    result = await publish(f, command, before, after, ["first.txt"])
    state = await current(f)
    assert state.deliveries["first"].status == state.checks["first"].status == "stale"
    assert state.checks["second"].status == "passed"
    assert state.deliveries["second"].status == "accepted"

    await update(f, lambda state: setattr(state.deliveries["second"], "status", "stale"))
    (f.tools.files.root / "first.txt").write_bytes(b"later user edit")
    before_replay = await current(f)
    assert await publish(f, command, before, after, ["first.txt"]) == result
    assert (f.tools.files.root / "first.txt").read_bytes() == b"later user edit"
    assert await current(f) == before_replay


async def test_publication_checks_only_actual_changes_not_unused_declared_paths(publication):
    f = publication
    paths = ["first.txt", "second.txt"]
    command, before, after = await f.command(
        {**f.source, "first.txt": b"published output"}, declared=paths
    )
    await configure(f, dependent=False)
    await update(f, lambda state: setattr(state.checks["second"], "status", "failed"))
    result = await publish(f, command, before, after, paths)
    state = await current(f)
    assert result["published_paths"] == ["first.txt"]
    assert state.deliveries["first"].status == "stale"
    assert state.deliveries["second"].status == "accepted"
    assert state.checks["second"].status == "failed"
    assert (f.tools.files.root / "second.txt").read_bytes() == b"old second"


async def test_no_change_publication_does_not_invalidate_or_require_ready_module_inputs(
    publication,
):
    f = publication
    command, before, after = await f.command(f.source, declared=["first.txt"])
    await configure(f)
    await update(f, lambda state: setattr(state.deliveries["second"], "status", "stale"))
    initial = await current(f)
    result = await publish(f, command, before, after, ["first.txt"])
    assert result["published_paths"] == []
    assert await current(f) == initial
    assert (f.tools.files.root / "first.txt").read_bytes() == b"old first"


async def test_reaccepted_dependency_cannot_publish_output_from_its_previous_contents(publication):
    f = publication
    command, before, after = await f.command({**f.source, "first.txt": b"outdated output"})
    await configure(f)
    replacement = b"new accepted dependency"

    def replace_dependency(state):
        dependency = state.deliveries["second"]
        dependency.version = 2
        dependency.snapshot["file_digests"]["second.txt"] = (
            "sha256:" + hashlib.sha256(replacement).hexdigest()
        )
        state.deliveries["first"].status = "stale"

    await update(f, replace_dependency)
    (f.tools.files.root / "second.txt").write_bytes(replacement)
    initial = await current(f)
    with pytest.raises(ServiceError, match="module input changed") as error:
        await publish(f, command, before, after, ["first.txt"])
    assert error.value.code == ErrorCode.PERMISSION_DENIED
    assert (f.tools.files.root / "first.txt").read_bytes() == b"old first"
    assert (f.tools.files.root / "second.txt").read_bytes() == replacement
    assert await current(f) == initial
    assert await f.service.get(command.id) == command
