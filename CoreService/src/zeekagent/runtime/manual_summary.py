"""Generate explicit previews with native summary construction and bounded structured calls."""

from langchain_core.messages import AnyMessage, BaseMessage, HumanMessage

from zeekagent.domain.context_compression import ContextSettings, ConversationSummary
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.manual_compression import CompressionCapture
from zeekagent.domain.runs import Usage
from zeekagent.runtime.job_models import StructuredJobModel
from zeekagent.runtime.native_summary import NativeSummary, summarize_prefix
from zeekagent.runtime.summary_chunks import SummaryChunk, summary_chunks


async def generate_summary(
    model: StructuredJobModel, frozen: CompressionCapture
) -> tuple[NativeSummary, Usage]:
    settings = ContextSettings.model_validate(frozen.configuration.context)
    primary = frozen.configuration.summary_binding or frozen.configuration.model_binding
    assert primary is not None
    fallback = (
        frozen.configuration.summary_fallback_bindings
        if frozen.configuration.summary_binding
        else frozen.configuration.fallback_bindings
    )
    bindings = [
        candidate.model_copy(
            update={
                "profile": candidate.profile.model_copy(
                    update={
                        "max_output_tokens": min(
                            candidate.profile.max_output_tokens, settings.summary_max_output_tokens
                        )
                    }
                )
            }
        )
        for candidate in [primary, *fallback]
    ]
    configuration = frozen.configuration.model_copy(
        update={"model_binding": bindings[0], "fallback_bindings": bindings[1:]}
    )
    width = min(
        settings.summary_chunk_tokens,
        min(item.profile.max_input_tokens for item in bindings) - 2048,
    )
    if width < 256:
        raise ServiceError(
            ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
            "The summary model has insufficient input capacity.",
            422,
        )
    observations = []

    async def handler(messages: list[BaseMessage]) -> ConversationSummary:
        document, usage = await model.generate(
            ConversationSummary, configuration, "\n".join(item.text for item in messages)
        )
        observations.append(usage)
        return document

    summaries = []
    for chunk in summary_chunks([SummaryChunk(frozen.selected_text, frozen.sources)], width):
        summaries.append(await summarize_prefix([HumanMessage(content=chunk.text)], handler))
    for _ in range(16):
        if len(summaries) == 1:
            counts = {
                name: sum(getattr(item, name) for item in observations)
                if all(getattr(item, name) is not None for item in observations)
                else None
                for name in ("input_tokens", "output_tokens", "total_tokens")
            }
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
