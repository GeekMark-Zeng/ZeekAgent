"""Versioned inputs and observations of an actual cross-workspace browser execution."""

from typing import Annotated, Literal

from pydantic import Field

from zeekagent.domain.file_snapshots import Digest
from zeekagent.domain.models import PositiveInt, StrictModel


class HyperSourceVersion(StrictModel):
    handoff_id: str
    producer_task_id: str
    publication_id: str
    publication_version: PositiveInt
    digest: Digest
    path: str


class HyperServiceVersion(HyperSourceVersion):
    receipt_id: str
    upstream: list[HyperSourceVersion] = Field(default_factory=list, exclude_if=lambda v: not v)


class HyperServiceExchange(StrictModel):
    sequence: PositiveInt
    method: Literal["GET", "POST", "PUT", "PATCH"]
    path_digest: Digest
    request_digest: Digest
    response_digest: Digest
    status: Annotated[int, Field(strict=True, ge=200, le=599)]
    started_step: Annotated[int, Field(strict=True, ge=0)]
    settled_step: Annotated[int, Field(strict=True, ge=0)]


class HyperJointCheck(StrictModel):
    value_confirmed: bool = False
    resource_confirmed: bool = False
    requirement: str
    browser_step: Annotated[int, Field(strict=True, ge=0)]
    status: Literal["passed", "failed"]
    write: HyperServiceExchange
    read: HyperServiceExchange


class HyperBrowserObservation(StrictModel):
    source: HyperServiceVersion
    service_entry: str
    page_digest: Digest | None
    mount: str
    checks: list[HyperJointCheck]


class HyperJointAttempt(StrictModel):
    run_id: str
    generation: PositiveInt
    process_id: str
    operation_id: str
    snapshot_id: str
    snapshot_digest: Digest
    report_artifact_id: str
    page_digest: Digest
    source: HyperServiceVersion
    check: HyperJointCheck


class HyperJointAttemptPage(StrictModel):
    items: list[HyperJointAttempt]
    next_cursor: str | None = None
