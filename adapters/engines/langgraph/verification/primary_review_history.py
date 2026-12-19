"""Restore settled independent judgments as history, never as current passing checks."""

from typing import TYPE_CHECKING, Any

from zeekagent.adapters.engines.langgraph.verification.verification_evidence import (
    accepted_child_invocations,
)
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.adapters.storage.api.verification_history import review_input_history
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import VerificationReport

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def has_reviewed_outcome(entry: dict[str, Any]) -> bool:
    """A mixed blocked review can contain real observations, never automatic acceptance."""
    report = entry.get("report", {})
    return bool(
        entry.get("invocation_id")
        and entry.get("verification_executor") != "main"
        and (
            report.get("status") in {"passed", "failed"}
            or any(
                item.get("status") in {"passed", "failed"} and item.get("process_ids")
                for item in report.get("acceptance_items", [])
            )
        )
    )


def recovery_reports(
    reports: dict[str, dict[str, Any]],
    checks: list[dict[str, Any]],
    rejected: VerificationReport | None,
    snapshot: dict[str, Any],
    invocation: str,
) -> dict[str, dict[str, Any]]:
    """Keep reviewed obligations when current feedback occupies their check slot."""
    if rejected is None:
        return reports
    result = dict(reports)
    for check in checks:
        name = check["name"]
        prior = reports.get(name)
        if prior and has_reviewed_outcome(prior):
            key = f"historical:{prior['invocation_id']}:{name}"
            result[key] = {**prior, "name": key, "historical": True}
        result[name] = {
            "name": name,
            "report": rejected.model_dump(mode="json"),
            "snapshot": snapshot,
            "verification_executor": "main",
            "invocation_id": invocation,
            "check_digest": content_digest(check),
        }
    return result


async def primary_review_history(
    parent: "FileToolMiddleware", current: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    async with parent.journal.database.engine.connect() as connection:
        tasks = await accepted_child_invocations(
            connection, {parent.run.id}, parent.configuration.development_id
        )
        rows, started = await review_input_history(
            connection,
            parent.configuration.workspace_id,
            [task.baseline_snapshot_id for task in tasks.values()],
            tasks.keys(),
        )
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
        for task in tasks.values():
            if (
                task.baseline_snapshot_id != identifier
                or task.contract.purpose != "verification"
                or task.contract.writable_paths
                or (task.run_id, task.generation) != (parent.run.id, parent.run.generation)
                or task.result.get("invocation_id") != task.invocation_id
            ):
                continue
            try:
                report = VerificationReport.model_validate(task.result.get("structured_result"))
            except ValueError:
                continue
            own = {
                key
                for key, value in reusable.items()
                if value.get("invocation_id") == task.invocation_id
                and value.get("delegation_task_id") == task.id
                and value.get("delegation_epoch") == task.execution_epoch
            }
            main = {
                key
                for key, value in reusable.items()
                if value.get("invocation_id") == parent.observer.invocation_id
                and not value.get("delegation_task_id")
            }
            if (
                not set(report.process_ids).intersection(own)
                or not set(report.process_ids) <= own | main
            ):
                continue
            # Borrowing an eligible main receipt must not erase this independent review.
            # At least one owned receipt still binds the judgment to its settled epoch.
            name = "historical:" + task.id
            history[name] = {
                "task_id": task.id,
                "invocation_id": task.invocation_id,
                "execution_epoch": task.execution_epoch,
                "report": report.model_dump(mode="json"),
                "name": name,
                "historical": True,
                "snapshot": snapshot,
                "review_started_at": started[str(task.invocation_id)],
                "verification_executor": "independent_history",
                "configuration_digest": parent.run.config_digest,
            }
    return dict(sorted(history.items(), key=lambda item: (item[1]["review_started_at"], item[0])))
