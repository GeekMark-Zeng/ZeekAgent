"""Offline database maintenance reports and crash recovery journals."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from zeekagent.domain.models import StrictModel
from zeekagent.domain.operations import Digest


class BackupManifest(StrictModel):
    schema_version: Literal["zeek.backup/1"]
    created_at: datetime
    application_revision: str
    database_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    data_directory: str


class ConfigurationWriteReview(StrictModel):
    id: str
    path: str
    base_digest: Digest | Literal["missing"]
    target_digest: Digest | Literal["missing"]


class RestoreReport(StrictModel):
    restore_id: str = Field(pattern=r"^restore_[a-f0-9]{32}$")
    created_at: datetime
    data_directory: str
    backup_directory: str
    backup_sha256: str
    source_revision: str
    restored_revision: str
    rescue_directory: str
    event_epoch: str
    held_run_ids: list[str]
    held_job_ids: list[str]
    held_objective_ids: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    coordination_review_digest: Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    unknown_operation_ids: list[str]
    reopened_approval_ids: list[str]
    revoked_grants: int
    blocked_configuration_writes: list[ConfigurationWriteReview]
    database_only: Literal[True] = True


class RestoreEnvelope(StrictModel):
    schema_version: Literal["zeek.restore/1"] = "zeek.restore/1"
    state: Literal["awaiting_review", "activated"] = "awaiting_review"
    report: RestoreReport
    review_digest: Digest
    activated_at: datetime | None = None


class RescuedFile(StrictModel):
    name: Literal["zeek.db", "zeek.db-wal", "zeek.db-shm"]
    digest: Digest


class RestoreJournal(StrictModel):
    schema_version: Literal["zeek.restore-journal/1"] = "zeek.restore-journal/1"
    restore_id: str = Field(pattern=r"^restore_[a-f0-9]{32}$")
    data_directory: str
    staged_digest: Digest
    previous_files: list[RescuedFile]
