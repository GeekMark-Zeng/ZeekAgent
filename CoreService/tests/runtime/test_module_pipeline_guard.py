"""Module admission and writes retain stable owners, dependency versions, and evidence."""

from types import SimpleNamespace

import pytest

from tests.api.test_agent_task_controls import assigned as assigned
from tests.api.test_artifacts import app as app
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.module_pipeline import ModulePipelinePlan, ModuleVerificationScope
from zeekagent.domain.module_pipeline_state import (
    ModuleCheckRecord,
    ModuleDelivery,
    ModulePipelineState,
    ModuleRepairBatch,
)
from zeekagent.domain.verification import VerificationReport
from zeekagent.integrations.file_reads import ReadOnlyFiles
from zeekagent.persistence.file_ownership import claim_files, settle_files, temporary_main_execution
from zeekagent.persistence.module_pipeline import load_pipeline, save_pipeline
from zeekagent.runtime.module_pipeline_guard import (
    admit_module_owner,
    authorize_module_write,
    module_task_ready,
    require_owner_deliveries,
)


def plan():
    return ModulePipelinePlan.model_validate(
        {
            "design_summary": "Use two owners with explicit module inputs.",
            "requirements": {"feature": "Implement the requested feature."},
            "modules": [
                {
                    "id": identifier,
                    "owner_key": owner,
                    "objective": "Implement " + identifier,
                    "files": [identifier + ".txt"],
                    "acceptance_criteria": ["The behavior works."],
                    "depends_on": dependencies,
                    "dependency_notes": "Requires the accepted upstream output.",
                    "parallel_notes": "Develop only after declared inputs are accepted.",
                }
                for identifier, owner, dependencies in [
                    ("a", "first", []),
                    ("b", "second", ["a"]),
                    ("c", "first", []),
                ]
            ],
            "scopes": [
                {
                    "id": identifier,
                    "level": "overall" if identifier == "overall" else "module",
                    "module_ids": ["a", "b", "c"] if identifier == "overall" else [identifier],
                    "requirement_ids": ["feature"],
                    "check": {
                        "name": identifier,
                        "stage": "test",
                        "instructions": "Verify observable module behavior.",
                    },
                }
                for identifier in ["a", "b", "c", "overall"]
            ],
        }
    )


def delivery(identifier, *, version=1, status="accepted"):
    return ModuleDelivery(
        module_id=identifier,
        version=version,
        snapshot={"snapshot_id": identifier + str(version)},
        dependency_versions={"a": 1} if identifier == "b" else {},
        status=status,
        summary="Implemented " + identifier,
        publication_key=identifier + str(version),
    )


def check(identifier, *, failed=False):
    return ModuleCheckRecord(
        scope_id=identifier,
        fingerprint=identifier + "-inputs-1",
        snapshot={"snapshot_id": identifier + "-check"},
        module_versions={"a": 1, "b": 1, "c": 1} if identifier == "overall" else {identifier: 1},
        status="failed" if failed else "passed",
        run_id="verification-run",
        report=VerificationReport(
            status="failed" if failed else "passed",
            summary="A reproducible defect." if failed else "Verified behavior.",
            findings=["Correct the initial state."] if failed else [],
            affected_paths=[identifier + ".txt"] if failed else [],
            dependency_paths=[],
            process_ids=[],
        ),
    )


@pytest.fixture
async def environment(assigned, tmp_path):
    repository, parent = assigned
    root = tmp_path / "module-workspace"
    root.mkdir()
    for identifier in ("a", "b", "c"):
        (root / (identifier + ".txt")).write_text("original", encoding="utf-8")
    state = ModulePipelineState(plan=plan(), baseline_snapshot={"snapshot_id": "baseline"})
    async with repository.database.transaction() as transaction:
        await save_pipeline(transaction.connection, parent.development_id, state, None)
    tasks = {}
    for owner, paths in [("first", ["a.txt", "c.txt"]), ("second", ["b.txt"])]:
        task = await repository.create(
            owner,
            AgentTaskContract(
                task="Implement assigned modules.",
                owner_key=owner,
                writable_paths=paths,
                acceptance_criteria=["Assigned behavior works."],
                title="Focused task",
                purpose="implementation",
            ),
            parent.run_id,
            parent.generation,
            admit=admit_module_owner,
        )
        async with repository.database.transaction() as transaction:
            await claim_files(transaction.connection, parent.development_id, task.id, root, paths)
        tasks[owner] = task
    return repository, parent, root, tasks


def tools(environment, owner):
    repository, parent, root, tasks = environment
    return SimpleNamespace(
        configuration=SimpleNamespace(
            development_id=parent.development_id,
            delegation_task_id=tasks[owner].id if owner is not None else None,
        ),
        journal=SimpleNamespace(database=repository.database),
        files=ReadOnlyFiles(root),
    )


async def update_state(environment, mutate):
    repository, parent, _, _ = environment
    async with repository.database.transaction() as transaction:
        state = await load_pipeline(transaction.connection, parent.development_id)
        mutate(state)
        return await save_pipeline(
            transaction.connection, parent.development_id, state, state.revision
        )


async def load_state(environment):
    repository, parent, _, _ = environment
    async with repository.database.engine.connect() as connection:
        return await load_pipeline(connection, parent.development_id)


async def test_admission_binds_each_owner_once_and_rejects_replacement(environment):
    repository, parent, _, tasks = environment
    current = await load_state(environment)
    assert current.owners == {key: task.id for key, task in tasks.items()}
    async with repository.database.transaction() as transaction:
        await admit_module_owner(transaction.connection, tasks["first"])
    assert (await load_state(environment)).revision == current.revision
    with pytest.raises(ServiceError, match="replaced"):
        await repository.create(
            "replacement",
            tasks["first"].contract,
            parent.run_id,
            parent.generation,
            admit=admit_module_owner,
        )
    assert (await load_state(environment)).owners == current.owners


@pytest.mark.parametrize(
    "changes",
    [
        {"owner_key": None},
        {"owner_key": "main"},
        {"owner_key": "unknown"},
        {"writable_paths": ["a.txt"]},
        {"writable_paths": ["a.txt", "b.txt", "c.txt"]},
        {"agent": "tester"},
    ],
)
async def test_admission_rejects_unapproved_write_assignments(environment, changes):
    repository, parent, _, tasks = environment
    before = await load_state(environment)
    contract = tasks["first"].contract.model_copy(update=changes)
    with pytest.raises(ServiceError):
        await repository.create(
            "invalid", contract, parent.run_id, parent.generation, admit=admit_module_owner
        )
    assert await load_state(environment) == before


async def test_unplanned_tasks_keep_existing_behavior(assigned, tmp_path):
    repository, task = assigned
    async with repository.database.transaction() as transaction:
        await admit_module_owner(transaction.connection, task)
        assert await module_task_ready(transaction.connection, task)
        await require_owner_deliveries(transaction.connection, task)
    await authorize_module_write(
        SimpleNamespace(
            configuration=SimpleNamespace(development_id=task.development_id),
            journal=SimpleNamespace(database=repository.database),
            files=ReadOnlyFiles(tmp_path),
        ),
        ["unplanned.txt"],
    )


async def test_readiness_waits_for_external_delivery_acceptance(environment):
    repository, _, _, tasks = environment
    async with repository.database.engine.connect() as connection:
        assert await module_task_ready(connection, tasks["first"])
        assert not await module_task_ready(connection, tasks["second"])
    await update_state(environment, lambda state: state.deliveries.update(a=delivery("a")))
    async with repository.database.engine.connect() as connection:
        assert await module_task_ready(connection, tasks["second"])


async def test_readiness_waits_for_implicit_local_input_owner(environment):
    repository, _, _, tasks = environment

    def local_input(state):
        next(scope for scope in state.plan.scopes if scope.id == "b").input_paths = ["c.txt"]
        state.deliveries["a"] = delivery("a")

    await update_state(environment, local_input)
    async with repository.database.engine.connect() as connection:
        assert not await module_task_ready(connection, tasks["second"])
    with pytest.raises(ServiceError, match="dependencies"):
        await authorize_module_write(tools(environment, "second"), ["b.txt"])
    await update_state(environment, lambda state: state.deliveries.update(c=delivery("c")))
    async with repository.database.engine.connect() as connection:
        assert await module_task_ready(connection, tasks["second"])


@pytest.mark.parametrize("dependency_kind", ["local_input", "transitive"])
async def test_write_requires_bound_version_for_every_real_prerequisite(
    environment, dependency_kind
):
    repository, _, _, tasks = environment

    def prerequisites(state):
        if dependency_kind == "local_input":
            next(scope for scope in state.plan.scopes if scope.id == "b").input_paths = ["c.txt"]
        else:
            state.plan.modules[0].depends_on = ["c"]
        state.deliveries.update(a=delivery("a"), c=delivery("c", version=2))
        if dependency_kind == "transitive":
            state.deliveries["a"].dependency_versions = {"c": 2}

    await update_state(environment, prerequisites)
    task = await repository.change(
        tasks["second"].id, tasks["second"].revision, module_inputs={"a": 1, "c": 1}
    )
    with pytest.raises(ServiceError, match="input versions"):
        await authorize_module_write(tools(environment, "second"), ["b.txt"])
    await repository.change(task.id, task.revision, module_inputs={"a": 1, "c": 2})
    await authorize_module_write(tools(environment, "second"), ["b.txt"])


async def test_implicit_local_dependency_change_invalidates_its_dependent(environment):
    def publish(state):
        next(scope for scope in state.plan.scopes if scope.id == "b").input_paths = ["c.txt"]
        state.deliveries.update({key: delivery(key) for key in ("a", "b", "c")})
        state.checks.update({key: check(key) for key in ("a", "b", "c", "overall")})

    await update_state(environment, publish)
    await authorize_module_write(tools(environment, "first"), ["c.txt"])
    state = await load_state(environment)
    assert state.deliveries["b"].status == "stale"
    assert state.checks["b"].status == "stale"
    assert state.deliveries["a"].status == "accepted"
    assert state.checks["a"].status == "passed"


async def test_group_external_version_change_stales_check_without_staling_independent_members(
    environment,
):
    def publish(state):
        state.plan.scopes.append(
            ModuleVerificationScope(
                id="group",
                level="group",
                module_ids=["a", "b"],
                check={
                    "name": "group",
                    "stage": "test",
                    "instructions": "Check the combined behavior against accepted input C.",
                },
            )
        )
        state.deliveries.update({key: delivery(key) for key in ("a", "b", "c")})
        state.checks.update({key: check(key) for key in ("a", "b", "c", "overall")})
        state.checks["group"] = check("group").model_copy(
            update={"module_versions": {"a": 1, "b": 1, "c": 1}}
        )

    await update_state(environment, publish)
    await authorize_module_write(tools(environment, "first"), ["c.txt"])
    state = await load_state(environment)
    assert state.checks["group"].status == "stale"
    assert state.deliveries["a"].status == state.deliveries["b"].status == "accepted"
    assert state.checks["a"].status == state.checks["b"].status == "passed"


@pytest.mark.parametrize("admitted", [False, True])
async def test_failed_group_external_dependency_repair_requires_its_original_owner_batch(
    environment, admitted
):
    _, _, _, tasks = environment

    def publish(state):
        state.plan.scopes.append(
            ModuleVerificationScope(
                id="group",
                level="group",
                module_ids=["a", "b"],
                input_paths=["c.txt"],
                check={
                    "name": "group",
                    "stage": "test",
                    "instructions": "Check member behavior with accepted external C.",
                },
            )
        )
        state.deliveries["c"] = delivery("c")
        state.checks["group"] = check("group", failed=True).model_copy(
            update={"module_versions": {"a": 1, "b": 1, "c": 1}}
        )
        if admitted:
            state.repair_batches.append(
                ModuleRepairBatch(
                    id="repair-c",
                    module_ids=["c"],
                    scope_ids=["group"],
                    feedback="Repair the external C behavior.",
                    fingerprint="failure-c",
                    check_fingerprints={"group": "group-inputs-1"},
                    dispatched=[tasks["first"].id],
                )
            )

    before = await update_state(environment, publish)
    if admitted:
        await authorize_module_write(tools(environment, "first"), ["c.txt"])
        state = await load_state(environment)
        assert state.checks["group"].status == "stale"
        assert len(state.repair_batches) == 1
    else:
        with pytest.raises(ServiceError, match="repair dispatch"):
            await authorize_module_write(tools(environment, "first"), ["c.txt"])
        assert await load_state(environment) == before


async def test_accepted_upstream_with_stale_transitive_version_does_not_release_writes(environment):
    repository, _, _, tasks = environment

    def publish(state):
        state.plan.modules[0].depends_on = ["c"]
        state.deliveries.update(a=delivery("a"), c=delivery("c", version=2))
        state.deliveries["a"].dependency_versions = {"c": 1}

    await update_state(environment, publish)
    await repository.change(
        tasks["second"].id, tasks["second"].revision, module_inputs={"a": 1, "c": 2}
    )
    async with repository.database.engine.connect() as connection:
        assert not await module_task_ready(connection, tasks["second"])
    with pytest.raises(ServiceError, match="dependencies"):
        await authorize_module_write(tools(environment, "second"), ["b.txt"])


async def test_same_owner_waits_for_internal_unit_acceptance_without_a_new_task(environment):
    def declare_order(state):
        state.plan.modules[2].depends_on = ["a"]

    await update_state(environment, declare_order)
    with pytest.raises(ServiceError, match="dependencies"):
        await authorize_module_write(tools(environment, "first"), ["c.txt"])
    await authorize_module_write(tools(environment, "first"), ["a.txt"])
    await update_state(environment, lambda state: state.deliveries.update(a=delivery("a")))
    await authorize_module_write(tools(environment, "first"), ["c.txt"])
    assert (await load_state(environment)).deliveries["a"].status == "accepted"


async def test_owner_acceptance_waits_for_every_delivery(environment):
    repository, _, _, tasks = environment
    await update_state(environment, lambda state: state.deliveries.update(a=delivery("a")))
    async with repository.database.engine.connect() as connection:
        with pytest.raises(ServiceError, match="all"):
            await require_owner_deliveries(connection, tasks["first"])
    await update_state(environment, lambda state: state.deliveries.update(c=delivery("c")))
    async with repository.database.engine.connect() as connection:
        await require_owner_deliveries(connection, tasks["first"])
        assert not await module_task_ready(connection, tasks["first"])


async def test_write_rejects_foreign_or_unplanned_paths_without_invalidating_progress(environment):
    await update_state(environment, lambda state: state.deliveries.update(a=delivery("a")))
    before = await load_state(environment)
    for paths in (["a.txt", "b.txt"], ["new.txt"]):
        with pytest.raises(ServiceError):
            await authorize_module_write(tools(environment, "first"), paths)
    assert await load_state(environment) == before


async def test_write_requires_the_dependency_version_bound_to_its_execution(environment):
    repository, _, _, tasks = environment
    await update_state(
        environment, lambda state: state.deliveries.update(a=delivery("a", version=2))
    )
    before = await load_state(environment)
    with pytest.raises(ServiceError, match="input versions"):
        await authorize_module_write(tools(environment, "second"), ["b.txt"])
    assert await load_state(environment) == before
    await repository.change(tasks["second"].id, tasks["second"].revision, module_inputs={"a": 2})
    await authorize_module_write(tools(environment, "second"), ["b.txt"])


async def test_write_invalidates_dependents_but_preserves_unrelated_evidence(environment):
    def publish(state):
        state.deliveries.update(
            {identifier: delivery(identifier) for identifier in ("a", "b", "c")}
        )
        state.checks.update(
            {identifier: check(identifier) for identifier in ("a", "b", "c", "overall")}
        )

    before = await update_state(environment, publish)
    await authorize_module_write(tools(environment, "first"), ["a.txt"])
    after = await load_state(environment)
    assert after.deliveries["a"].status == "stale"
    assert after.deliveries["b"].status == "stale"
    assert after.deliveries["c"] == before.deliveries["c"]
    assert after.checks["a"].status == after.checks["b"].status == "stale"
    assert after.checks["overall"].status == "stale"
    assert after.checks["a"].report == before.checks["a"].report
    assert after.checks["c"] == before.checks["c"]
    assert after.owners == before.owners


@pytest.mark.parametrize("admission", ["missing", "old_inputs", "undispatched", "valid"])
async def test_failed_required_check_needs_matching_dispatched_repair_batch(environment, admission):
    _, _, _, tasks = environment

    def publish(state):
        state.deliveries["a"] = delivery("a")
        state.checks["a"] = check("a", failed=True)
        if admission != "missing":
            state.repair_batches.append(
                ModuleRepairBatch(
                    id="batch-1",
                    module_ids=["a"],
                    scope_ids=["a"],
                    feedback="Fix initial state.",
                    fingerprint="failure-1",
                    check_fingerprints={"a": "old" if admission == "old_inputs" else "a-inputs-1"},
                    dispatched=[] if admission == "undispatched" else [tasks["first"].id],
                )
            )

    before = await update_state(environment, publish)
    if admission == "valid":
        await authorize_module_write(tools(environment, "first"), ["a.txt"])
        current = await load_state(environment)
        assert current.deliveries["a"].status == "stale"
        assert len(current.repair_batches) == 1
    else:
        with pytest.raises(ServiceError, match="repair dispatch"):
            await authorize_module_write(tools(environment, "first"), ["a.txt"])
        assert await load_state(environment) == before


@pytest.mark.parametrize("temporary", [False, True])
async def test_main_requires_explicit_takeover_of_original_owner_files(environment, temporary):
    repository, parent, root, tasks = environment
    with pytest.raises(ServiceError, match="original file owner"):
        await authorize_module_write(tools(environment, None), ["a.txt"])
    async with repository.database.transaction() as transaction:
        if temporary:
            await temporary_main_execution(
                transaction.connection,
                parent.development_id,
                tasks["first"].id,
                root,
                enabled=True,
            )
        else:
            await settle_files(
                transaction.connection,
                parent.development_id,
                tasks["first"].id,
                root,
                0,
                takeover=True,
            )
    await authorize_module_write(tools(environment, None), ["a.txt"])
    assert (await load_state(environment)).owners["first"] == tasks["first"].id


async def test_shared_file_cannot_bypass_another_units_failed_check(environment):
    def publish(state):
        state.plan.modules[2].files.append("a.txt")
        state.deliveries["c"] = delivery("c")
        state.checks["c"] = check("c", failed=True)

    before = await update_state(environment, publish)
    with pytest.raises(ServiceError, match="repair"):
        await authorize_module_write(tools(environment, "first"), ["a.txt"])
    assert await load_state(environment) == before
