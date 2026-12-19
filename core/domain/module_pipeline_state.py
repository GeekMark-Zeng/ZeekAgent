"""Durable delivery, verification, and repair progress for one development task."""

from typing import Annotated, Any, Literal, Self

from pydantic import Field, StringConstraints, field_validator, model_validator

from zeekagent.domain.models import StrictModel
from zeekagent.domain.module_pipeline import ModulePipelinePlan, PlanId
from zeekagent.domain.verification import VerificationReport

StateId = Annotated[str, StringConstraints(min_length=1, max_length=512)]
Version = Annotated[int, Field(strict=True, ge=1)]
Snapshot = dict[str, Any]
VersionMap = Annotated[dict[PlanId, Version], Field(max_length=64)]


class ModuleDelivery(StrictModel):
    module_id: PlanId
    version: Version
    snapshot: Snapshot
    dependency_versions: VersionMap = Field(default_factory=dict)
    status: Literal["delivered", "accepted", "stale"] = "delivered"
    summary: Annotated[str, StringConstraints(min_length=1, max_length=32768)]
    publication_key: StateId
    owner_epoch: Annotated[int, Field(strict=True, ge=0)] | None = None


class ModuleCheckRecord(StrictModel):
    scope_id: PlanId
    fingerprint: StateId
    snapshot: Snapshot
    module_versions: VersionMap
    status: Literal["queued", "passed", "failed", "blocked", "stale"] = "queued"
    task_id: StateId | None = None
    observed_task_revision: Annotated[int, Field(strict=True, ge=0)] = 0
    run_id: StateId
    report: VerificationReport | None = None
    receipts: Annotated[list[dict[str, Any]], Field(max_length=256)] = Field(default_factory=list)
    attempts: Annotated[int, Field(strict=True, ge=0)] = 0
    recovery_context_digest: StateId | None = None
    retained_process_ids: Annotated[list[StateId], Field(max_length=256)] = Field(
        default_factory=list
    )
    policy_blocked: bool = Field(default=False, exclude_if=lambda value: not value)


class ModuleRepairBatch(StrictModel):
    id: StateId
    module_ids: Annotated[list[PlanId], Field(min_length=1, max_length=64)]
    scope_ids: Annotated[list[PlanId], Field(min_length=1, max_length=128)]
    feedback: Annotated[str, StringConstraints(min_length=1, max_length=32768)]
    dispatched: Annotated[list[StateId], Field(max_length=64)] = Field(default_factory=list)
    fingerprint: StateId
    issue_fingerprint: StateId | None = None
    remaining_criteria: Annotated[list[StateId], Field(max_length=8192)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    strategy_adjustment: bool = Field(default=False, exclude_if=lambda value: not value)
    check_fingerprints: Annotated[dict[PlanId, StateId], Field(max_length=128)] = Field(
        default_factory=dict
    )

    @field_validator("module_ids", "scope_ids", "dispatched")
    @classmethod
    def unique_references(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("Repair references must be unique.")
        return values


class ModulePipelineState(StrictModel):
    plan: ModulePipelinePlan
    revision: Version = 1
    baseline_snapshot: Snapshot
    owners: Annotated[dict[PlanId, StateId], Field(max_length=64)] = Field(default_factory=dict)
    deliveries: Annotated[dict[PlanId, ModuleDelivery], Field(max_length=64)] = Field(
        default_factory=dict
    )
    publication_receipts: Annotated[dict[StateId, ModuleDelivery], Field(max_length=1024)] = Field(
        default_factory=dict
    )
    checks: Annotated[dict[PlanId, ModuleCheckRecord], Field(max_length=128)] = Field(
        default_factory=dict
    )
    repair_limit: Annotated[int, Field(strict=True, ge=0, le=3)] | None = 3
    repair_batches: list[ModuleRepairBatch] = Field(default_factory=list)
    repair_requests: Annotated[dict[StateId, StateId], Field(max_length=1024)] = Field(
        default_factory=dict
    )

    @model_validator(mode="after")
    def coherent_progress(self) -> Self:
        modules = {module.id: module for module in self.plan.modules}
        scopes = {scope.id for scope in self.plan.scopes}
        owner_keys = {module.owner_key for module in self.plan.modules}
        if self.owners.keys() - owner_keys:
            raise ValueError("Pipeline owners must reference the approved owner keys.")
        for key, delivery in self.deliveries.items():
            if key != delivery.module_id or key not in modules:
                raise ValueError("Deliveries must be keyed by their approved module ID.")
            if delivery.dependency_versions.keys() - modules.keys():
                raise ValueError("Delivery versions reference unknown module dependencies.")
        for receipt in self.publication_receipts.values():
            if (
                receipt.module_id not in modules
                or receipt.dependency_versions.keys() - modules.keys()
            ):
                raise ValueError("Publication receipts must reference approved modules.")
        for key, check in self.checks.items():
            if key != check.scope_id or key not in scopes:
                raise ValueError("Checks must be keyed by their approved scope ID.")
            if check.module_versions.keys() - modules.keys():
                raise ValueError("Check versions reference unknown modules.")
        if self.repair_limit is not None and len(self.repair_batches) > self.repair_limit:
            raise ValueError("Repair batches cannot exceed the development repair budget.")
        if len({batch.id for batch in self.repair_batches}) != len(self.repair_batches):
            raise ValueError("Repair batch IDs must be unique.")
        if set(self.repair_requests.values()) - {batch.id for batch in self.repair_batches}:
            raise ValueError("Repair request receipts must reference recorded repair batches.")
        for batch in self.repair_batches:
            if set(batch.module_ids) - modules.keys() or set(batch.scope_ids) - scopes:
                raise ValueError("Repair batches must reference approved modules and scopes.")
            if batch.check_fingerprints.keys() - set(batch.scope_ids):
                raise ValueError("Repair fingerprints must reference the batch check scopes.")
        return self
