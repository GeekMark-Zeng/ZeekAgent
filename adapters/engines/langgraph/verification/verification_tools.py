"""Record a main-agent proposal in its existing native tool message and checkpoint."""

import json
import re
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import SystemMessage, ToolMessage
from langchain_core.tools import BaseTool

from zeekagent.adapters.engines.langgraph.agent.internal.planning.steering_tasks import (
    acceptance_revision,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.tool_observations import (
    observed_calls,
)
from zeekagent.adapters.engines.langgraph.verification.primary_verification import (
    precheck_primary_receipts,
)
from zeekagent.adapters.engines.langgraph.verification.source_citations import (
    CitedFinding,
    SourceObservation,
    SourceReview,
    cited_submission,
    source_input,
    source_only,
)
from zeekagent.adapters.engines.langgraph.verification.verification_sources import assigned_sources
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.pipeline import PipelineSettings
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.verification_routes import VerificationSubmission
from zeekagent.verification.regression_coverage import is_test_source
from zeekagent.verification.verification_context import primary_report_owner
from zeekagent.verification.verification_routes import (
    PROSE_SUFFIXES,
    sensitive_path,
)

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )
    from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall


def verification_ready(
    messages: list[Any], owner: dict[str, Any] | None = None, *, scoped_inspection: bool = False
) -> bool:
    """Keep the report schema out of implementation calls until relevant evidence exists."""
    ready = False
    unverified_runtime = False
    for name, arguments, message in observed_calls(messages, owner):
        if message.status != "success":
            continue
        if name == "submit_verification":
            ready = False
        elif name == "read_file" and scoped_inspection and not unverified_runtime:
            try:
                value = json.loads(message.text)
            except ValueError:
                continue
            if (
                isinstance(value, dict)
                and arguments.get("path")
                and value.get("path") == arguments["path"]
                and isinstance(value.get("digest"), str)
                and re.fullmatch(r"sha256:[a-f0-9]{64}", value["digest"])
            ):
                ready = True
        elif name in {"write_file", "edit_file", "delete_file", "delete_directory"}:
            path = arguments.get("path", "")
            prose = name in {"write_file", "edit_file"} and (
                PurePosixPath(path).suffix.lower() in PROSE_SUFFIXES
            )
            unverified_runtime = unverified_runtime or not prose
            ready = prose and not unverified_runtime
        elif name in {"run_validation", "run_browser"}:
            try:
                result = json.loads(message.text)
            except ValueError:
                continue
            ready = (
                isinstance(result, dict)
                and result.get("exit_code") == 0
                and (result.get("termination_reason") == "completed")
            )
            if ready:
                unverified_runtime = False
    return ready


def _primary_request(request: ModelRequest[Any], source: "FileToolMiddleware") -> ModelRequest[Any]:
    from zeekagent.adapters.engines.langgraph.verification.evidence_index import (
        EvidenceIndex,
        allow_assertion_ids,
    )

    if not EvidenceIndex().with_results(request.messages, source.observer.invocation_id).references:
        return request
    # Legacy and inspection-only calls have no issued selectors. Keep their original schema
    # without requiring a configuration snapshot in the evidence-free path.
    policy = source.configuration.harness
    if not policy or not policy.enables("automatic_evidence_binding"):
        return request
    schema = VerificationSubmission.model_json_schema()
    allow_assertion_ids(schema)
    return request.override(
        tools=[
            tool.model_copy(update={"args_schema": schema})
            if isinstance(tool, BaseTool) and tool.name == "submit_verification"
            else tool
            for tool in request.tools
        ]
    )


async def advertise_verification_tools(
    request: ModelRequest[Any], source: "FileToolMiddleware"
) -> ModelRequest[Any]:
    owner = {
        "run_id": source.run.id,
        "generation": source.run.generation,
        "invocation_id": source.observer.invocation_id,
    }
    if not any(
        isinstance(tool, BaseTool) and tool.name == "submit_verification" for tool in request.tools
    ):
        return request
    messages = list(request.messages)
    report_owner = primary_report_owner()
    independent = report_owner == "independent" or (
        report_owner is None
        and known_independent_review(request.state.get("intent"), messages, owner)
    )
    intent = request.state.get("intent")
    limit = source.run.execution_limit
    scoped = bool(limit and limit.source_passages_verified)
    inspection_requested = (
        isinstance(intent, dict)
        and intent.get("needs_verification") is True
        and intent.get("intent") == "question"
    )
    if report_owner != "collection" and not independent:
        ready = verification_ready(
            messages, owner, scoped_inspection=scoped and inspection_requested
        )
        if ready and (not scoped or not limit or limit.permission_level != "workspace_readonly"):
            # The general report is already available. Only a read-only assignment can narrow it.
            return _primary_request(request, source)
        read_ready = (
            not ready
            and scoped
            and not inspection_requested
            and verification_ready(messages, owner, scoped_inspection=True)
        )
        assignments = await assigned_sources(source) if scoped and (ready or read_ready) else []
        if ready or (read_ready and assignments):
            if (
                not limit
                or limit.permission_level != "workspace_readonly"
                or not source_only(assignments)
            ):
                return _primary_request(request, source)
            description = (
                "Submit grounded observations for the assigned source review. Cite exact text "
                "from read_file for each finding. The service computes the lines and binds "
                "the original requirement. Cover all assigned outcomes."
            )
            if len(assignments) > 1:
                description += "\n" + "\n".join(f"{s.criterion_id} {s.label}" for s in assignments)
            return request.override(
                tools=[
                    tool.model_copy(
                        update={
                            "args_schema": CitedFinding if len(assignments) == 1 else SourceReview,
                            "description": description,
                        }
                    )
                    if isinstance(tool, BaseTool) and tool.name == "submit_verification"
                    else tool
                    for tool in request.tools
                ]
            )
    updated = request.override(
        tools=[
            tool
            for tool in request.tools
            if not isinstance(tool, BaseTool) or tool.name != "submit_verification"
        ]
    )
    if not independent:
        return updated
    system = request.system_message
    return updated.override(
        system_message=SystemMessage(
            content=[
                *([dict(block) for block in system.content_blocks] if system else []),
                {
                    "type": "text",
                    "text": "Independent verification is already required by recorded task or "
                    "file evidence. Finish the implementation and relevant checks, then give a "
                    "natural progress handoff; the service schedules review. Reuse successful "
                    "current receipts. Do not produce a redundant primary report or claim final "
                    "delivery. You may still redesign the solution.",
                },
            ],
            additional_kwargs=dict(system.additional_kwargs) if system else {},
        )
    )


def known_independent_review(intent: Any, messages: list[Any], owner: dict[str, Any]) -> bool:
    """Use positive service observations; the final snapshot-based gate remains authoritative."""
    if isinstance(intent, dict) and (
        intent.get("independent_verification") is True or intent.get("verification_risks")
    ):
        return True
    for name, arguments, message in observed_calls(messages, owner):
        if message.status != "success" or name not in {
            "write_file",
            "edit_file",
            "delete_file",
            "delete_directory",
        }:
            continue
        path = arguments.get("path")
        if not isinstance(path, str):
            continue
        if sensitive_path(path) or name in {"delete_file", "delete_directory"}:
            return True
        if is_test_source(path):
            try:
                receipt = json.loads(message.text)
            except ValueError:
                continue
            if isinstance(receipt, dict) and receipt.get("before_file_artifact_id"):
                return True
    return False


def register_verification_tools(tools: "FileToolMiddleware") -> None:
    settings = PipelineSettings.model_validate(tools.configuration.pipeline)
    if (
        tools.configuration.task_binding is not None
        or not settings.enabled
        or not settings.verification.enabled
        or not settings.verification.automatic
        or settings.verification.checks
    ):
        return

    async def submit(call: "FileMutationCall", arguments: dict[str, Any]) -> ToolMessage:
        report_owner = primary_report_owner()
        if report_owner == "independent":
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "The scheduled independent review owns the report for this repair. Return the "
                "current receipts, observations and any unresolved defects for that review.",
                422,
            )
        if report_owner == "collection":
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "The read-only collection stage owns the main report. Return the current "
                "receipt IDs, observations and any unresolved defects after targeted repairs.",
                422,
            )
        form = source_input(arguments)
        review = None
        if form is SourceReview:
            review = SourceReview.model_validate(arguments)
        elif form is CitedFinding:
            finding = CitedFinding.model_validate(arguments)
            review = SourceReview(observations=[SourceObservation(**finding.model_dump())])
        request = None if review else VerificationSubmission.model_validate(arguments)
        snapshot = await PipelineSnapshots(tools).capture()
        if snapshot is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Stable verification inputs are unavailable. Settle active or unknown operations; "
                "do not repeat completed work. No delivery authority was issued.",
                409,
            )
        if review:
            request = await cited_submission(tools, review, snapshot)
        assert request is not None
        await precheck_primary_receipts(tools, request, snapshot)
        envelope = {
            "run_id": tools.run.id,
            "generation": tools.run.generation,
            "config_digest": tools.run.config_digest,
            "invocation_id": tools.observer.invocation_id,
            "acceptance_revision": await acceptance_revision(tools),
            "snapshot": snapshot,
            "submission": request.model_dump(mode="json"),
            **({"source_citations_verified": True} if review else {}),
        }
        return ToolMessage(
            name="submit_verification",
            tool_call_id=call.tool_call_id,
            content=canonical_json(
                {
                    "status": "recorded",
                    "delivery_allowed": False,
                    "next": "For a bounded result with complete evidence, draft the concise final "
                    "answer now. The workflow rechecks inputs, receipts and review requirements "
                    "before publishing it. Otherwise hand off the exact remaining review scope. "
                    "Do not rerun successful unchanged checks or claim missing evidence passed.",
                }
            ),
            additional_kwargs={"zeek_verification_submission": envelope},
        )

    tools.catalog.register(
        handler=submit,
        name="submit_verification",
        args_schema=VerificationSubmission,
        description="Submit primary-agent outcome evidence for a bounded acceptance unit. "
        "This tool is only for documentation, presentation or localized changes with all "
        "required current outcomes verified; cite successful run_validation/run_browser "
        "receipts for behavior. For an assigned read-only source review, bind each original "
        "requirement to the file content you actually read. Use evidence_kind=inspection, "
        "include the read paths and cite the relevant passages. Source-only evidence does "
        "not need process receipts; do not run commands merely to populate process_ids. "
        "Any supplied receipt must still be relevant and valid for these inputs. "
        "Rendered UI needs a passing browser assertion "
        "and screenshot in the cited receipt. Judge uncertainty against the requested scope; "
        "unchanged, unrequested platform limits are coverage notes, not new blockers. "
        "For new features, design changes, sensitive behavior, "
        "explicit independent review or uncertain coverage, return a natural handoff instead: "
        "the service already schedules independent review without this reporting call. "
        "This records data, never grants delivery or execution authority. "
        "Do not batch with file mutations or the checks whose receipts it cites; "
        "wait for their actual results first.",
    )
