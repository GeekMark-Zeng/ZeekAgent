"""Admit a one-time workspace binding without widening an existing run's scope."""

from pathlib import Path

from sqlalchemy.engine import RowMapping

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.files.api.workspace_locations import directory_status
from zeekagent.modules.storage.api.lifecycle_records import deletion_blockers, owned_records
from zeekagent.modules.storage.api.resource_scope import require_workspace
from zeekagent.modules.storage.api.transactions import Transaction


async def admit_workspace_binding(
    transaction: Transaction, session: RowMapping, workspace_id: str
) -> None:
    if session["workspace_id"] == workspace_id:
        return
    if session["workspace_id"] is not None or session["working_copy_id"] is not None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "A session's existing workspace cannot be changed. Start a new session instead.",
            409,
        )
    if session["archived_at"] is not None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "Restore the session before selecting a workspace.", 409
        )
    blockers = deletion_blockers(await owned_records(transaction, [session["id"]]))
    if blockers:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Finish or cancel active work and reconcile uncertain operations before "
            "selecting a workspace.",
            409,
            details={"blocking_resources": blockers},
        )
    workspace = await require_workspace(transaction.connection, workspace_id, writable=True)
    status = await directory_status(Path(workspace["canonical_root"]), workspace["root_identity"])
    if status != "available":
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The selected workspace directory is unavailable. Open an accessible folder.",
            409,
            details={"workspace_id": workspace_id, "directory_status": status},
        )
