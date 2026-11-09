"""Restore settled independent judgments as history, never as current passing checks."""

from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from zeekagent.modules.agent.internal.runtime.verification_evidence import (
    accepted_child_invocations,
)
from zeekagent.modules.agent.internal.runtime.verification_handoff import (
    retained_verification_reports,
)
from zeekagent.modules.agent.internal.runtime.verification_reuse import reusable_processes
from zeekagent.modules.storage.api.working_copy_tables import file_snapshots

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware


async def primary_review_history(
    parent: "FileToolMiddleware", current: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    async with parent.journal.database.engine.connect() as connection:
        tasks = await accepted_child_invocations(
            connection, {parent.run.id}, parent.configuration.development_id
        )
        rows = (
            await connection.execute(
                select(
                    file_snapshots.c.id,
                    file_snapshots.c.snapshot_json["manifest"]["digest"].as_string(),
                ).where(
                    file_snapshots.c.id.in_([task.baseline_snapshot_id for task in tasks.values()]),
                    file_snapshots.c.workspace_id == parent.configuration.workspace_id,
                )
            )
        ).all()
    history: dict[str, dict[str, Any]] = {}
    for identifier, digest in rows:
        snapshot = {
            "snapshot_id": identifier,
            "digest": digest,
            "capture_config_digest": current["capture_config_digest"],
        }
        # Validate ownership, settled epochs, source closure and environment against the
        # original immutable inputs. A changed current file does not erase an old finding.
        reusable = await reusable_processes(parent, snapshot)
        reports = await retained_verification_reports(parent, snapshot, reusable)
        for item in reports:
            if not isinstance(item, dict):
                continue
            report = item.get("report")
            if not isinstance(report, dict) or report.get("status") not in {"passed", "failed"}:
                continue
            name = "historical:" + str(item["task_id"])
            history[name] = {
                **item,
                "name": name,
                "historical": True,
                "snapshot": snapshot,
                "verification_executor": "independent_history",
                "configuration_digest": parent.run.config_digest,
            }
    return history
