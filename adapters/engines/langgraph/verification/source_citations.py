"""Resolve quoted source evidence against immutable pages seen by the reporting invocation."""

import asyncio
import json
import re
from collections import defaultdict
from collections.abc import Iterable
from typing import TYPE_CHECKING, Annotated, Any

from langchain.agents.middleware.types import ToolCallRequest
from pydantic import Field

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification.verification_audits import (
    requires_audit_execution,
)
from zeekagent.adapters.engines.langgraph.verification.verification_sources import assigned_sources
from zeekagent.adapters.engines.runtime.verification.review_sources import visible_tool_messages
from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import StrictModel
from zeekagent.domain.verification import AcceptanceEvidence, VerificationReport
from zeekagent.domain.verification_routes import VerificationSubmission

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


class SourceQuote(StrictModel):
    path: Annotated[str, Field(min_length=1, max_length=4096)]
    quote: Annotated[str, Field(min_length=1, max_length=1024)] = Field(
        description="A distinctive verbatim excerpt from read_file, without line numbers."
    )
    start_line: Annotated[int, Field(ge=1, strict=True)] | None = Field(
        default=None, description="Only needed to distinguish repeated identical excerpts."
    )


class CitedFinding(StrictModel):
    finding: Annotated[str, Field(min_length=1, max_length=2048)] = Field(
        description="Explain the result in the user's language. Put source locations in citations."
    )
    citations: Annotated[list[SourceQuote], Field(min_length=1, max_length=64)]


class SourceObservation(CitedFinding):
    criterion_id: str | None = Field(
        default=None, description="Omit for a single assigned outcome."
    )


class SourceReview(StrictModel):
    observations: Annotated[list[SourceObservation], Field(min_length=1, max_length=64)]


def invalid(message: str) -> ServiceError:
    return ServiceError(ErrorCode.INVALID_REQUEST, message, 422)


def source_input(arguments: dict[str, Any]) -> type[SourceReview] | type[CitedFinding] | None:
    if "observations" in arguments:
        return SourceReview
    return CitedFinding if "finding" in arguments or "citations" in arguments else None


def source_tool_request(request: ToolCallRequest) -> ToolCallRequest:
    schema = source_input(request.tool_call["args"])
    if schema and request.tool is not None:
        return request.override(tool=request.tool.model_copy(update={"args_schema": schema}))
    return request


def source_only(sources: list[AssignedOutcome]) -> bool:
    return bool(sources) and not any(requires_audit_execution(s.text) for s in sources)


def observed_lines(
    pages: Iterable[dict[str, Any]], digests: dict[str, str]
) -> dict[str, dict[int, str]]:
    lines: dict[str, dict[int, str]] = defaultdict(dict)
    for page in pages:
        path, text, start = page.get("path"), page.get("text"), page.get("start_line")
        if (
            isinstance(path, str)
            and path in digests
            and digests[path] == page.get("digest")
            and isinstance(text, str)
            and type(start) is int
            and start > 0
        ):
            lines[path].update(enumerate(text.splitlines(), start))
    return lines


def locate(reference: SourceQuote, lines: dict[int, str]) -> str:
    excerpt = reference.quote.strip("\r\n")
    pieces = excerpt.splitlines()
    if not excerpt.strip() or not pieces:
        raise invalid("Use a nonempty verbatim quote from an observed source page.")
    positions = []
    for start, line in lines.items():
        if reference.start_line is not None and start != reference.start_line:
            continue
        if pieces[0] not in line:
            continue
        if len(pieces) > 1 and not (
            line.endswith(pieces[0])
            and all(
                lines.get(start + offset) == part for offset, part in enumerate(pieces[1:-1], 1)
            )
            and (last := lines.get(start + len(pieces) - 1)) is not None
            and last.startswith(pieces[-1])
        ):
            continue
        positions.append(start)
        if len(positions) > 1:
            raise invalid(
                f"Ambiguous quote in {reference.path}. Supply a longer quote or its start_line."
            )
    if not positions:
        raise invalid(
            f"No matching quote on the observed current pages of {reference.path}. "
            "Use the exact text, or read the missing page before submitting."
        )
    start = positions[0]
    span = str(start) if len(pieces) == 1 else f"{start}-{start + len(pieces) - 1}"
    return f"{reference.path}:{span}  {excerpt}"


_WRITTEN_LOCATION = re.compile(
    r"(?:[\w.-]+\.\w+[`'\"]?\s*[:#]\s*L?\d|\blines?\s+\d|\u7b2c\s*\d+[\s,\-\u2013\u81f3\d]*\u884c)",
    re.I,
)


async def cited_submission(
    tools: "FileToolMiddleware", review: SourceReview, snapshot: dict[str, Any]
) -> VerificationSubmission:
    limit = tools.run.execution_limit
    sources = await assigned_sources(tools)
    if (
        not limit
        or limit.permission_level != "workspace_readonly"
        or not source_only(sources)
        or tools.mutations is None
    ):
        raise invalid("Source-only submission requires a managed read-only inspection assignment.")
    by_id = {s.criterion_id: s for s in sources}
    paths = {ref.path for obs in review.observations for ref in obs.citations}
    store = tools.mutations.writes.store
    manifest_ref = await PipelineSnapshots(tools).manifest_reference(snapshot)
    manifest = await asyncio.to_thread(store.read_manifest, manifest_ref)
    digests = {entry.path: entry.digest for entry in manifest.files if entry.path in paths}
    messages = await visible_tool_messages(
        tools.journal.database, tools.run.session_id, tools.observer.invocation_id, {"read_file"}
    )
    pages = []
    for message in messages:
        for block in message.content_blocks:
            if (
                block.type == "tool_result"
                and block.tool_name == "read_file"
                and block.text
                and isinstance(block.data, dict)
                and block.data.get("status") == "success"
            ):
                try:
                    page = json.loads(block.text)
                except ValueError:
                    continue
                if isinstance(page, dict):
                    pages.append(page)
    lines = observed_lines(pages, digests)
    items = []
    sections = []
    for obs in review.observations:
        source = (
            sources[0]
            if len(sources) == 1 and obs.criterion_id is None
            else by_id.get(obs.criterion_id or "")
        )
        if source is None:
            raise invalid("Select the assigned criterion_id for this observation.")
        if not obs.finding.strip() or _WRITTEN_LOCATION.search(obs.finding):
            raise invalid(
                "Omit handwritten line numbers from the finding. The service locates each quote."
            )
        finding = obs.finding.strip()
        citations = [(ref.path, locate(ref, lines.get(ref.path, {}))) for ref in obs.citations]
        sections.append("\n".join([finding, *(citation for _, citation in citations)]))
        # Keep every reference, even when one finding spans multiple bounded evidence rows.
        group: list[tuple[str, str]] = []
        size = len(finding)
        for path, citation in citations:
            if len(finding) + len(citation) + 1 > 4096:
                raise invalid("Use a shorter verbatim excerpt for this finding.")
            if group and size + len(citation) + 1 > 4096:
                items.append(evidence_row(source, finding, group))
                group, size = [], len(finding)
            group.append((path, citation))
            size += len(citation) + 1
        items.append(evidence_row(source, finding, group))
    summary = "\n\n".join(sections)
    return VerificationSubmission(
        executor="main",
        change_scope="localized",
        reason="Scoped source inspection.",
        report=VerificationReport(
            status="passed",
            summary=summary,
            findings=[],
            affected_paths=[],
            dependency_paths=sorted(paths),
            process_ids=[],
            acceptance_items=items,
        ),
    )


def evidence_row(
    source: AssignedOutcome, finding: str, citations: list[tuple[str, str]]
) -> AcceptanceEvidence:
    return AcceptanceEvidence(
        criterion_id=source.criterion_id,
        requirement=source.label,
        status="passed",
        evidence_kind="inspection",
        evidence="\n".join([finding, *(text for _, text in citations)]),
        dependency_paths=list(dict.fromkeys(path for path, _ in citations)),
    )
