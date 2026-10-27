"""Make private paths, contradictory requirements and recovery facts explicit to agents."""

from pathlib import Path
from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import validate_snapshot_path

PRIVATE_INPUT_GUIDANCE = (
    "Your file tools read a private frozen input snapshot plus your own file overlay, not the "
    "live host workspace. Use relative keys: read_file(path='INDEX.md'), "
    "read_file(path='src/config.js'), list_directory(path='.'). Omit max_lines to finish a small "
    "file within existing bounds, or specify start_line/max_lines for a focused range. "
    "Text pagination uses start_line, never byte offset. A host absolute path in the assignment "
    "does not grant host access. Writes still require exact relative owned files. Missing sibling "
    "inputs must be coordinated, never read through the host filesystem."
)

CONTRACT_GUIDANCE = (
    "Before implementation, compare the task, acceptance criteria, non-goals and supplied "
    "interface. Check universal rules against required exceptions, incompatible numeric bounds "
    "and conflicting signatures. For example, an array required to contain only one value "
    "cannot also contain required holes or other values; make the exception explicit first. "
    "Do not guess a priority or weaken a criterion. If requirements conflict, call "
    "report_agent_blocked(reason='contract_conflict', conflicting_requirements=[two exact "
    "excerpts], message=the smallest decision needed) BEFORE affected writes or tests. "
    "A coordinator clarification resumes this same task and keeps previous work and ownership. "
    "Use one agreed interface signature unless compatibility is explicitly required."
)


def private_read_arguments(root: Path, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Only map unambiguous in-root read aliases; never consult live file contents."""
    if name not in {"read_file", "list_directory", "search_files", "search_content"}:
        return arguments
    path = arguments.get("path")
    if not isinstance(path, str) or path.startswith("skill://"):
        return arguments
    candidate = Path(path)
    if not candidate.is_absolute():
        return arguments
    parts = path.replace("\\", "/").split("/")
    resolved = candidate.resolve()
    root = root.resolve()
    if (
        ".." in parts
        or any(part.casefold() == ".git" for part in parts)
        or not resolved.is_relative_to(root)
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "Use a relative path in the task snapshot. Absolute paths outside its workspace, "
            "parent traversal and Git metadata are not available to this task.",
            403,
            details={"reason": "task_path_outside_view", "path_mode": "workspace_relative"},
        )
    relative = resolved.relative_to(root).as_posix()
    if relative != ".":
        validate_snapshot_path(relative)
    return {**arguments, "path": relative}


def failure_view(result: dict[str, Any]) -> dict[str, Any]:
    """Expose bounded failure categories in compact status, without private provider bodies."""
    error = result.get("error")
    if isinstance(error, dict):
        details = error.get("details") or {}
        return {
            "failure": {
                "code": str(error.get("code", "specialist_failed")),
                "message": str(error.get("message", ""))[:768],
                "stage": details.get("failure_stage", details.get("reason")),
                "recovery": details.get("recovery", "inspect_same_task"),
            }
        }
    if result.get("reason") == "contract_conflict":
        return {
            "failure": {
                "code": "contract_conflict",
                "stage": "assignment",
                "message": "Resolve the quoted contradictory requirements before affected work.",
                "recovery": "clarify_same_task",
            }
        }
    report = result.get("structured_result")
    criteria = report.get("criteria") if isinstance(report, dict) else None
    if (
        result.get("status") == "blocked"
        and isinstance(criteria, list)
        and criteria
        and all(isinstance(item, dict) and item.get("status") == "passed" for item in criteria)
    ):
        return {
            "failure": {
                "code": "delivery_outcome_unresolved",
                "stage": "delivery_report",
                "message": str(result.get("summary", ""))[:768],
                "recovery": "review_existing_receipts",
                "next_step": "Read the full report and retained receipts before resuming the same "
                "owner. Fixing report format or removing failed historical IDs does not require a "
                "fresh execution by itself. Reuse successful receipts only after input, "
                "environment and coverage validation; "
                "execute checks with actual gaps or changed inputs. "
                "This guidance does not accept the task or establish a passing outcome.",
            }
        }
    return {}
