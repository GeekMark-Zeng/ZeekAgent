"""Generate explicit previews with native summary construction and bounded structured calls."""

from collections.abc import AsyncIterator, Awaitable, Callable

from langchain_core.messages import BaseMessage, HumanMessage

from zeekagent.domain.context_compression import ConversationSummary
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.manual_compression import CompressionCapture
from zeekagent.domain.model_budgets import OutputBudgetPolicy
from zeekagent.domain.runs import Usage
from zeekagent.modules.context.internal.application.large_compression_capture import (
    selected_fragments,
)
from zeekagent.modules.context.internal.runtime.native_summary import (
    NativeSummary,
    combine_summaries,
    summarize_prefix,
)
from zeekagent.modules.context.internal.runtime.summary_capacity import (
    SUMMARY_INSTRUCTIONS,
    summary_input_capacity,
)
from zeekagent.modules.contracts.api.summary_chunks import pack_summary_fragments, token_fragments
from zeekagent.modules.execution.api.job_models import StructuredJobModel
from zeekagent.modules.storage.api.transactions import Database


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
            await reduce_fragments(
                pack_summary_fragments(selected_fragments(database, frozen, width), width), handler
            )
        )
    for chunk in token_fragments(frozen.selected_text, width):
        summaries.append(await summarize_prefix([HumanMessage(content=chunk)], handler))
    source = "provider" if any(value is not None for value in counts.values()) else "unavailable"
    return combine_summaries(summaries), Usage.model_validate({**counts, "source": source})


async def reduce_fragments(
    fragments: AsyncIterator[str],
    handler: Callable[[list[BaseMessage]], Awaitable[ConversationSummary]],
) -> NativeSummary:
    """Preserve independent segment results without model-generated summary reduction."""
    segments: list[NativeSummary] = []
    async for text in fragments:
        segments.append(await summarize_prefix([HumanMessage(content=text)], handler))
    if not segments:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "No frozen summary source remains.", 409)
    return combine_summaries(segments)
