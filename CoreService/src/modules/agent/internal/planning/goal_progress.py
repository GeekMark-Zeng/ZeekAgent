"""Retain Goal obligations and detect stalled outcomes rather than cosmetic input churn."""

from typing import Any

from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import (
    AcceptanceEvidence,
    VerificationCheck,
    VerificationReport,
    inspection_key,
)
from zeekagent.modules.agent.internal.delivery.snapshot_scopes import changed_paths_and_parents
from zeekagent.modules.agent.internal.verification.coverage_identity import coverage_identities


def criterion_key(check: str, requirement: str) -> str:
    return "criterion:" + content_digest(
        {"check": check, "requirement": " ".join(requirement.casefold().split())}
    ).removeprefix("sha256:")


def _product_outcomes(name: str, report: VerificationReport) -> VerificationReport:
    # Historical service-generated contracts could use this delivery procedure as
    # their sole criterion. It cannot establish whether any product behavior works.
    procedure = "Return supported findings and actual verification evidence."
    if any(item.requirement != procedure for item in report.acceptance_items):
        return report
    if report.status == "failed":
        return report.model_copy(
            update={
                "acceptance_items": [
                    AcceptanceEvidence(
                        requirement=f"Resolve finding {content_digest(finding)[7:19]} in {name}.",
                        status="failed",
                        evidence=finding[:4096],
                        dependency_paths=report.dependency_paths,
                        process_ids=report.process_ids[:64],
                    )
                    for finding in report.findings
                ]
            }
        )
    if report.acceptance_items:
        return report.model_copy(
            update={
                "status": "blocked",
                "summary": "No observable product requirement was established by this report.",
                "user_answer": None,
                "acceptance_items": [],
            }
        )
    return report


async def retain_obligations(backend: Any, state: dict[str, Any]) -> dict[str, Any]:
    reports = dict(state["reports"])
    ledger = dict(state.get("goal_obligations", {}))
    for name, entry in reports.items():
        if entry.get("required") is False:
            continue
        previous = ledger.get(name, {})
        entry = dict(entry)
        inspections = dict(entry.get("inspections", {}))
        origin = entry.pop("followup_omissions", {})
        recheck = (
            set(origin["ids"])
            if origin
            and previous.get("invocation_id") == origin["invocation_id"]
            and entry["snapshot"]["digest"] == state["snapshot"]["digest"]
            and callable(getattr(backend, "evidence_current", None))
            else set()
        )
        report = _product_outcomes(name, VerificationReport.model_validate(entry["report"]))
        previous_items = (
            _product_outcomes(
                name, VerificationReport.model_validate(previous["report"])
            ).acceptance_items
            if previous
            else []
        )
        known = {
            item.criterion_id or criterion_key(name, item.requirement): item.model_dump(mode="json")
            for item in previous_items
        }
        declared = {
            item.id: item.requirement
            for value in state.get("checks", [])
            if value.get("name") == name
            for item in VerificationCheck.model_validate(value).outcome_requirements
        }
        # Only the native review stage can publish this recipient's authenticated source slots.
        declared.update(entry.get("assigned_sources", {}))
        items: dict[str, dict[str, Any]] = {}
        service_coverage = coverage_identities(
            {**value, "criterion_id": identity} for identity, value in known.items()
        )
        for item in report.acceptance_items:
            if (
                item.criterion_id in recheck
                and item.criterion_id in known
                and item.status == "blocked"
                and not item.process_ids
                and item.scenario is None
            ):
                # The gate created this placeholder. Revalidate the original observation below.
                continue
            value = item.model_dump(mode="json")
            identity = criterion_key(name, item.requirement)
            # A model-supplied identifier cannot delete or rename an existing obligation.
            if item.criterion_id in declared:
                identity = str(item.criterion_id)
                if item.requirement != declared[identity]:
                    value.update(
                        requirement=declared[identity],
                        status="failed" if item.status == "failed" else "blocked",
                        evidence="The returned criterion changed its frozen user requirement.",
                    )
            elif (
                item.criterion_id is None
                and item.coverage_id is not None
                and item.coverage_id in service_coverage
            ):
                identity = service_coverage[item.coverage_id]
                value["requirement"] = known[identity]["requirement"]
            elif item.criterion_id is not None and item.criterion_id in known:
                identity = item.criterion_id
                original = known[identity]
                if criterion_key(name, item.requirement) != criterion_key(
                    name, original["requirement"]
                ):
                    if (
                        original["status"] == "passed"
                        and item.status == "passed"
                        and callable(getattr(backend, "evidence_current", None))
                    ):
                        # Do not accept the rewritten claim or its weaker evidence.
                        # Revalidate the original outcome below, just as if this
                        # redundant replacement had been omitted from the follow-up.
                        continue
                    value = {
                        **original,
                        "status": "failed" if original["status"] == "failed" else "blocked",
                        "evidence": "The returned criterion changed its requirement; "
                        "original evidence is retained.",
                    }
                else:
                    value["requirement"] = original["requirement"]
            value["criterion_id"] = identity
            severity = {"passed": 0, "blocked": 1, "failed": 2}
            if (
                identity not in items
                or severity[value["status"]] > severity[items[identity]["status"]]
            ):
                items[identity] = value
        missing = known.keys() - items.keys()
        changed_scope = (
            changed_paths_and_parents(
                await backend.changed(previous["snapshot"], state["snapshot"])
            )
            if any(known[identity]["status"] == "passed" for identity in missing)
            else set()
        )
        validation: dict[tuple[str, ...], bool] = {}
        for identity in missing:
            value = dict(known[identity])
            value["criterion_id"] = identity
            if value["status"] == "passed":
                validate = getattr(backend, "evidence_current", None)
                receipt_ids = tuple(sorted(value["process_ids"]))
                if receipt_ids not in validation:
                    # A mixed failed report can contain passing outcomes. Validate this
                    # outcome's receipts without inheriting unrelated checks or their verdict.
                    item_entry = {
                        **previous,
                        "retained_item": True,
                        "report": {
                            **previous["report"],
                            "status": "passed",
                            "findings": [],
                            "affected_paths": [],
                            "dependency_paths": value["dependency_paths"],
                            "process_ids": list(receipt_ids),
                            "acceptance_items": [value],
                        },
                    }
                    validation[receipt_ids] = (
                        await validate(item_entry, state["snapshot"])
                        if callable(validate)
                        else True
                    )
                if (
                    not value["dependency_paths"]
                    or previous.get("verification_executor") == "main"
                    or previous.get("policy_strategy") != "goal"
                    or not changed_scope.isdisjoint(value["dependency_paths"])
                    or previous["snapshot"].get("capture_config_digest")
                    != state["snapshot"].get("capture_config_digest")
                    or not validation[receipt_ids]
                ):
                    value.update(
                        status="blocked",
                        evidence=(
                            "This retained requirement needs current evidence after input changes."
                        ),
                    )
                elif value.get("evidence_kind") == "inspection":
                    key = inspection_key(value["requirement"], value["evidence"])
                    if proof := previous.get("inspections", {}).get(key):
                        inspections[key] = proof
                    elif previous.get("assigned_sources"):
                        value.update(
                            status="blocked",
                            evidence="Reinspect the cited files at the current snapshot.",
                        )
            items[identity] = value
        if len(items) > 64:
            # Keep the frozen ledger rather than silently evicting required outcomes.
            items = {**known, **{key: value for key, value in items.items() if key in known}}
            report = report.model_copy(
                update={
                    "status": "blocked",
                    "summary": "The Goal requires an explicitly scoped acceptance plan.",
                }
            )
        values = list(items.values())
        failed = [item for item in values if item["status"] == "failed"]
        blocked = any(item["status"] == "blocked" for item in values)
        status = "failed" if failed else "blocked" if blocked else report.status
        updated = {
            **report.model_dump(mode="json"),
            "status": status,
            "findings": report.findings
            or [item["requirement"] + ": " + item["evidence"] for item in failed],
            "dependency_paths": sorted(
                set(report.dependency_paths).union(
                    *(set(item["dependency_paths"]) for item in values)
                )
            ),
            "process_ids": sorted(
                set(report.process_ids).union(*(set(item["process_ids"]) for item in values))
            ),
            "acceptance_items": values,
        }
        restored = any(items[key]["status"] != "blocked" for key in recheck & missing)
        if status != report.status or restored:
            # The raw worker report remains recorded, but its prose cannot speak for a
            # different authoritative verdict in the coordinator's delivery context.
            remaining = [item for item in values if item["status"] in {"failed", "blocked"}]
            updated["summary"] = (
                f"The independent Goal verdict is {status}. "
                f"{len(remaining)} retained requirements still lack a passing result. "
                + " ".join(f"{item['requirement']} ({item['status']})." for item in remaining[:2])
            ).rstrip()
            updated["user_answer"] = None
        reports[name] = {
            **entry,
            **({"inspections": inspections} if inspections else {}),
            "report": VerificationReport.model_validate(updated).model_dump(mode="json"),
        }
        ledger[name] = reports[name]
    return {"reports": reports, "goal_obligations": ledger}


def progress_update(state: dict[str, Any]) -> dict[str, Any]:
    failures = sorted(
        f"{name}:{item['criterion_id']}"
        for name, entry in state["reports"].items()
        if entry.get("required") is not False
        for item in entry["report"].get("acceptance_items", [])
        if item["status"] != "passed"
    )
    failures += sorted(
        f"{name}:unitemized"
        for name, entry in state["reports"].items()
        if entry.get("required") is not False
        if entry["report"]["status"] in {"failed", "blocked"}
        and not entry["report"].get("acceptance_items")
    )
    previous = state.get("goal_remaining")
    progressed = previous is not None and set(failures) < set(previous)
    stalled = 0 if previous is None or progressed else state.get("goal_stalled", 0) + 1
    return {
        "goal_remaining": failures,
        "goal_stalled": stalled,
        "goal_adjustment_used": False if progressed else state.get("goal_adjustment_used", False),
    }
