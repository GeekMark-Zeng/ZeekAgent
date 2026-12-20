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
    if not entry.get("invocation_id") or entry.get("verification_executor") == "main":
        return False
    if report.get("status") in {"passed", "failed"} and not entry.get("failure"):
        return True
    # A rejected claim may still carry the model's requested IDs. Only service-admitted
    # receipts establish an observation. Restored history has already passed the
    # original ownership, snapshot and execution checks in primary_review_history.
    admitted = {
        record["process_id"]: record.get("exit_code")
        for record in entry.get("receipts", [])
        if record.get("status") == "exited" and record.get("termination_reason") == "completed"
    }
    for item in report.get("acceptance_items", []):
        ids = item.get("process_ids", [])
        if not ids or item.get("status") not in {"passed", "failed"}:
            continue
        if "receipts" not in entry and not entry.get("failure"):
            return True
        if all(
            pid in admitted and (item["status"] == "failed" or admitted[pid] == 0) for pid in ids
        ):
            return True
    return False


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
        if prior and (
            has_reviewed_outcome(prior) or prior.get("report", {}).get("acceptance_items")
        ):
            # Preserve obligations even when there was no admissible independent observation.
            key = f"historical:{prior.get('invocation_id') or 'unattributed'}:{name}"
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


def closure_reports(
    checks: list[dict[str, Any]],
    prior: dict[str, dict[str, Any]],
    snapshot: dict[str, Any],
    changed: list[str],
    evidence: dict[str, Any] | None,
    rejected: VerificationReport | None,
    reasons: list[str],
) -> dict[str, dict[str, Any]]:
    """Only admitted evidence can replace a blocked or failed independent result."""
    reports = {}
    reason = (
        "Main verification could not close all requirements: "
        + ", ".join(reasons)
        + ". Progress and evidence are preserved."
    )[:32768]
    for check in checks:
        report = evidence
        if report is None:
            previous = prior.get(check["name"], {})
            unresolved = previous.get("report", {})
            if rejected is not None:
                unresolved = rejected.model_dump(mode="json")
                previous = {**previous, "snapshot": snapshot}
            if unresolved.get("status") in {"failed", "blocked"}:
                prefix = unresolved["summary"][: max(0, 32767 - len(reason))]
                fallback = {
                    **unresolved,
                    "summary": prefix + " " + reason if prefix else reason,
                }
            else:
                fallback = VerificationReport(
                    status="blocked",
                    summary=reason,
                    findings=[],
                    affected_paths=changed,
                    dependency_paths=[],
                    process_ids=[],
                ).model_dump(mode="json")
            report = {**previous, "report": fallback}
        reports[check["name"]] = {
            **report,
            "name": check["name"],
            "snapshot": snapshot if evidence is not None else report.get("snapshot", snapshot),
            "check_digest": content_digest(check),
            "verification_executor": "main",
        }
    return reports
