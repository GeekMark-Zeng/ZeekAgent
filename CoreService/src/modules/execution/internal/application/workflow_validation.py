"""Complete local workflow checks; external resource resolution is a separate boundary."""

from zeekagent.domain.workflows import WorkflowDocument
from zeekagent.modules.execution.internal.application.workflow_bindings import WorkflowBindings
from zeekagent.modules.execution.internal.application.workflow_conversion import check_tree_budget
from zeekagent.modules.execution.internal.application.workflow_flow import WorkflowFlow
from zeekagent.modules.execution.internal.application.workflow_structure import (
    check_workflow_structure,
)


def validate_local(document: WorkflowDocument, max_depth: int, max_items: int) -> WorkflowBindings:
    check_tree_budget(document.model_dump(by_alias=True), max_depth, max_items)
    check_workflow_structure(document, max_depth, max_items)
    bindings = WorkflowBindings(document, max_depth, max_items)
    bindings.validate()
    WorkflowFlow(document, max_items).validate()
    return bindings
