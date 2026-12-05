"""Identify a coordinator's requested deliverable separately from scoped project actions."""

import re
from typing import Literal

from pydantic import Field

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_inquiries import (
    HyperProgressReportPreview,
    HyperReportReference,
    HyperReviewAdvice,
    ReportText,
)
from zeekagent.domain.hyper_source_text import prose_sentences
from zeekagent.domain.models import PositiveInt, StrictModel


class ProposedCitation(StrictModel):
    source_number: PositiveInt
    passage_number: PositiveInt


class ClaimSupport(StrictModel):
    claim_number: PositiveInt
    citations: list[ProposedCitation] = Field(min_length=1)


class SynthesisReview(StrictModel):
    supported: bool
    assessment: ReportText
    support: list[ClaimSupport] = Field(default_factory=list)
    issue: (
        Literal[
            "incorrect_fact",
            "missing_requirement",
            "citation_mismatch",
            "execution_scope",
            "unsupported_action",
        ]
        | None
    ) = None


class HyperSynthesisAdvice(HyperReviewAdvice):
    status: Literal["answered", "insufficient_evidence"]
    citations: list[ProposedCitation] = Field(min_length=1)


class SynthesisCitation(StrictModel):
    source: HyperReportReference
    quote: ReportText
    claim_numbers: list[PositiveInt] = Field(default_factory=list, exclude_if=lambda v: not v)


class HyperSettledWorkspace(StrictModel):
    task_id: str
    workspace_name: str
    status: Literal[
        "completed", "incomplete", "not_applicable", "failed", "cancelled", "unavailable"
    ]
    blocker: str | None = Field(default=None, exclude_if=lambda v: v is None)
    result: HyperProgressReportPreview | None = Field(default=None, exclude_if=lambda v: v is None)


class HyperSynthesis(StrictModel):
    requirements: list[str]
    status: Literal["awaiting_evidence", "reviewing", "blocked", "verified"]
    assessment_digest: str | None = Field(default=None, exclude_if=lambda v: v is None)
    reason: str | None = Field(default=None, exclude_if=lambda v: v is None)
    summary: str | None = Field(default=None, exclude_if=lambda v: v is None)
    next_steps: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    citations: list[SynthesisCitation] = Field(default_factory=list, exclude_if=lambda v: not v)
    workspace_assessments: list[HyperSettledWorkspace] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )


type NumberedReport = tuple[HyperReportReference, tuple[str, ...]]


def citation_passages(body: str) -> tuple[str, ...]:
    return tuple(
        part.strip()
        for part in re.split(r"\n+|(?<=[.!?])\s+|(?<=[\u3002\uff01\uff1f\uff1b])", body)
        if part.strip()
    )


def accept_conclusion(
    requirements: list[str],
    advice: HyperSynthesisAdvice,
    reports: list[NumberedReport],
) -> HyperSynthesis:
    if advice.status != "answered":
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The published findings do not support a decision.",
            409,
            details={"reason": "insufficient_synthesis_evidence"},
        )
    numbers = set(range(1, len(reports) + 1))
    if len(set(advice.source_numbers)) != len(advice.source_numbers) or max(
        advice.source_numbers
    ) > len(reports):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "The analysis cited an unknown or duplicate report.",
            422,
            details={"reason": "invalid_report_citation"},
        )
    if (
        set(advice.source_numbers) != numbers
        or {c.source_number for c in advice.citations} != numbers
    ):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "Cite each participating result.",
            422,
            details={"reason": "missing_decision_source"},
        )
    citations = []
    for citation in advice.citations:
        ref, passages = reports[citation.source_number - 1]
        if ref.kind != "result" or citation.passage_number > len(passages):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "A cited passage is absent from its published result.",
                422,
                details={"reason": "invalid_synthesis_citation"},
            )
        citations.append(SynthesisCitation(source=ref, quote=passages[citation.passage_number - 1]))
    return HyperSynthesis(
        requirements=requirements,
        status="verified",
        summary=advice.summary,
        next_steps=advice.next_steps,
        citations=citations,
    )


def reviewed_conclusion(
    requirements: list[str],
    draft: HyperSynthesisAdvice,
    reports: list[NumberedReport],
    support: list[ClaimSupport],
) -> HyperSynthesis:
    claims = set(range(1, len(draft.next_steps) + 2))
    if {entry.claim_number for entry in support} != claims:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "Every statement needs supporting passages.",
            422,
            details={"reason": "synthesis_claim_bindings_incomplete"},
        )
    by_passage: dict[tuple[int, int], set[int]] = {}
    for entry in support:
        for citation in entry.citations:
            key = citation.source_number, citation.passage_number
            by_passage.setdefault(key, set()).add(entry.claim_number)
    positions = sorted(by_passage)
    citations = [
        ProposedCitation(source_number=source, passage_number=passage)
        for source, passage in positions
    ]
    signed = accept_conclusion(
        requirements, draft.model_copy(update={"citations": citations}), reports
    )
    for result, position in zip(signed.citations, positions, strict=True):
        result.claim_numbers = sorted(by_passage[position])
    return signed


_ADDRESSED = re.compile(
    r'(?:^(?:[-*\d.)]+\s*)?(?:in|inside|for|at|workspace)\s+["\x60\u201c]?[\w/\\]'
    r'|^(?:[-*\d.)]+\s*)?(?:\u8bf7\u5728|\u5728|\u8ba9|\u5de5\u4f5c\u533a)\s*["\u201c\x60]|^@[\w-])',
    re.I,
)
_DECISION = re.compile(
    r"\b(?:go[/ -]no[- ]go|recommendation|consolidated (?:report|assessment)|combined report|"
    r"release decision|overall (?:decision|verdict)|"
    r"synthesize (?:the |all )?(?:results|findings))\b"
    r"|(?:\u7ed9\u51fa|\u5f62\u6210|\u63d0\u51fa|\u6c47\u603b|\u7efc\u5408|\u7ed9.{1,14}\u4e00\u4efd).{0,75}(?:\u5efa\u8bae|\u7ed3\u8bba|\u51b3\u7b56|\u9a8c\u6536\u62a5\u544a|\u4ea4\u73ed\u62a5\u544a|\u7efc\u5408\u62a5\u544a)",
    re.I,
)
_REQUEST = re.compile(
    r"^(?:please\s+)?(?:give|provide|prepare|recommend|synthesi[sz]e|consolidate|combine|"
    r"summarize|coordinate|organize|make|produce|based on|using the findings)\b"
    r"|^(?:[^:\uff1a\uff0c,]{1,32}[:\uff1a]\s*)?(?:\u8bf7)?(?:\u73b0\u5728\u6d3e\u5de5|\u534f\u8c03|\u7ec4\u7ec7|\u5b9e\u9645\u6d3e\u5de5|\u6c47\u603b|\u7efc\u5408|"
    r"\u7ed9|\u4e3a|\u6839\u636e|\u57fa\u4e8e|\u7ed3\u5408|\u5f62\u6210|\u63d0\u51fa|\u6700\u540e|\u6700\u7ec8)",
    re.I,
)
_FRAME = re.compile(
    r"(?:please\s+)?(?:coordinate|organize|dispatch|assign) (?:the |this |a |an )?[\w -]{1,90}"
    r"(?:audit|review|work|tasks?)"
    r"|[^\u3002\uff1b;\uff0c,]{0,42}(?:\u7ec4\u7ec7|\u534f\u8c03)(?:\u4e00\u6b21|\u672c\u6b21)?\u8de8\u5de5\u4f5c\u533a[^\u3002\uff1b;\uff0c,]{0,30}(?:\u8bc4\u5ba1|\u6838\u5bf9|\u5ba1\u8ba1)"
    r"|(?:\u5728\u5404\u81ea\u5de5\u4f5c\u533a|\u8ba9(?:\u4ee5\u4e0b)?[\w]{0,5}\u5de5\u4f5c\u533a\u5206\u522b)"
    r"(?:\u5b8c\u6210(?:\u4e0b\u5217|\u4ee5\u4e0b|\u5404\u81ea\u7684)(?:\u6838\u5bf9|\u5ba1\u8ba1|\u68c0\u67e5)(?:\u5e76(?:\u6b63\u5f0f)?\u9a8c\u6536)?|"
    r"\u8bfb\u53d6(?:\u81ea\u5df1\u7684|\u5404\u81ea\u7684)?(?:\u539f\u59cb)?\u6750\u6599(?:[\uff0c,]\u62a5\u544a(?:\u5217\u51fa|\u6ce8\u660e)"
    r"(?:\u53d1\u73b0|\u6570\u5b57|\u6587\u4ef6\u4f9d\u636e|\u6765\u6e90|\u7ed3\u8bba|\u98ce\u9669|\u8bc1\u636e|[\u3001\u53ca\u548c])+)?)",
    re.I,
)
_PROJECT_ACTION = re.compile(
    r'["\x60\u201c]|[\w-]+\.[a-z]{1,9}\b|'
    r"\b(?:run|execute|deploy|modify|create|edit|delete|write to|save to|implement|"
    r"repair|launch|upload|install|and (?:verify|test|audit|check|compare|inspect))\b"
    r"|\u5199\u5165|\u6539\u52a8|\u4fee\u6539|\u6267\u884c\u547d\u4ee4|\u542f\u52a8|\u4fee\u590d|\u5220\u9664|\u65b0\u5efa|\u4fdd\u5b58\u5230|\u5b9e\u9645\u6062\u590d|\u90e8\u7f72\u5230|\u5e76(?:\u6838\u5bf9|\u68c0\u67e5|\u9a8c\u8bc1|\u8fd0\u884c)",
    re.I,
)


def synthesis_passages(text: str) -> list[tuple[int, int, str]]:
    """Only unaddressed coordination clauses alongside actual workspace instructions qualify."""
    if not _DECISION.search(text):
        return []
    sentences = list(prose_sentences(text))
    if not any(_ADDRESSED.match(text[left:stop].strip()) for left, stop, _ in sentences):
        return []
    result = []
    for left, stop, end in sentences:
        sentence = text[left:stop].strip()
        if not sentence or _ADDRESSED.match(sentence) or _PROJECT_ACTION.search(sentence):
            continue
        if text[stop:end] in ("?", "\uff1f"):
            continue
        if _REQUEST.match(sentence) and _DECISION.search(sentence):
            result.append((left, end, text[left:end].strip()))
        elif _FRAME.fullmatch(sentence):
            result.append((left, end, ""))
    return result if any(value for _, _, value in result) else []


def readonly_synthesis(requirements: list[str]) -> bool:
    return any(
        re.search(r"\bread[- ]only\b|\u53ea\u8bfb", request, re.I) for request in requirements
    )
