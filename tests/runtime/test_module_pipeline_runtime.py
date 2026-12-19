"""Exercise durable module progression through public pipeline and persistence services."""

import asyncio
import json
import tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_pipeline import ModulePipeline
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_pipeline_guard import (
    admit_module_owner,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_bindings import prepare_binding
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_workspace import TaskWorkspace
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.event_projection import (
    GraphEventProjection,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.filesystem.internal.persistence.workspace_git import CaptureControl
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.file_ownership import (
    activate_files,
    claim_files,
    records,
    settle_files,
)
from zeekagent.adapters.storage.internal.persistence.task_constraints import (
    apply_proposal,
    read_scope,
    scope_id,
)
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.module_pipeline import ModulePipelinePlan
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.task_constraints import TaskConstraintProposal
from zeekagent.domain.verification import VerificationReport


def architecture(*, same_owner=False, dependent=False):
    modules = [
        {
            "id": name,
            "owner_key": "shared" if same_owner else name,
            "objective": "Implement module " + name,
            "files": [name + ".py"],
            "acceptance_criteria": ["The module returns its declared value."],
            "parallel_notes": "Independent implementation against the accepted interface.",
            **(
                {"depends_on": ["a"], "dependency_notes": "Requires the accepted value from A."}
                if dependent and name == "b"
                else {}
            ),
        }
        for name in ("a", "b")
    ]
    scopes = [
        {
            "id": name,
            "level": level,
            "module_ids": members,
            "requirement_ids": ["behavior"],
            "relationship_ids": ["a-to-b"] if level in {"group", "overall"} else [],
            "check": {
                "name": name,
                "stage": "review",
                "instructions": "Inspect the actual source and its declared behavior.",
            },
        }
        for name, level, members in (
            ("a-local", "module", ["a"]),
            ("b-local", "module", ["b"]),
            ("ab-group", "group", ["a", "b"]),
            ("overall", "overall", ["a", "b"]),
        )
    ]
    return ModulePipelinePlan.model_validate(
        {
            "design_summary": "Two small modules with one shared interface; no extra framework.",
            "requirements": {"behavior": "Return and combine the module values."},
            "modules": modules,
            "relationships": [
                {
                    "id": "a-to-b",
                    "source": "a",
                    "target": "b",
                    "kind": "call",
                    "contract": "A passes its declared value to B.",
                }
            ],
            "scopes": scopes,
        }
    )


class PipelineHarness:
    """Replace model workers while retaining real persistence, snapshots and evidence checks."""

    def __init__(self, parent, driver):
        self.parent, self.driver = parent, driver
        self.repository = AgentTaskRepository(parent.journal.database, parent.run.development_id)
        self.coordinator = SimpleNamespace(closed=False, reply=self.resume_owner)
        self.delegation = SimpleNamespace(
            driver=SimpleNamespace(task_scheduler=SimpleNamespace(notify=AsyncMock()))
        )
        self.pipeline = ModulePipeline(self)
        self.views = []
        self.fail_start_once = False
        self.fail_resume_once = False
        self.writes = 0

    async def start(self, call, arguments, *, baseline_snapshot_id, managed_by, command_check=None):
        if self.fail_start_once:
            self.fail_start_once = False
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "Injected enqueue interruption.", 409
            )
        contract = AgentTaskContract.model_validate(arguments)
        binding = await prepare_binding(self.parent, contract)
        task = await self.repository.create(
            call.logical_key,
            contract,
            self.parent.run.id,
            self.parent.run.generation,
            baseline_snapshot_id=baseline_snapshot_id,
            managed_by=managed_by,
            execution_binding=binding.model_dump(mode="json"),
            command_check=command_check,
        )
        return {"task_id": task.id}

    async def owner(self, key):
        state = await self.pipeline.load()
        paths = sorted(
            {
                path
                for module in state.plan.modules
                if module.owner_key == key
                for path in module.files
            }
        )
        contract = AgentTaskContract(
            task="Implement assigned modules.",
            owner_key=key,
            writable_paths=paths,
            acceptance_criteria=["Deliver all modules."],
            title="Implement modules",
            purpose="implementation",
        )
        binding = await prepare_binding(self.parent, contract)
        task = await self.repository.create(
            "owner:" + key,
            contract,
            self.parent.run.id,
            self.parent.run.generation,
            baseline_snapshot_id=state.baseline_snapshot["snapshot_id"],
            admit=admit_module_owner,
            execution_binding=binding.model_dump(mode="json"),
        )
        invocation = await self.parent.journal.begin_invocation(
            self.parent.run.id,
            self.parent.run.generation,
            "owner:" + key,
            kind="subagent",
            parent_id=self.parent.observer.invocation_id,
        )
        task = await self.repository.change(
            task.id,
            task.revision,
            status="running",
            execution_epoch=1,
            invocation_id=invocation.id,
        )
        async with self.repository.database.transaction() as transaction:
            await claim_files(
                transaction.connection, task.development_id, task.id, self.parent.files.root, paths
            )
            await activate_files(
                transaction.connection,
                task.development_id,
                task.id,
                self.parent.files.root,
                invocation.id,
                1,
            )
        manifest = await PipelineSnapshots(self.parent).manifest(state.baseline_snapshot)
        view = TaskWorkspace(
            self.parent.files,
            self.parent.mutations.writes.store,
            manifest,
            paths,
            CaptureControl(30),
        )
        self.views.append(view)
        tools = SimpleNamespace(**vars(self.parent))
        tools.configuration = self.parent.configuration.model_copy(
            update={
                "parent_agent_binding": self.parent.configuration.agent_binding,
                "delegation_task_id": task.id,
                "delegation_epoch": 1,
                "baseline_snapshot_id": state.baseline_snapshot["snapshot_id"],
            }
        )
        tools.copy = self.parent.copy
        tools.read_view = view
        tools.read_view_lock = asyncio.Lock()
        tools.observer = SimpleNamespace(invocation_id=invocation.id)
        return tools, task.id

    async def write(self, tools, path, data):
        from zeekagent.adapters.engines.langgraph.execution.internal.application import (
            file_mutations,
        )
        from zeekagent.adapters.filesystem.internal.integrations.file_writes import (
            FileWrites,
        )
        from zeekagent.adapters.storage.internal.persistence.file_ownership import require_write

        task = await self.repository.get(tools.configuration.delegation_task_id)
        async with self.repository.database.engine.connect() as connection:
            owned = [
                row
                for row in await records(connection, task.development_id, self.parent.files.root)
                if row["task_id"] == task.id
            ]
        if owned and not any(row["active"] for row in owned):
            task = await self.repository.change(
                task.id, task.revision, execution_epoch=task.execution_epoch + 1
            )
            async with self.repository.database.transaction() as transaction:
                await activate_files(
                    transaction.connection,
                    task.development_id,
                    task.id,
                    self.parent.files.root,
                    task.invocation_id,
                    task.execution_epoch,
                )
            tools.configuration.delegation_epoch = task.execution_epoch
        copy = (await self.parent.copy()).model_copy(
            update={"root_path": str(tools.read_view.files.root), "kind": "snapshot"}
        )
        service = file_mutations.FileMutationService(
            self.parent.processes.operations,
            self.parent.settings,
            FileWrites(tools.read_view.files, self.parent.mutations.writes.store),
            self.parent.run,
            task.invocation_id,
            task_context={
                "task_candidate": True,
                "delegation_task_id": task.id,
                "delegation_epoch": task.execution_epoch,
                "task_baseline_snapshot_id": tools.configuration.baseline_snapshot_id,
            },
        )

        async def authorize():
            async with self.repository.database.engine.connect() as connection:
                await require_write(
                    connection,
                    task.development_id,
                    self.parent.files.root,
                    path,
                    task_id=task.id,
                    invocation_id=task.invocation_id,
                    epoch=task.execution_epoch,
                )

        self.writes += 1
        from zeekagent.adapters.storage.internal.persistence.blobs import content_digest

        arguments = {"path": path, "content": data.decode()}
        if tools.read_view.files.target(path).exists():
            arguments["expected_digest"] = content_digest(
                tools.read_view.files.bytes(path, CaptureControl(30))
            )
        return await service.execute(
            "write_file",
            arguments,
            copy,
            FileMutationCall("candidate-write:" + str(self.writes)),
            CaptureControl(30),
            authorize,
            AsyncMock(),
        )

    async def publish(self, tools, module_id, key=None):
        return await self.pipeline.publish(
            tools,
            FileMutationCall(key or "publish:" + module_id),
            module_id,
            "Module delivered.",
        )

    async def finish_check(self, scope_id, status="passed", *, record=None, acceptance_items=None):
        state = await self.pipeline.load()
        check = record or state.checks[scope_id]
        task = await self.repository.get(check.task_id)
        invocation = await self.parent.journal.begin_invocation(
            task.run_id,
            task.generation,
            "check:" + task.id,
            kind="subagent",
            parent_id=self.parent.observer.invocation_id,
        )
        manifest = await PipelineSnapshots(self.parent).manifest(check.snapshot)
        path = manifest.files[0].path
        async with self.repository.database.transaction() as transaction:
            await HistoryService(self.repository.database).record_message(
                transaction,
                self.parent.run.session_id,
                "tool",
                [
                    ContentBlock(
                        type="tool_result",
                        tool_name="read_file",
                        text=json.dumps({"path": path, "content": "Observed source."}),
                        data={"status": "success"},
                    )
                ],
                turn_id=self.parent.run.turn_id,
                invocation_id=invocation.id,
            )
        report = VerificationReport(
            status=status,
            summary="Observed source result.",
            findings=["The combined behavior is incorrect."] if status == "failed" else [],
            affected_paths=[path] if status == "failed" else [],
            dependency_paths=[path],
            process_ids=[],
            acceptance_items=acceptance_items or [],
        )
        await self.repository.change(
            task.id,
            task.revision,
            status="succeeded",
            invocation_id=invocation.id,
            result={"structured_result": report.model_dump(mode="json")},
        )
        await self.pipeline.reconcile()

    async def settle_owner(self, task_id):
        task = await self.repository.get(task_id)
        async with self.repository.database.transaction() as transaction:
            await settle_files(
                transaction.connection,
                task.development_id,
                task.id,
                self.parent.files.root,
                task.execution_epoch,
            )
        return await self.repository.change(task.id, task.revision, status="succeeded")

    async def resume_owner(self, task_id, revision, action, message, *, mutation=None):
        assert action == "resume"
        if self.fail_resume_once:
            self.fail_resume_once = False
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "Injected repair interruption.", 409
            )
        return await self.repository.change(
            task_id, revision, status="queued", message=message, mutation=mutation
        )


@pytest.fixture
async def pipeline(execution, tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    runs, driver, *_ = execution
    session = await workspace_session(
        execution,
        tmp_path / "project",
    )
    await accept(
        runs,
        session,
    )
    run = await runs.claim("module-pipeline")
    invocation = await driver.journal.begin_invocation(run.id, run.generation, "main")
    observer = ModelObserver(driver.journal, invocation.id)
    parent = FileToolMiddleware(
        run,
        await runs.configuration(run.id),
        driver.settings,
        observer,
        GraphEventProjection(observer),
        driver.processes,
        driver.credentials,
    )
    parent.configuration = parent.configuration.model_copy(
        update={"pipeline": {"verification": {"automatic": False}}}
    )
    await parent.prepare()
    async with parent.journal.database.transaction() as transaction:
        scope = await read_scope(transaction.connection, scope_id(run))
        if scope is not None and scope.pending:
            await apply_proposal(
                transaction.connection,
                scope,
                TaskConstraintProposal(
                    action="keep", evidence="", write_scope=None, release_ids=[], question=""
                ),
            )
    (parent.files.root / "a.py").write_bytes(b"a = 0\n")
    (parent.files.root / "b.py").write_bytes(b"b = 0\n")
    harness = PipelineHarness(parent, driver)
    # These recovery fixtures preserve pre-policy contracts with more than two
    # independent scopes. New-policy behavior has its own explicit coverage.
    from zeekagent.adapters.storage.internal.persistence.development_repository import (
        get_development,
        save,
    )

    async with parent.journal.database.transaction() as transaction:
        development = await get_development(transaction.connection, run.development_id)
        await save(transaction.connection, development, verification_policy=None)
    try:
        yield harness
    finally:
        for view in harness.views:
            view.close()


async def test_partial_delivery_verifies_without_accepting_its_active_owner(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, owner_id = await pipeline.owner("shared")
    await pipeline.write(tools, "a.py", b"a = 1\n")
    delivery = await pipeline.publish(tools, "a")
    await pipeline.pipeline.reconcile()
    await pipeline.write(tools, "b.py", b"b = 2\n")
    await pipeline.finish_check("a-local")
    await pipeline.pipeline.accept("a", delivery["version"])
    assert (await pipeline.repository.get(owner_id)).status == "running"
    state = await pipeline.pipeline.load()
    assert state.deliveries["a"].status == "accepted"
    assert "ab-group" not in state.checks
    manifest = await PipelineSnapshots(tools).manifest(state.checks["a-local"].snapshot)
    assert [entry.path for entry in manifest.files] == ["a.py"]
    async with pipeline.repository.database.engine.connect() as connection:
        ownership = await records(connection, tools.run.development_id, tools.files.root)
    assert all(row["active"] and row["task_id"] == owner_id for row in ownership)


async def test_group_starts_after_local_acceptance_and_failure_blocks_overall(pipeline):
    await pipeline.pipeline.configure(architecture(), None)
    owners = [await pipeline.owner(name) for name in ("a", "b")]
    for name, (tools, _) in zip(("a", "b"), owners, strict=True):
        await pipeline.publish(tools, name)
    await pipeline.pipeline.reconcile()
    for name in ("a", "b"):
        await pipeline.finish_check(name + "-local")
        await pipeline.pipeline.accept(name, 1)
    await pipeline.pipeline.reconcile()
    state = await pipeline.pipeline.load()
    assert state.checks["ab-group"].module_versions == {"a": 1, "b": 1}
    statuses = [(await pipeline.repository.get(owner)).status for _, owner in owners]
    assert statuses == ["running", "running"]
    await pipeline.finish_check("ab-group", "failed")
    for _, owner in owners:
        await pipeline.settle_owner(owner)
    await pipeline.pipeline.reconcile()
    state = await pipeline.pipeline.load()
    assert state.checks["ab-group"].status == "failed"
    assert "overall" not in state.checks


async def test_same_publication_replay_preserves_version_and_queues_one_check(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, _ = await pipeline.owner("shared")
    first = await pipeline.publish(tools, "a")
    assert await pipeline.publish(tools, "a") == first
    await pipeline.pipeline.reconcile()
    await pipeline.pipeline.reconcile()
    checks = [
        task for task in await pipeline.repository.list() if task.managed_by == "verification"
    ]
    assert len(checks) == 1
    assert (await pipeline.pipeline.load()).deliveries["a"].version == 1


async def test_restart_reenqueues_check_saved_before_admission(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, _ = await pipeline.owner("shared")
    await pipeline.publish(tools, "a")
    pipeline.fail_start_once = True
    with pytest.raises(ServiceError, match="enqueue interruption"):
        await pipeline.pipeline.reconcile()
    pipeline.pipeline = ModulePipeline(pipeline)
    await pipeline.pipeline.reconcile()
    state = await pipeline.pipeline.load()
    assert state.checks["a-local"].task_id is not None
    checks = [
        task for task in await pipeline.repository.list() if task.managed_by == "verification"
    ]
    assert len(checks) == 1


async def test_late_old_check_cannot_accept_or_replace_the_new_delivery_version(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, _ = await pipeline.owner("shared")
    await pipeline.publish(tools, "a", "first")
    await pipeline.pipeline.reconcile()
    previous = (await pipeline.pipeline.load()).checks["a-local"]
    await pipeline.write(tools, "a.py", b"a = 2\n")
    await pipeline.publish(tools, "a", "second")
    await pipeline.pipeline.reconcile()
    current = (await pipeline.pipeline.load()).checks["a-local"]
    assert current.task_id != previous.task_id
    await pipeline.finish_check("a-local", record=previous)
    state = await pipeline.pipeline.load()
    assert state.checks["a-local"].task_id == current.task_id
    assert state.checks["a-local"].status == "queued"
    assert state.checks["a-local"].module_versions == {"a": 2}
    with pytest.raises(ServiceError, match="evidence"):
        await pipeline.pipeline.accept("a", 2)
    await pipeline.finish_check("a-local")
    assert (await pipeline.pipeline.accept("a", 2))["status"] == "accepted"


async def test_older_publication_replay_does_not_publish_newer_live_contents(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, _ = await pipeline.owner("shared")
    first = await pipeline.publish(tools, "a", "first")
    await pipeline.write(tools, "a.py", b"a = 2\n")
    second = await pipeline.publish(tools, "a", "second")
    assert second["version"] == 2
    assert await pipeline.publish(tools, "a", "first") == first
    assert (await pipeline.pipeline.load()).deliveries["a"].version == 2


async def test_acceptance_rejects_owner_changes_after_checked_delivery(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, _ = await pipeline.owner("shared")
    await pipeline.publish(tools, "a")
    await pipeline.pipeline.reconcile()
    await pipeline.finish_check("a-local")
    await pipeline.write(tools, "a.py", b"unverified change\n")
    with pytest.raises(ServiceError, match="changed|current|stale"):
        await pipeline.pipeline.accept("a", 1)


async def test_upstream_republication_invalidates_accepted_dependent_delivery(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True, dependent=True), None)
    tools, _ = await pipeline.owner("shared")
    for name in ("a", "b"):
        await pipeline.publish(tools, name)
        await pipeline.pipeline.reconcile()
        await pipeline.finish_check(name + "-local")
        await pipeline.pipeline.accept(name, 1)
    await pipeline.write(tools, "a.py", b"a = 2\n")
    await pipeline.publish(tools, "a", "revised-a")
    state = await pipeline.pipeline.load()
    assert state.deliveries["b"].status == "stale"
    assert state.checks["b-local"].status == "stale"


async def test_local_check_uses_delivered_dependency_input_instead_of_initial_baseline(pipeline):
    plan = architecture(same_owner=True, dependent=True)
    next(scope for scope in plan.scopes if scope.id == "b-local").input_paths = ["a.py"]
    await pipeline.pipeline.configure(plan, None)
    tools, _ = await pipeline.owner("shared")
    await pipeline.write(tools, "a.py", b"a = 42\n")
    await pipeline.publish(tools, "a")
    await pipeline.pipeline.reconcile()
    await pipeline.finish_check("a-local")
    await pipeline.pipeline.accept("a", 1)
    await pipeline.publish(tools, "b")
    await pipeline.pipeline.reconcile()
    state = await pipeline.pipeline.load()
    manifest = await PipelineSnapshots(tools).manifest(state.checks["b-local"].snapshot)
    dependency = next(entry for entry in manifest.files if entry.path == "a.py")
    store = tools.mutations.writes.store
    assert store.blobs.read(dependency.digest, dependency.byte_length) == b"a = 42\n"


async def test_repair_dispatch_interruption_reuses_batch_and_delivers_resume(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, owner = await pipeline.owner("shared")
    await pipeline.publish(tools, "a")
    await pipeline.pipeline.reconcile()
    await pipeline.finish_check("a-local", "failed")
    await pipeline.settle_owner(owner)
    pipeline.fail_resume_once = True
    with pytest.raises(ServiceError, match="repair interruption"):
        await pipeline.pipeline.repair(["a"], "Correct the observed defect.")
    await pipeline.pipeline.repair(["a"], "Correct the observed defect.")
    state = await pipeline.pipeline.load()
    assert len(state.repair_batches) == 1
    assert (await pipeline.repository.get(owner)).status == "queued"
