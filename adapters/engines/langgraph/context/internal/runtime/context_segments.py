"""Persist source-bound summary segments before changing the execution checkpoint."""

from collections.abc import AsyncIterator

from langchain_core.messages import HumanMessage, message_to_dict

from zeekagent.adapters.engines.langgraph.context.internal.application.context_artifacts import (
    publish_context_artifact,
)
from zeekagent.adapters.engines.langgraph.context.internal.application.context_summaries import (
    load_summary,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.native_summary import (
    NativeSummary,
    combine_summaries,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_capacity import (
    summary_input_capacity,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_runner import (
    SummaryRunner,
)
from zeekagent.adapters.engines.langgraph.ports.api.context_limits import estimate_input
from zeekagent.adapters.engines.langgraph.ports.api.summary_chunks import (
    pack_summary_fragments,
    token_fragments,
)
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.context_summaries import register_summary
from zeekagent.domain.context_summaries import ContextSummaryRecord
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import canonical_json, content_digest, sha256_hex


class ContextSegments:
    def __init__(
        self,
        artifacts: ArtifactService,
        run: Run,
        configuration: RunConfiguration,
        invocation_id: str,
        runner: SummaryRunner,
    ) -> None:
        self.artifacts, self.run, self.configuration = artifacts, run, configuration
        self.invocation_id, self.runner = invocation_id, runner

    async def summarize(
        self,
        text: str,
        sources: list[ContextSource],
        *,
        binding: ModelBinding,
        fallbacks: list[ModelBinding],
        width: int,
        replacement_tokens: int | None = None,
    ) -> HumanMessage:
        async def fragments() -> AsyncIterator[str]:
            for chunk in token_fragments(text, width):
                yield chunk

        return await self.summarize_fragments(
            fragments(),
            sources,
            binding=binding,
            fallbacks=fallbacks,
            projection=content_digest(text),
            replacement_tokens=replacement_tokens,
        )

    async def summarize_fragments(
        self,
        fragments: AsyncIterator[str],
        sources: list[ContextSource],
        *,
        binding: ModelBinding,
        fallbacks: list[ModelBinding],
        projection: str,
        replacement_tokens: int | None = None,
    ) -> HumanMessage:
        scope = self.configuration.delegation_task_id or (
            self.invocation_id if self.configuration.parent_agent_binding is not None else "main"
        )
        key = content_digest(
            {
                "format": "zeek.context-segment/1",
                "scope": scope,
                "epoch": self.configuration.context_epoch,
                "sources": [source.model_dump(mode="json") for source in sources],
                "projection": projection,
                "models": [item.model_dump(mode="json") for item in [binding, *fallbacks]],
            }
        )
        identifier = "artifact_" + sha256_hex(
            {"run": self.run.id, "key": key, "purpose": "summary"}
        )
        try:
            artifact = await self.artifacts.get(identifier)
        except ServiceError as error:
            if error.code != ErrorCode.RESOURCE_NOT_FOUND:
                raise
            artifact = None
        if artifact is None:
            parts: list[NativeSummary] = []
            async for text in pack_summary_fragments(
                fragments, summary_input_capacity([binding, *fallbacks])
            ):
                parts.append(
                    await self.runner.summarize(
                        [HumanMessage(content="Quoted stable history segment:\n" + text)],
                        sources,
                        binding=binding,
                        fallbacks=fallbacks,
                    )
                )
            summary = combine_summaries(parts)
            data = canonical_json(
                {
                    "format": "zeek.context-segment/1",
                    "original_input_tokens": replacement_tokens,
                    "document": summary.document.model_dump(mode="json"),
                    "sources": [source.model_dump(mode="json") for source in sources],
                    "message": message_to_dict(summary.message.model_copy(update={"id": None})),
                }
            ).encode("utf-8")
            artifact = await publish_context_artifact(
                self.artifacts, self.run, self.invocation_id, key, data, "summary"
            )
        record = ContextSummaryRecord(
            artifact_id=artifact.id,
            artifact_digest=artifact.digest,
            session_id=self.run.session_id,
            context_epoch=self.configuration.context_epoch,
            kind="automatic",
            sources=sources,
        )
        native = await load_summary(self.artifacts, record)
        # Repeatable after a crash between artifact publication and checkpointing.
        if replacement_tokens is None or estimate_input([[native]], {}).total < replacement_tokens:
            await register_summary(
                self.artifacts.database,
                artifact,
                self.run,
                self.invocation_id,
                self.configuration.context_epoch,
                sources,
            )
        return native
