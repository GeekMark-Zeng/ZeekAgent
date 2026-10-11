"""Offer owned implementation receipts without replacing independent check coverage decisions."""

from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from zeekagent.domain.operation_receipts import process_receipt
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process
from zeekagent.domain.serialization import canonical_json
from zeekagent.persistence.operation_tables import operations
from zeekagent.persistence.process_tables import processes
from zeekagent.persistence.working_copy_tables import file_snapshots
from zeekagent.runtime.process_tools import process_summary

if TYPE_CHECKING:
    from zeekagent.runtime.file_tools import FileToolMiddleware


async def reusable_processes(
    parent: "FileToolMiddleware", snapshot: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    """Require the exact unchanged tree, operation identity, and local invocation scope.

    These are candidates for a verifier, not automatically passing reports. The verifier
    still decides whether commands cover the requested checks and whether external
    dependencies or the environment need fresh validation.
    """
    configuration, run = parent.configuration, parent.run
    if configuration.file_tool_version < 36 or configuration.execution_mode != "trusted_local":
        return {}
    copy = await parent.copy()
    if copy is None:
        return {}
    async with parent.journal.database.engine.connect() as connection:
        rows = (
            await connection.execute(
                select(processes.c.snapshot_json, operations.c.snapshot_json)
                .join(operations, operations.c.id == processes.c.operation_id)
                .where(
                    processes.c.run_id == run.id,
                    processes.c.status == "exited",
                    operations.c.status == "succeeded",
                )
                .order_by(processes.c.updated_at.desc())
                .limit(32)
            )
        ).all()
        candidates = {}
        remaining_chars = 24000
        for process_value, operation_value in rows:
            process = Process.model_validate(process_value)
            operation = Operation.model_validate(operation_value)
            if (
                (process.run_id, process.generation, process.invocation_id)
                != (run.id, run.generation, parent.observer.invocation_id)
                or process.execution_context.mode != "trusted_local"
                or process.execution_context.working_copy_id != copy.id
                or process.execution_context.environment_id is not None
                or process.exit_code != 0
                or process.termination_reason != "completed"
                or process.finished_at is None
                or operation.normalized_action.get("tool") != "run_shell"
                or operation.normalized_action.get("capture_config_digest")
                != snapshot["capture_config_digest"]
                or operation.target.get("root_path") != copy.root_path
            ):
                continue
            try:
                receipt = process_receipt(operation.result, process, operation)
            except ValueError:
                continue
            if any(
                receipt.get(key) != getattr(process, key)
                for key in (
                    "exit_code",
                    "termination_reason",
                    "stdout_artifact_id",
                    "stderr_artifact_id",
                )
            ):
                continue
            identifiers = [receipt.get(key) for key in ("before_snapshot_id", "after_snapshot_id")]
            if any(not isinstance(identifier, str) for identifier in identifiers):
                continue
            snapshots = (
                await connection.scalars(
                    select(file_snapshots.c.snapshot_json).where(
                        file_snapshots.c.id.in_(identifiers)
                    )
                )
            ).all()
            if len(snapshots) != len(set(identifiers)) or any(
                value["manifest"]["digest"] != snapshot["digest"] for value in snapshots
            ):
                continue
            summary = await process_summary(parent.processes, process)
            for stream in ("stdout", "stderr"):
                output = summary.get(stream)
                if isinstance(output, str) and len(output) > 2048:
                    summary[stream], summary[stream + "_truncated"] = output[:2048], True
            candidate = {
                **summary,
                "arguments": operation.normalized_action["arguments"],
                "configuration_digest": run.config_digest,
                "snapshot_digest": snapshot["digest"],
                "capture_config_digest": snapshot["capture_config_digest"],
            }
            size = len(canonical_json(candidate))
            if size <= remaining_chars:
                candidates[process.id] = candidate
                remaining_chars -= size
            if len(candidates) == 8:
                break
        return candidates
