"""Offer owned implementation receipts without replacing independent check coverage decisions."""

import asyncio
import json
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from sqlalchemy import and_, or_, select, true

from zeekagent.adapters.engines.langgraph.agent.internal.delivery.receipt_inputs import (
    matching_inputs,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.process_tools import (
    command_preview,
    process_summary,
)
from zeekagent.adapters.engines.langgraph.verification.validation_failures import environment_digest
from zeekagent.adapters.engines.langgraph.verification.verification_evidence import (
    accepted_child_invocations,
    accepted_child_receipt,
    valid_snapshot_receipt,
)
from zeekagent.adapters.engines.runtime.execution.api.development_evidence import (
    prior_evidence_runs,
)
from zeekagent.adapters.engines.runtime.verification.browser_touch_evidence import (
    has_tap,
    owned_browser_stdout,
)
from zeekagent.adapters.storage.api.execution_tables import invocations
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_tables import processes
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.operation_receipts import process_receipt
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process
from zeekagent.domain.serialization import content_digest
from zeekagent.security.browser_evidence import project_browser_report
from zeekagent.verification.browser_assertion_references import (
    browser_assertion_receipt,
)
from zeekagent.verification.cli_transaction_evidence import LaunchProof

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


RECEIPT_CATALOG_LIMIT = 32


class CommandObservations(NamedTuple):
    actions: dict[str, dict[str, Any]]
    logs: dict[str, str]
    launches: dict[str, LaunchProof]


async def execution_observation_revision(parent: "FileToolMiddleware") -> str:
    """Detect new settled observations without admitting their ownership or coverage as evidence."""
    async with parent.journal.database.engine.connect() as connection:
        rows = (
            await connection.execute(
                select(
                    processes.c.id,
                    processes.c.status,
                    processes.c.snapshot_json["exit_code"].as_integer(),
                    processes.c.snapshot_json["finished_at"].as_string(),
                )
                .where(
                    processes.c.run_id == parent.run.id,
                    processes.c.snapshot_json["generation"].as_integer() == parent.run.generation,
                    processes.c.snapshot_json["finished_at"].as_string().is_not(None),
                )
                .order_by(processes.c.id)
            )
        ).all()
    # Failed probes also add information; the normal receipt gate still evaluates every citation.
    return content_digest([list(row) for row in rows])


async def reusable_processes(
    parent: "FileToolMiddleware",
    snapshot: dict[str, Any],
    *,
    identifiers: frozenset[str] | None = None,
    observations: CommandObservations | None = None,
) -> dict[str, dict[str, Any]]:
    """Require the exact unchanged tree, operation identity, and local invocation scope.

    These are candidates for a verifier, not automatically passing reports. The verifier
    still decides whether commands cover the requested checks and whether external
    dependencies or the environment need fresh validation.
    """
    configuration, run = parent.configuration, parent.run
    if configuration.execution_mode != "trusted_local":
        return {}
    copy = await parent.copy()
    if copy is None:
        return {}
    async with parent.journal.database.engine.connect() as connection:
        main_ids = {parent.observer.invocation_id}
        ordinal = await connection.scalar(
            select(invocations.c.ordinal).where(
                invocations.c.id == parent.observer.invocation_id,
                invocations.c.run_id == run.id,
                invocations.c.generation == run.generation,
                invocations.c.parent_id.is_(None),
                invocations.c.snapshot_json["kind"].as_string() == "main_agent",
                invocations.c.snapshot_json["depth"].as_integer() == 0,
            )
        )
        if ordinal is not None:
            # A steering boundary can replace the main invocation while retaining the
            # same run, generation and checkpoint. Completed effects remain evidence.
            main_ids.update(
                await connection.scalars(
                    select(invocations.c.id).where(
                        invocations.c.run_id == run.id,
                        invocations.c.generation == run.generation,
                        invocations.c.parent_id.is_(None),
                        invocations.c.ordinal <= ordinal,
                        invocations.c.snapshot_json["kind"].as_string() == "main_agent",
                        invocations.c.snapshot_json["depth"].as_integer() == 0,
                    )
                )
            )
        previous = await prior_evidence_runs(connection, run.id)
        children = await accepted_child_invocations(
            connection, {run.id, *previous}, configuration.development_id
        )
        query = (
            select(
                processes.c.snapshot_json,
                operations.c.snapshot_json,
                invocations.c.snapshot_json["kind"].as_string(),
                operations.c.logical_key,
            )
            .join(operations, operations.c.id == processes.c.operation_id)
            .join(
                invocations,
                invocations.c.id == processes.c.snapshot_json["invocation_id"].as_string(),
            )
            .where(
                or_(
                    and_(
                        processes.c.run_id == run.id,
                        processes.c.snapshot_json["generation"].as_integer() == run.generation,
                        processes.c.snapshot_json["invocation_id"]
                        .as_string()
                        .in_([*main_ids, *children]),
                    ),
                    processes.c.run_id.in_(previous),
                ),
                processes.c.status == "exited",
                operations.c.status == "succeeded",
                processes.c.id.in_(identifiers) if identifiers is not None else true(),
            )
            .order_by(processes.c.updated_at.desc(), processes.c.id.desc())
        )
        candidates = {}
        # Older current evidence can outlive many more recent expired receipts.
        async with connection.stream(query) as rows:
            async for (
                process_value,
                operation_value,
                invocation_kind,
                logical_key,
            ) in rows.yield_per(RECEIPT_CATALOG_LIMIT):
                process = Process.model_validate(process_value)
                operation = Operation.model_validate(operation_value)
                argv = operation.normalized_action.get("argv")
                if (
                    not isinstance(argv, list)
                    or not argv
                    or not all(isinstance(item, str) for item in argv)
                ):
                    continue
                source = previous.get(process.run_id or "")
                child = children.get(process.invocation_id or "")
                child_identity = accepted_child_receipt(child, process, operation)
                current_identity = (process.run_id, process.generation) == (
                    run.id,
                    run.generation,
                ) and process.invocation_id in main_ids
                previous_identity = (
                    source is not None and source["generation"] == process.generation
                )
                if (
                    not (current_identity or previous_identity or child_identity)
                    or not (
                        (process.run_id, process.generation) == (run.id, run.generation)
                        or previous_identity
                    )
                    or (invocation_kind != "main_agent" and not child_identity)
                    or (operation.run_id, operation.generation, operation.invocation_id)
                    != (process.run_id, process.generation, process.invocation_id)
                    or operation.execution_context != process.execution_context
                    or process.execution_context.mode != "trusted_local"
                    or process.execution_context.working_copy_id != copy.id
                    or process.execution_context.environment_id is not None
                    or process.execution_context.trusted_host_mcp
                    or (
                        process.exit_code != 0
                        and not logical_key.startswith("verification-command:")
                    )
                    or process.termination_reason != "completed"
                    or process.finished_at is None
                    or operation.normalized_action.get("tool")
                    not in {"run_shell", "run_validation"}
                    or operation.normalized_action.get(
                        "verification_capture_config_digest"
                        if child_identity
                        or operation.normalized_action.get("tool") == "run_validation"
                        and "verification_capture_config_digest" in operation.normalized_action
                        else "capture_config_digest"
                    )
                    != snapshot["capture_config_digest"]
                    or operation.target.get("root_path") != copy.root_path
                ):
                    continue
                try:
                    if operation.normalized_action.get("validation_backend") == "playwright_sdk":
                        from ..agent.internal.tools.browser_tools import (
                            BrowserValidation,
                        )

                        current_environment = await BrowserValidation(parent).environment(
                            cast(list[str], argv)
                        )
                    else:
                        current_environment = await asyncio.to_thread(
                            environment_digest, cast(list[str], argv)
                        )
                except (OSError, ServiceError, ValueError):
                    # Unavailable or invalid runtimes cannot validate retained evidence.
                    continue
                if operation.normalized_action.get("environment_digest") != current_environment:
                    continue
                validation = operation.normalized_action.get("tool") == "run_validation"
                proof = await matching_inputs(parent, operation, snapshot) if validation else None
                if validation and (
                    (not configuration.task_scope_required)
                    or proof is None
                    or not valid_snapshot_receipt(
                        process, operation_value, proof["source_snapshot_digest"]
                    )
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
                snapshot_ids = [
                    receipt.get(key) for key in ("before_snapshot_id", "after_snapshot_id")
                ]
                if any(not isinstance(identifier, str) for identifier in snapshot_ids):
                    continue
                snapshots = (
                    await connection.scalars(
                        select(file_snapshots.c.snapshot_json).where(
                            file_snapshots.c.id.in_(snapshot_ids),
                            file_snapshots.c.workspace_id == copy.workspace_id,
                        )
                    )
                ).all()
                if len(snapshots) != len(set(snapshot_ids)) or any(
                    value["manifest"]["digest"]
                    != (proof["source_snapshot_digest"] if proof else snapshot["digest"])
                    for value in snapshots
                ):
                    continue
                browser_backend = operation.normalized_action.get("validation_backend") in {
                    "playwright_mcp",
                    "playwright_sdk",
                }
                summary = (
                    await command_preview(
                        parent.processes,
                        process,
                        operation,
                        max_output_bytes=2048,
                        logs=observations.logs if observations else None,
                        launches=observations.launches if observations else None,
                    )
                    if validation and not browser_backend
                    else await process_summary(parent.processes, process, max_output_bytes=2048)
                )
                scenario = operation.normalized_action.get("browser_scenario")
                touch = browser_backend and isinstance(scenario, dict) and has_tap(scenario)
                if browser_backend and process.stdout_artifact_id is not None:
                    artifact, data = await parent.processes.artifacts.content(
                        process.stdout_artifact_id
                    )
                    if touch and not owned_browser_stdout(process, artifact):
                        continue
                    try:
                        browser = json.loads(data)
                    except ValueError:
                        browser = None
                    if isinstance(browser, dict):
                        # A head/tail stdout preview hides the intervening assertions beneath
                        # page trees. Offer every outcome; original stdout and trees remain durable.
                        summary.pop("stdout", None)
                        summary.pop("stdout_truncated", None)
                        summary["browser"] = project_browser_report(
                            browser, review=True, include_latest_snapshot=True
                        )
                        summary.update(
                            browser_assertion_receipt(
                                process.id,
                                scenario,
                                browser,
                                completed=process.exit_code == 0,
                            )
                        )
                if touch and not summary.get("touch_steps"):
                    continue
                if observations is not None:
                    observations.actions[process.id] = operation.normalized_action
                candidate = {
                    **summary,
                    "arguments": operation.normalized_action["arguments"],
                    "configuration_digest": source["config_digest"]
                    if source
                    else run.config_digest,
                    "snapshot_digest": snapshot["digest"],
                    "capture_config_digest": snapshot["capture_config_digest"],
                    **(proof if proof else {}),
                    **(
                        {"delegation_task_id": child.id, "delegation_epoch": child.execution_epoch}
                        if child_identity and child is not None
                        else {}
                    ),
                    **(
                        {
                            "tool": "run_validation",
                            "execution_scope": "readonly_snapshot",
                            "validation_snapshot_id": operation.normalized_action[
                                "before_snapshot_id"
                            ],
                            "closed_input_paths": operation.normalized_action.get(
                                "closed_input_paths"
                            ),
                        }
                        if validation
                        else {}
                    ),
                }
                candidates[process.id] = candidate
                if identifiers is None and len(candidates) == RECEIPT_CATALOG_LIMIT:
                    break
        return candidates
