"""Generate explicit previews with native summary construction and bounded structured calls."""

from collections.abc import AsyncIterator, Awaitable, Callable

from langchain_core.messages import AnyMessage, BaseMessage, HumanMessage

from zeekagent.application.large_compression_capture import selected_fragments
from zeekagent.domain.context_compression import ConversationSummary
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.manual_compression import CompressionCapture
from zeekagent.domain.model_budgets import OutputBudgetPolicy
from zeekagent.domain.runs import Usage
from zeekagent.persistence.transactions import Database
from zeekagent.runtime.job_models import StructuredJobModel
from zeekagent.runtime.native_summary import NativeSummary, summarize_prefix
from zeekagent.runtime.summary_capacity import SUMMARY_INSTRUCTIONS, summary_input_capacity
from zeekagent.runtime.summary_chunks import SummaryChunk, summary_chunks


async def generate_summary(
    model: StructuredJobModel, frozen: CompressionCapture, database: Database | None = None
) -> tuple[NativeSummary, Usage]:
    primary = frozen.configuration.summary_binding or frozen.configuration.model_binding
    assert primary is not None
    fallback = (
        frozen.configuration.summary_fallback_bindings
        if frozen.configuration.summary_binding
        else frozen.configuration.fallback_bindings
    )
    bindings = [primary, *fallback]
    policy = OutputBudgetPolicy("summary")
    configuration = frozen.configuration.model_copy(
        update={"model_binding": bindings[0], "fallback_bindings": bindings[1:]}
    )
    width = summary_input_capacity(bindings)
    if width < 1:
        raise ServiceError(
            ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
            "The summary model has insufficient input capacity.",
            422,
        )
    counts: dict[str, int | None] = dict.fromkeys(
        ("input_tokens", "output_tokens", "total_tokens"), 0
    )

    async def handler(messages: list[BaseMessage]) -> ConversationSummary:
        document, usage = await model.generate(
            ConversationSummary,
            configuration,
            SUMMARY_INSTRUCTIONS + "\n" + "\n".join(item.text for item in messages),
            output_policy=policy,
        )
        for name, total in counts.items():
            value = getattr(usage, name)
            counts[name] = total + value if total is not None and value is not None else None
        return document

    summaries = []
    if frozen.source_groups:
        if database is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "Frozen history requires a database reader.", 503
            )
        summaries.append(
            await reduce_fragments(selected_fragments(database, frozen, width), handler)
        )
    for chunk in summary_chunks([SummaryChunk(frozen.selected_text, frozen.sources)], width):
        summaries.append(await summarize_prefix([HumanMessage(content=chunk.text)], handler))
    for _ in range(16):
        if len(summaries) == 1:
            source = (
                "provider" if any(value is not None for value in counts.values()) else "unavailable"
            )
            return summaries[0], Usage.model_validate({**counts, "source": source})
        reduced = []
        for offset in range(0, len(summaries), 2):
            group: list[AnyMessage] = [item.message for item in summaries[offset : offset + 2]]
            reduced.append(await summarize_prefix(group, handler))
        summaries = reduced
    raise ServiceError(
        ErrorCode.PAYLOAD_TOO_LARGE,
        "The summary could not be reduced within its configured bounds.",
        413,
    )


async def reduce_fragments(
    fragments: AsyncIterator[str],
    handler: Callable[[list[BaseMessage]], Awaitable[ConversationSummary]],
) -> NativeSummary:
    """Retain at most one ordered summary per merge depth, not all leaf summaries."""
    bins: list[NativeSummary | None] = []
    async for text in fragments:
        chunk = await summarize_prefix([HumanMessage(content=text)], handler)
        level = 0
        while level < len(bins) and bins[level] is not None:
            previous = bins[level]
            assert previous is not None
            chunk = await summarize_prefix([previous.message, chunk.message], handler)
            bins[level] = None
            level += 1
        if level == len(bins):
            bins.append(chunk)
        else:
            bins[level] = chunk
    result = None
    for item in reversed(bins):
        if item is not None:
            result = (
                item
                if result is None
                else await summarize_prefix([result.message, item.message], handler)
            )
    if result is None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "No frozen summary source remains.", 409)
    return result
