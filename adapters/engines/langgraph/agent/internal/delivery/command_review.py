"""Preserve live command-review policy for a concrete isolated snapshot operation."""

from typing import TYPE_CHECKING

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.approvals import ApprovalService
from zeekagent.adapters.engines.langgraph.execution.api.human_tools import review_operation
from zeekagent.adapters.engines.langgraph.execution.api.session_permissions import (
    current_permissions,
)
from zeekagent.adapters.engines.runtime.execution.api.approval_editing import editable_review
from zeekagent.adapters.storage.api.approval_tables import approvals
from zeekagent.domain.operations import Operation

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


async def review_scoped_command(tools: "FileToolMiddleware", operation: Operation) -> None:
    live = await current_permissions(tools.resolver, tools.run.session_id, tools.run.id)
    needs_review = any(
        settings.automatic_level == "workspace_readonly"
        for settings in (
            *tools.frozen.automatic_settings(frozen=True),
            *live.automatic_settings(),
        )
    )
    async with tools.journal.database.engine.connect() as connection:
        existing = await connection.scalar(
            select(approvals.c.id).where(approvals.c.operation_id == operation.id)
        )
    edited = editable_review.get()
    if (
        needs_review
        or existing is not None
        or (
            edited is not None
            and edited.matches(tools.run.id, tools.observer.invocation_id)
            and edited.edited_from is not None
        )
    ):
        await review_operation(ApprovalService(tools.journal.database), operation, high_risk=False)
