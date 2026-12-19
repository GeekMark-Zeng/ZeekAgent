"""Review exact isolated command destinations before starting any process effect."""

from typing import TYPE_CHECKING

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.approvals import ApprovalService
from zeekagent.adapters.engines.langgraph.execution.api.grants import GrantService
from zeekagent.adapters.engines.langgraph.execution.api.human_tools import review_operation
from zeekagent.adapters.engines.runtime.execution.api.approval_editing import editable_review
from zeekagent.adapters.processes.api.container_egress import AuthorizeTarget
from zeekagent.adapters.storage.api.approval_tables import approvals
from zeekagent.domain.approvals import GrantScope
from zeekagent.domain.container_network import NetworkTarget
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import ExecutionContext, Operation
from zeekagent.domain.serialization import content_digest

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_tools import ShellTools


async def prepare_network(
    shell: "ShellTools", targets: list[NetworkTarget], copy_id: str, logical_key: str
) -> AuthorizeTarget:
    database = shell.service.database
    reviews, grants = ApprovalService(database), GrantService(database)
    bindings: dict[tuple[str, int], tuple[NetworkTarget, Operation, bool]] = {}
    scopes: tuple[GrantScope, ...] = ("session", "workspace", "user")
    for target in targets:
        await shell.authorize()
        identity = (target.host, target.port)
        if identity in bindings:
            if bindings[identity][0] != target:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "Conflicting network destination scopes.", 422
                )
            continue
        operation = await shell.service.operations.register(
            logical_key + ":network:" + content_digest(target.model_dump(mode="json")),
            {"kind": "container_network", "destination": target.model_dump(mode="json")},
            {"purpose": "container_egress", **target.model_dump(mode="json")},
            ExecutionContext(mode="isolated", working_copy_id=copy_id),
            run_id=shell.run.id,
            generation=shell.run.generation,
            invocation_id=shell.invocation_id,
        )
        async with database.transaction() as transaction:
            existing = await transaction.connection.scalar(
                select(approvals.c.id).where(approvals.c.operation_id == operation.id)
            )
            grant = None if target.allow_private else await grants.match(transaction, operation)
        reviewed = existing is not None or grant is None
        if reviewed:
            token = editable_review.set(None)
            try:
                await review_operation(
                    reviews, operation, target.allow_private, () if target.allow_private else scopes
                )
            finally:
                editable_review.reset(token)
        bindings[identity] = target, operation, reviewed

    async def authorize(target: NetworkTarget) -> None:
        await shell.authorize()
        frozen, operation, reviewed = bindings[(target.host, target.port)]
        if frozen != target:
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "The network target changed.", 403)
        if reviewed:
            token = editable_review.set(None)
            try:
                current = await reviews.request(
                    operation.id,
                    high_risk=target.allow_private,
                    grant_scopes=() if target.allow_private else scopes,
                )
            finally:
                editable_review.reset(token)
            if current.status != "approved":
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The network review is no longer valid.", 403
                )
        else:
            async with database.transaction() as transaction:
                if await grants.match(transaction, operation) is None:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED, "The network grant was revoked.", 403
                    )

    return authorize
