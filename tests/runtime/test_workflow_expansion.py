"""Repeated immutable subgraphs share one total compilation size budget."""

from copy import deepcopy

import pytest

from tests.api.test_events import app as app
from tests.api.test_workflow_conversion import document as document
from tests.persistence.test_workflow_versions import approval_document as approval_document
from tests.persistence.test_workflow_versions import save
from zeekagent.adapters.engines.langgraph.workflows.workflow_factory import WorkflowGraphFactory
from zeekagent.adapters.storage.internal.persistence.workflow_versions import (
    WorkflowVersionRepository,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.workflow_resources import WorkflowDependencies


async def test_repeated_subgraphs_cannot_expand_beyond_total_node_limit(
    app, approval_document, monkeypatch
):
    child, kernel = await save(app, approval_document)
    for depth in range(10):
        parent = deepcopy(approval_document)
        node = {
            "type": "subgraph",
            "workflow_ref": child.workflow_id,
            "workflow_digest": child.compiled_graph_digest,
            "input_schema": {"$ref": "#/$defs/Topic"},
            "output_schema": {"$ref": "#/$defs/Draft"},
            "bindings": {"topic": {"from": "/input/topic"}},
        }
        parent.update(
            id=f"level-{depth}",
            entry="first",
            nodes={"first": node, "second": node},
            edges=[{"from": "first", "to": "second"}, {"from": "second", "to": "END"}],
            output_bindings={"text": {"from": "/nodes/second/output/text"}},
        )
        dependencies = WorkflowDependencies(
            subgraphs={"first": child, "second": child},
            digests={"first": child.compiled_graph_digest, "second": child.compiled_graph_digest},
        )
        runnable = WorkflowGraphFactory.subgraph(kernel)
        child, kernel = await save(
            app, parent, dependencies, {"first": runnable, "second": runnable}
        )
    factory = WorkflowGraphFactory(
        WorkflowVersionRepository(app.state.connections.business), 64, 1000
    )

    def unexpected_compilation(*args, **kwargs):
        raise AssertionError("Compilation started before verifying total expansion.")

    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.workflows.workflow_factory.compile_workflow",
        unexpected_compilation,
    )
    with pytest.raises(ServiceError, match="expanded") as error:
        await factory.build(child.document, dependencies, child.id)
    assert error.value.status_code == 413
