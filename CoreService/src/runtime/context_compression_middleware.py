"""Compress complete native message groups using managed summaries and immutable artifacts."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.middleware.types import ExtendedModelResponse
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    ToolMessage,
    message_to_dict,
)
from langchain_core.messages.utils import count_tokens_approximately

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.context_artifacts import publish_context_artifact
from zeekagent.application.context_summaries import register_summary
from zeekagent.domain.context_compression import ContextSettings
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.model_budgets import requested_output_tokens
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import canonical_json, content_digest, new_id
from zeekagent.runtime.context_limits import ContextInputLimit, estimate_input
from zeekagent.runtime.context_partition import ContextGroup, partition_context, protected_message
from zeekagent.runtime.context_records import context_records
from zeekagent.runtime.context_state_update import replace_model_context
from zeekagent.runtime.context_summary_projection import restore_summary_sources
from zeekagent.runtime.live_compression import adopt_manual_summary
from zeekagent.runtime.model_observer import ModelObserver
from zeekagent.runtime.reasoning_projection import stateless_reasoning_projection
from zeekagent.runtime.summary_capacity import summary_input_capacity
from zeekagent.runtime.summary_chunks import SummaryChunk, combine_sources, summary_chunks
from zeekagent.runtime.summary_content import quoted_summary_message
from zeekagent.runtime.summary_recovery import SummaryGenerationFailure
from zeekagent.runtime.summary_runner import SummaryRunner


class ContextCompressionMiddleware(AgentMiddleware[AgentState[Any], Any]):
    def __init__(
        self,
        artifacts: ArtifactService,
        run: Run,
        configuration: RunConfiguration,
        observer: ModelObserver,
        runner: SummaryRunner,
    ) -> None:
        self.artifacts, self.run, self.configuration = artifacts, run, configuration
        self.observer, self.runner = observer, runner
        self.settings = ContextSettings.model_validate(configuration.context)

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any] | ExtendedModelResponse[Any]:
        binding = self.configuration.model_binding
        assert binding is not None
        candidates = [binding, *self.configuration.fallback_bindings]
        reference = (request.model.metadata or {}).get("zeek_model_ref")
        candidate_index = next(
            (index for index, item in enumerate(candidates) if item.model_ref == reference), 0
        )
        binding = candidates[candidate_index]
        limit = binding.profile.context_window_tokens - requested_output_tokens(
            binding.profile, request.model_settings
        )
        self.observer.context_diagnostics = [
            item
            for item in self.observer.context_diagnostics
            if item.code
            not in {
                "protected_context_too_large",
                "context_compression_deferred",
                "context_reasoning_projection",
            }
        ]
        messages, projection = stateless_reasoning_projection(list(request.messages), binding)
        if projection is not None:
            self.observer.context_diagnostics.append(projection)
        overhead = estimate_input(
            [[request.system_message] if request.system_message is not None else []],
            {"tools": request.tools},
        ).total
        async with self.artifacts.database.engine.connect() as connection:
            records = await context_records(
                connection, self.run.session_id, self.configuration.context_epoch
            )
        messages = await restore_summary_sources(
            list(messages),
            artifacts=self.artifacts,
            session_id=self.run.session_id,
            observer=self.observer,
        )
        messages = await adopt_manual_summary(
            self.artifacts, self.run, self.configuration, self.observer, records, messages
        )

        updates: dict[str, Any] = {}

        async def dispatch(
            projected: list[AnyMessage],
        ) -> ModelResponse[Any] | ExtendedModelResponse[Any]:
            response = await handler(request.override(messages=projected))
            return (
                replace_model_context(response, projected, updates=updates)
                if projected != request.messages or updates
                else response
            )

        estimated = estimate_input([list(messages)], {}).total + overhead
        if not self.settings.automatic_compression or estimated <= limit:
            return await dispatch(list(messages))
        groups: list[list[AnyMessage]] = []
        for message in messages:
            if (
                isinstance(message, ToolMessage)
                and groups
                and (isinstance(groups[-1][0], AIMessage) and groups[-1][0].tool_calls)
            ):
                groups[-1].append(message)
            else:
                groups.append([message])
        identities = []
        sources: dict[str, list[ContextSource]] = {}
        for index, group in enumerate(groups):
            key = str(index)
            ids = [self.observer.source_aliases.get(item.id or "", item.id) for item in group]
            known = [records[identifier] for identifier in ids if identifier in records]
            references = [
                ContextSource(id=item.id, version=item.version, digest=item.content_digest)
                for item in known
            ]
            for identifier in ids:
                references.extend(self.observer.input_source_groups.get(identifier or "", []))
            sources[key] = list(
                {(item.id, item.version, item.digest): item for item in references}.values()
            )
            turn_ids = tuple(
                dict.fromkeys(
                    records[item.id].turn_id or self.run.turn_id
                    for item in sources[key]
                    if item.id in records
                )
            )
            identities.append(
                ContextGroup(
                    key=key,
                    turn_ids=turn_ids or (self.run.turn_id,),
                    tokens=estimate_input([list(group)], {}).total,
                    user_input=protected_message(group[0], messages),
                )
            )
        summary_binding = self.configuration.summary_binding or binding
        summary_fallbacks = (
            self.configuration.summary_fallback_bindings
            if self.configuration.summary_binding
            else candidates[candidate_index + 1 :]
        )
        plan = partition_context(
            tuple(identities),
            current_turn_id=self.run.turn_id,
            input_limit=limit,
            overhead_tokens=overhead,
            output_reserve=0,
            summary_output_limit=summary_binding.profile.max_output_tokens,
            settings=self.settings,
        )
        if plan.blocked:
            self.observer.context_diagnostics.append(
                Diagnostic(
                    code=plan.blocked,
                    severity="error",
                    message="The protected conversation cannot fit the declared model input limit.",
                )
            )
            raise ContextInputLimit(
                binding.model_ref, sum(item.tokens for item in identities) + overhead, limit
            )
        if not plan.summarized:
            return await dispatch(list(messages))
        selected = [message for group in plan.summarized for message in groups[int(group.key)]]
        references = list(
            {
                (item.id, item.version, item.digest): item
                for group in plan.summarized
                for item in sources[group.key]
            }.values()
        )
        # Splitting quoted data never splits an executable tool-call/result sequence.
        width = summary_input_capacity([summary_binding, *summary_fallbacks])
        if width < 1:
            raise ContextInputLimit(summary_binding.model_ref, 1, max(0, width))
        chunks = summary_chunks(
            [
                SummaryChunk(
                    canonical_json(
                        {
                            "id": group.key,
                            "retain_as_structured_facts": group.key in plan.fact_group_ids,
                            "messages": [
                                (quoted_summary_message(item, sources[group.key], records))
                                for item in groups[int(group.key)]
                            ],
                        }
                    ),
                    sources[group.key],
                )
                for group in plan.summarized
            ],
            width * 2,
        )
        summaries = []
        summary_sources = []
        try:
            for index, chunk in enumerate(chunks):
                result = await self.runner.summarize(
                    [
                        HumanMessage(
                            content=f"History segment {index + 1}/{len(chunks)}:\n{chunk.text}"
                        )
                    ],
                    chunk.sources,
                    binding=summary_binding,
                    fallbacks=summary_fallbacks,
                )
                summaries.append(result)
                summary_sources.append(chunk.sources)
            while len(summaries) > 1:
                reduced = []
                reduced_sources = []
                for offset in range(0, len(summaries), 2):
                    pair = summaries[offset : offset + 2]
                    paired_sources = combine_sources(summary_sources[offset : offset + 2])
                    reduced_sources.append(paired_sources)
                    if len(pair) == 1:
                        reduced.extend(pair)
                    else:
                        reduced.append(
                            await self.runner.summarize(
                                [item.message for item in pair],
                                paired_sources,
                                binding=summary_binding,
                                fallbacks=summary_fallbacks,
                            )
                        )
                summaries = reduced
                summary_sources = reduced_sources
        except SummaryGenerationFailure as error:
            raise ContextInputLimit(binding.model_ref, estimated, limit) from error
        summary = summaries[0]
        projected = [
            summary.message,
            *[message for group in plan.retained for message in groups[int(group.key)]],
        ]
        estimate = estimate_input([list(projected)], {}).total + overhead
        if estimate > limit:
            raise ContextInputLimit(binding.model_ref, estimate, limit)
        identifier = new_id("summary")
        artifact = await publish_context_artifact(
            self.artifacts,
            self.run,
            self.observer.invocation_id,
            content_digest(
                {
                    "input": [item.model_dump(mode="json") for item in selected],
                    "format": "zeek.context-summary/2",
                    "summary": summary.document.model_dump(mode="json"),
                }
            ),
            canonical_json(
                {
                    "document": summary.document.model_dump(mode="json"),
                    "sources": [item.model_dump(mode="json") for item in references],
                    "message": message_to_dict(summary.message.model_copy(update={"id": None})),
                }
            ).encode("utf-8"),
            "summary",
        )
        await register_summary(
            self.artifacts.database,
            artifact,
            self.run,
            self.observer.invocation_id,
            self.configuration.context_epoch,
            references,
        )
        projected[0] = summary.message.model_copy(
            update={
                "id": identifier,
                "additional_kwargs": {
                    **summary.message.additional_kwargs,
                    "zeek_summary_artifact": artifact.id,
                },
            }
        )
        self.observer.input_source_groups[identifier] = references
        self.observer.context_diagnostics.append(
            Diagnostic(
                code="context_compressed",
                severity="info",
                message="Complete historical groups were replaced by a native structured summary.",
                details={
                    "artifact_id": artifact.id,
                    "source_message_ids": [item.id for item in references],
                    "summary_tokens": int(count_tokens_approximately([projected[0]])),
                    "fact_group_ids": list(plan.fact_group_ids),
                    "max_input_tokens": limit,
                    "input_tokens_before": sum(item.tokens for item in identities) + overhead,
                    "input_tokens_after": estimate,
                },
            )
        )
        response = await handler(request.override(messages=projected))
        return replace_model_context(response, projected, updates=updates)
