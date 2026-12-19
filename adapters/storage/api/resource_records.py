"""Versioned resource record conversion and transactional configuration events."""

from sqlalchemy.engine import RowMapping

from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.events import EventDraft
from zeekagent.domain.resources import Session, Workspace
from zeekagent.domain.serialization import content_digest


def workspace_record(row: RowMapping) -> Workspace:
    return Workspace(
        id=row["id"],
        version=row["version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        root_path=row["canonical_root"],
        name=row["display_name"],
        description=row["description"],
        aliases=row["aliases"],
        modified_at=row["profile_modified_at"],
        vcs_kind=row["vcs_kind"],
        configuration_version=row["configuration_version"],
        archived=row["archived_at"] is not None,
        deleted_at=row["deleted_at"],
    )


def session_record(row: RowMapping) -> Session:
    return Session(
        id=row["id"],
        version=row["version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        workspace_id=row["workspace_id"],
        title=row["title"],
        model_ref=row["model_ref"],
        reasoning_effort=row["reasoning_effort"],
        permission_level=row["permission_level"],
        execution_mode=row["execution_mode"],
        parent_session_id=row["parent_session_id"],
        working_copy_id=row["working_copy_id"],
        active_run_id=row["active_run_id"],
        archived=row["archived_at"] is not None,
        context_epoch=row["context_epoch"],
        deleted_at=row["deleted_at"],
        purged_at=row["purged_at"],
        deletion_job_id=row["deletion_job_id"],
    )


async def configuration_event(
    transaction: Transaction, kind: str, resource: Workspace | Session
) -> None:
    await transaction.append_event(
        EventDraft(
            type="configuration.changed",
            session_id=resource.id if kind == "session" else None,
            payload={
                "resource_kind": kind,
                "resource_id": resource.id,
                "version": resource.version,
                "config_digest": content_digest(resource.model_dump(mode="json")),
            },
        )
    )
