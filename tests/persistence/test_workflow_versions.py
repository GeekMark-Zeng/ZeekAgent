"""Immutable workflow snapshots remain readable independently of mutable source files."""

from copy import deepcopy

import pytest
from sqlalchemy import update

from tests.api.test_events import app as app
from tests.api.test_workflow_conversion import document as document
from zeekagent.adapters.engines.langgraph.workflows.workflow_kernel import (
    COMPILER_VERSION,
    compile_workflow,
)
from zeekagent.adapters.storage.internal.persistence.workflow_tables import workflow_versions
from zeekagent.adapters.storage.internal.persistence.workflow_versions import (
    WorkflowVersionRepository,
    publish_version,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.domain.workflow_resources import (
    WorkflowCreate,
    WorkflowDependencies,
    WorkflowVersion,
)
from zeekagent.domain.workflows import WorkflowDocument


@pytest.fixture
def approval_document(document):
    document.update(
        id="approval",
        entry="approve",
        loops=[],
        reducers={},
        nodes={
            "approve": {
                "type": "approval",
                "prompt": "Approve the result",
                "decision_field": "approved",
                "input_schema": {"$ref": "#/$defs/Topic"},
                "output_schema": {
                    "type": "object",
                    "properties": {"approved": {"type": "boolean"}, "text": {"type": "string"}},
                    "required": ["approved", "text"],
                },
                "bindings": {"topic": {"from": "/input/topic"}},
            }
        },
        edges=[{"from": "approve", "to": "END"}],
        output_bindings={"text": {"from": "/nodes/approve/output/text"}},
    )
    return document


async def save(app, document, dependencies=None, runnables=None):
    dependencies = dependencies or WorkflowDependencies()
    parsed = WorkflowDocument.model_validate(document)
    resource = await app.state.workflows.create(
        WorkflowCreate.model_validate(
            {"name": document["id"], "write_scope": {"scope": "user"}, "document": document}
        ),
        document["id"],
    )
    kernel = compile_workflow(parsed, runnables or {}, dependencies.digests)
    now = utc_now()
    version = WorkflowVersion(
        id=new_id("workflow_version"),
        workflow_id=resource.body["id"],
        created_at=now,
        updated_at=now,
        document=parsed,
        document_digest=kernel.document_digest,
        compiled_graph_digest=kernel.compiled_graph_digest,
        resource_digests=dependencies.digests,
        compiler_version=COMPILER_VERSION,
    )
    async with app.state.connections.business.transaction() as transaction:
        await publish_version(transaction, version, dependencies)
    return version, kernel


async def test_native_compilation_snapshot_roundtrips_from_sqlite(app, approval_document):
    version, _ = await save(app, approval_document)
    repository = WorkflowVersionRepository(app.state.connections.business)
    restored, dependencies = await repository.get(version.workflow_id, version.id)
    assert restored == version
    assert dependencies == WorkflowDependencies()
    assert set(await repository.closure(version, 8, 20)) == {version.id}


async def test_version_lookup_cannot_cross_workflow_identity(app, approval_document):
    version, _ = await save(app, approval_document)
    with pytest.raises(ServiceError) as error:
        await WorkflowVersionRepository(app.state.connections.business).get(
            "other-workflow", version.id
        )
    assert error.value.code == ErrorCode.RESOURCE_NOT_FOUND


async def test_document_corruption_does_not_fall_back_to_current_source(app, approval_document):
    version, _ = await save(app, approval_document)
    payload = version.model_dump(mode="json", by_alias=True)
    payload["document"]["nodes"]["approve"]["prompt"] = "Corrupted stored instructions"
    async with app.state.connections.business.transaction() as transaction:
        await transaction.connection.execute(
            update(workflow_versions)
            .where(workflow_versions.c.id == version.id)
            .values(snapshot_json=payload)
        )
    with pytest.raises(ServiceError) as error:
        await WorkflowVersionRepository(app.state.connections.business).get(
            version.workflow_id, version.id
        )
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT


async def test_subgraph_closure_keeps_exact_versions_and_enforces_depth_limit(
    app, approval_document
):
    from langchain_core.runnables import RunnableLambda

    child, child_kernel = await save(app, approval_document)
    parent = deepcopy(approval_document)
    parent["id"] = "parent"
    parent["nodes"]["approve"] = {
        "type": "subgraph",
        "workflow_ref": child.workflow_id,
        "workflow_digest": child.compiled_graph_digest,
        "input_schema": {"$ref": "#/$defs/Topic"},
        "output_schema": {"$ref": "#/$defs/Draft"},
        "bindings": {"topic": {"from": "/input/topic"}},
    }
    runnable = (
        RunnableLambda(lambda value: child_kernel.initial(value["input"]))
        | child_kernel.graph
        | RunnableLambda(lambda value: value["workflow_output"])
    )
    dependencies = WorkflowDependencies(
        subgraphs={"approve": child}, digests={"approve": child.compiled_graph_digest}
    )
    version, _ = await save(app, parent, dependencies, {"approve": runnable})
    repository = WorkflowVersionRepository(app.state.connections.business)
    assert set(await repository.closure(version, 8, 20)) == {version.id, child.id}
    with pytest.raises(ServiceError) as error:
        await repository.closure(version, 1, 20)
    assert error.value.code == ErrorCode.PAYLOAD_TOO_LARGE
