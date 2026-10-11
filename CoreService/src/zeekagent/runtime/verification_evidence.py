"""Validate process receipts and invalidate reports after relevant file changes."""

import json
from typing import Any

from pathspec import GitIgnoreSpec
from sqlalchemy import select

from zeekagent.domain.processes import Process
from zeekagent.domain.resources import Message
from zeekagent.domain.verification import (
    VerificationCheck,
    VerificationReport,
    VerificationSettings,
)
from zeekagent.persistence.history_queries import message_view
from zeekagent.persistence.process_tables import processes
from zeekagent.persistence.transactions import Database


def select_checks(
    settings: VerificationSettings, changed: list[str], *, requested: bool
) -> list[VerificationCheck]:
    checks = list(settings.checks)
    if settings.automatic and not checks and (changed or requested):
        documentation_only = bool(changed) and all(
            path.endswith((".md", ".txt", ".rst")) or path.startswith(".plan/") for path in changed
        )
        if not documentation_only:
            checks.append(
                VerificationCheck(
                    name="tests",
                    agent="tester",
                    stage="test",
                    requires_process=True,
                    instructions="Determine relevant tests from project rules and configuration. "
                    "Add meaningful tests when needed, then run the minimal affected tests. "
                    "Do not run an unrelated full suite. Report missing prerequisites as blocked, "
                    "and cite the process IDs of commands actually run.",
                )
            )
        checks.append(
            VerificationCheck(
                name="review",
                agent="code-reviewer",
                stage="review",
                instructions="Review the changed files for actionable defects and inconsistencies. "
                "Inspect relevant sources directly, do not edit, and cite dependency paths.",
            )
        )
    return [
        check
        for check in checks
        if check.enabled
        and (
            (requested and not changed)
            or any(GitIgnoreSpec.from_lines(check.paths).match_file(path) for path in changed)
        )
    ]


def invalidated(report: VerificationReport, changed: list[str]) -> bool:
    if not changed:
        return False
    if report.process_ids:
        return True
    dependencies = set(report.dependency_paths) | set(report.affected_paths)
    return not dependencies or bool(dependencies.intersection(changed))


async def observed_dependencies(
    database: Database, session_id: str, invocation_id: str
) -> tuple[bool, list[str] | None]:
    async with database.engine.connect() as connection:
        values = list(
            (
                await connection.scalars(
                    message_view(session_id, invocation_id=invocation_id, role="tool")
                )
            ).all()
        )
    observed, broad, paths = False, False, set()
    for value in values:
        for block in Message.model_validate(value).content_blocks:
            if (
                block.type != "tool_result"
                or not isinstance(block.data, dict)
                or block.data.get("status") != "success"
            ):
                continue
            if block.tool_name in {
                "list_directory",
                "search_files",
                "search_content",
                "git_status",
                "git_diff",
                "git_log",
                "run_shell",
            }:
                observed, broad = True, True
            elif block.tool_name == "read_file" and block.text:
                try:
                    result = json.loads(block.text)
                except ValueError:
                    continue
                if isinstance(result, dict) and isinstance(result.get("path"), str):
                    observed = True
                    paths.add(result["path"])
    return observed, None if broad else sorted(paths)


async def validate_receipts(
    database: Database,
    report: VerificationReport,
    check: VerificationCheck,
    *,
    run_id: str,
    generation: int,
    invocation_id: str,
    reusable_process_ids: frozenset[str] = frozenset(),
) -> tuple[VerificationReport, list[dict[str, Any]]]:
    async with database.engine.connect() as connection:
        values = (
            list(
                (
                    await connection.scalars(
                        select(processes.c.snapshot_json).where(
                            processes.c.id.in_(report.process_ids)
                        )
                    )
                ).all()
            )
            if report.process_ids
            else []
        )
    records = [Process.model_validate(value) for value in values]
    valid = len(records) == len(set(report.process_ids)) and all(
        (record.run_id, record.generation) == (run_id, generation)
        and (record.invocation_id == invocation_id or record.id in reusable_process_ids)
        for record in records
    )
    reason = None
    if not valid:
        reason = "The report referenced unavailable or unowned process evidence."
    elif report.status == "passed" and check.requires_process and not records:
        reason = "This check requires an actual managed process receipt."
    elif report.status == "passed" and any(
        record.status != "exited"
        or record.exit_code != 0
        or record.termination_reason != "completed"
        for record in records
    ):
        reason = "The reported success is not supported by the cited process results."
    if reason:
        report = report.model_copy(update={"status": "blocked", "summary": reason})
    return report, [
        {
            "process_id": record.id,
            "exit_code": record.exit_code,
            "status": record.status,
            "termination_reason": record.termination_reason,
            "stdout_artifact_id": record.stdout_artifact_id,
            "stderr_artifact_id": record.stderr_artifact_id,
        }
        for record in records
        if valid
    ]
