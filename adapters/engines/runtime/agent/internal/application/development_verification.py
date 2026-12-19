"""Carry unmet verification across execution segments without rerunning informational turns."""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.api.development_tables import development_executions
from zeekagent.adapters.storage.api.run_tables import runs
from zeekagent.domain.runs import Run, RunConfiguration


@dataclass
class VerificationObligations:
    checks: dict[str, bool] = field(default_factory=dict)
    incomplete_stage: bool = False

    def observe(self, phase: dict[str, Any]) -> None:
        if phase.get("phase") != "verify":
            return
        details = phase.get("details", {})
        reports = details.get("reports")
        required = details.get("required_checks", [])
        if not isinstance(required, list) or any(not isinstance(name, str) for name in required):
            self.incomplete_stage = True
            return
        for name in required:
            self.checks[name] = True
        if reports is None:
            if phase.get("status") not in {"completed", "skipped"}:
                self.incomplete_stage = True
            return
        if not isinstance(reports, dict):
            self.incomplete_stage = True
            return
        complete_evidence = bool(reports)
        observed_pass = False
        for name, entry in reports.items():
            if not isinstance(entry, dict) or not isinstance(entry.get("report"), dict):
                self.checks[name] = True
                complete_evidence = False
                continue
            mandatory = name in required or entry.get("required", True) is not False
            if not mandatory and not self.checks.get(name, False):
                self.checks.pop(name, None)
                continue
            status = entry["report"].get("status")
            passed = status == "passed" and not entry.get("stale")
            if passed:
                # Fresh service-validated completion uses the current frozen check contract.
                # A legitimate contract change does not require reviving the old instructions.
                self.checks.pop(name, None)
                observed_pass = True
            elif status == "skipped" and not mandatory and not self.checks.get(name, False):
                self.checks.pop(name, None)
            else:
                self.checks[name] = mandatory or self.checks.get(name, False)
                complete_evidence = False
        if phase.get("status") not in {"completed", "skipped"} and (
            not reports or complete_evidence
        ):
            self.incomplete_stage = True
        elif (
            phase.get("status") == "completed"
            and complete_evidence
            and observed_pass
            and all(name in reports for name in required)
        ):
            self.incomplete_stage = False

    @property
    def satisfied(self) -> bool:
        return not self.checks and not self.incomplete_stage


async def development_verification_satisfied(
    connection: AsyncConnection, run: Run, configuration: RunConfiguration
) -> bool:
    """Fold only this goal's durable phases, in admitted execution order."""
    if configuration.development_epoch is None:
        return False
    values = await connection.scalars(
        select(runs.c.snapshot_json["phases"])
        .join(development_executions, development_executions.c.run_id == runs.c.id)
        .where(
            development_executions.c.development_id == configuration.development_id,
            development_executions.c.epoch <= configuration.development_epoch,
            runs.c.session_id == run.session_id,
            runs.c.id != run.id,
        )
        .order_by(development_executions.c.epoch, runs.c.created_at, runs.c.id)
    )
    obligations = VerificationObligations()
    for phases in values:
        if not isinstance(phases, list):
            return False
        for phase in phases:
            if not isinstance(phase, dict):
                return False
            obligations.observe(phase)
    for phase in run.phases:
        obligations.observe(phase.model_dump(mode="json"))
    return obligations.satisfied
