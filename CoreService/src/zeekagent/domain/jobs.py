"""Durable background jobs and the result types implemented by their handlers."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.providers import DiscoveredModel
from zeekagent.domain.resources import NonemptyString, Resource
from zeekagent.domain.runs import NonnegativeInt, Usage

JobKind = Literal["provider_test", "model_discovery"]
JobStatus = Literal[
    "queued", "running", "waiting_approval", "succeeded", "failed", "cancelled", "recovery_required"
]


class ProviderTestJobResult(StrictModel):
    kind: Literal["provider_test"] = "provider_test"
    provider_id: NonemptyString
    test_kind: Literal["chat", "embedding"]
    valid: bool
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)


class ModelDiscoveryJobResult(StrictModel):
    kind: Literal["model_discovery"] = "model_discovery"
    provider_id: NonemptyString
    models: list[DiscoveredModel] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)


JobResult = Annotated[ProviderTestJobResult | ModelDiscoveryJobResult, Field(discriminator="kind")]


class Job(Resource):
    kind: JobKind
    status: JobStatus = "queued"
    run_id: str | None = None
    attempts: NonnegativeInt = 0
    result: JobResult | None = None
    artifact_ids: list[str] = Field(default_factory=list)
    approval_ids: list[str] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)

    @model_validator(mode="after")
    def result_matches_job(self) -> Self:
        if self.status == "succeeded" and self.result is None:
            raise ValueError("A successful job requires a validated result.")
        if self.result is not None and self.kind != self.result.kind:
            raise ValueError("The result kind must match its job.")
        return self


class JobAccepted(StrictModel):
    job_id: NonemptyString
    status: Literal["queued", "running", "waiting_approval"]
    operation_id: str | None = None
    links: dict[str, str]
