"""Forecast pressure and replace only stable source-bound history segments."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from math import isfinite
from typing import Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.middleware.types import ExtendedModelResponse
from langchain_core.exceptions import ContextOverflowError
from langchain_core.messages import AnyMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_groups import (
    identify_groups,
    observed_summary_ratio,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_partition import (
    partition_context,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_segments import (
    ContextSegments,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_state_update import (
    replace_model_context,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_summary_index import (
    project_summary_index,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.live_compression import (
    adopt_manual_summary,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.native_history import (
    restore_native_history,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.request_estimate import (
    estimate_parameters,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.request_history import (
    RequestHistory,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.resource_feedback import (
    ResourceReading,
    due,
    resource_note,
    runtime_note,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_capacity import (
    summary_input_capacity,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_content import (
    quoted_summary_message,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_recovery import (
    SummaryGenerationFailure,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_runner import (
    SummaryRunner,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.working_context import (
    CONTROL,
    ContextOwner,
    WorkingContext,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.working_projection import (
    WorkingProjection,
    working_projection,
)
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import ModelObserver
from zeekagent.adapters.engines.langgraph.execution.api.policy import SteeringBoundary
from zeekagent.adapters.engines.langgraph.execution.api.reasoning_projection import (
    stateless_reasoning_projection,
)
from zeekagent.adapters.engines.langgraph.ports.api.context_limits import (
    ContextInputLimit,
    estimate_input,
    inline_image_inputs,
)
from zeekagent.adapters.engines.langgraph.ports.api.summary_chunks import combine_sources
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.domain.context_calibration import ImageCalibration, input_calibration_revision
from zeekagent.domain.context_compression import read_context_settings
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.model_capacity import requested_input_capacity
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import canonical_json, content_digest, utc_now

from .context_summary_projection import (
    restore_summary_sources,
)


class CompressionState(AgentState[Any]):
    zeek_context_failed_plans: NotRequired[list[str]]
    zeek_context_estimation_errors: NotRequired[dict[str, float]]
    zeek_context_estimation_revisions: NotRequired[dict[str, str]]
    zeek_context_image_calibrations: NotRequired[dict[str, dict[str, Any]]]


class ContextCompressionMiddleware(AgentMiddleware[CompressionState, Any]):
    state_schema = CompressionState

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
        self.settings = read_context_settings(configuration.context)
        # Per invocation, metadata only. A restart forgets suggestions, never the actual view.
        self._exposures: dict[str, int] = {}
        self.segments = ContextSegments(
            artifacts, run, configuration, observer.invocation_id, runner
        )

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
        revisions = {item.model_ref: input_calibration_revision(item) for item in candidates}
        saved_revisions = request.state.get("zeek_context_estimation_revisions", {})
        saved_revisions = saved_revisions if isinstance(saved_revisions, dict) else {}
        self.observer.input_estimation_revisions.update(revisions)
        saved_images = request.state.get("zeek_context_image_calibrations")
        for revision in revisions.values():
            if revision not in self.observer.image_calibrations:
                value = saved_images.get(revision) if isinstance(saved_images, dict) else None
                self.observer.image_calibrations[revision] = ImageCalibration.restore(value)
        images = self.observer.image_calibrations[revisions[binding.model_ref]]
        saved_errors = request.state.get("zeek_context_estimation_errors")
        if isinstance(saved_errors, dict):
            for model_ref, value in saved_errors.items():
                if (
                    isinstance(model_ref, str)
                    and model_ref in revisions
                    and saved_revisions.get(model_ref, "1") == revisions[model_ref]
                    and isinstance(value, (int, float))
                    and isfinite(value)
                    and value >= 0
                    and model_ref not in self.observer.input_estimation_errors
                ):
                    self.observer.input_estimation_errors[model_ref] = value
        limit = requested_input_capacity(binding.profile, request.model_settings)
        self.observer.context_diagnostics = [
            item
            for item in self.observer.context_diagnostics
            if item.code
            not in {
                "protected_context_too_large",
                "context_compression_deferred",
                "context_reasoning_projection",
                "context_compaction_plan",
                "context_compressed",
                "context_compaction_no_gain",
                "working_context",
                "inline_material",
            }
        ]
        messages, projection = stateless_reasoning_projection(list(request.messages), binding)
        if projection is not None:
            self.observer.context_diagnostics.append(projection)
        overhead = estimate_input(
            [[request.system_message] if request.system_message is not None else []],
            estimate_parameters(request),
        ).total
        frame = await RequestHistory.load(
            self.artifacts.history,
            self.run,
            self.observer.invocation_id,
            self.configuration.context_epoch,
            self.configuration,
        )
        records, scope_version = frame.inputs.records, frame.inputs.scope_version
        messages = await restore_summary_sources(
            list(messages),
            artifacts=self.artifacts,
            session_id=self.run.session_id,
            observer=self.observer,
            context_epoch=self.configuration.context_epoch,
            records=records,
        )
        messages = await adopt_manual_summary(
            self.artifacts, self.run, self.configuration, self.observer, records, messages
        )
        messages, native_sources, native_diagnostic = await restore_native_history(
            messages,
            binding=binding,
            artifacts=self.artifacts,
            records=records,
            aliases=self.observer.source_aliases,
        )
        self.observer.input_source_groups.update(native_sources)
        if native_diagnostic is not None:
            self.observer.context_diagnostics.append(native_diagnostic)
        if self.settings.automatic_compression:
            messages = await project_summary_index(
                messages,
                artifacts=self.artifacts,
                session_id=self.run.session_id,
                input_limit=limit,
                overhead_tokens=overhead,
            )
        view = WorkingProjection()
        harness = self.configuration.harness
        tools = frozenset(getattr(tool, "name", "") for tool in request.tools)
        if harness and harness.enables("working_context") and CONTROL in tools:
            owner = ContextOwner.current(
                self.run,
                self.observer.invocation_id,
                self.configuration.context_epoch,
                scope_version,
            )
            allowed = tools | (self.observer.discovery.get() or frozenset())
            aliases = dict(self.observer.source_aliases)

            def working() -> WorkingProjection:
                return working_projection(
                    WorkingContext.read(
                        messages,
                        owner,
                        records,
                        aliases,
                        allowed,
                        frame.inputs.settled_turns,
                        model_managed=harness.single_agent,
                    )
                )

            view = await asyncio.to_thread(working)
            messages = view.project(messages)
            self.observer.context_diagnostics.extend(view.diagnostics)
        saved_failed = request.state.get("zeek_context_failed_plans")
        failed = (
            [value for value in saved_failed if isinstance(value, str)]
            if isinstance(saved_failed, list)
            else []
        )
        estimated_before = estimate_input([list(messages)], {}).total + overhead
        summary_binding = self.configuration.summary_binding or binding
        summary_fallbacks = (
            self.configuration.summary_fallback_bindings
            if self.configuration.summary_binding
            else candidates[candidate_index + 1 :]
        )

        async def verify_sources(sources: list[ContextSource]) -> None:
            latest = await self.artifacts.history.input_history(
                self.run, self.configuration.context_epoch
            )
            current = latest.records
            if latest.scope_version != scope_version:
                raise SteeringBoundary()
            if any(
                source.id not in current
                or (current[source.id].version, current[source.id].content_digest)
                != (source.version, source.digest)
                for source in sources
            ):
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT,
                    "Context sources changed while preparing compression; preserve the checkpoint.",
                    409,
                )

        async def compact(*, force: bool = False) -> bool:
            nonlocal messages
            made_progress = False
            attempted: set[str] = set()
            while True:
                groups, identities, sources = identify_groups(
                    messages,
                    records,
                    self.observer.source_aliases,
                    self.observer.input_source_groups,
                    self.run.turn_id,
                )
                if view.protected_ids:
                    identities = tuple(
                        replace(item, protected=True)
                        if any(msg.id in view.protected_ids for msg in group)
                        else item
                        for group, item in zip(groups, identities, strict=True)
                    )
                plan = partition_context(
                    identities,
                    current_turn_id=self.run.turn_id,
                    input_limit=limit,
                    overhead_tokens=overhead,
                    image_adjustment=images.adjustment(inline_image_inputs(list(messages))),
                    settings=self.settings,
                    force=force,
                    estimated_summary_ratio=observed_summary_ratio(messages),
                    estimate_error_ratio=self.observer.input_estimation_errors.get(
                        binding.model_ref
                    ),
                )
                if plan.pressure:
                    self.observer.context_diagnostics = [
                        item
                        for item in self.observer.context_diagnostics
                        if item.code != "context_compaction_plan"
                    ]
                    diagnostic = plan.pressure.diagnostic()
                    diagnostic.details["calibration_revision"] = revisions[binding.model_ref]
                    self.observer.context_diagnostics.append(diagnostic)
                if plan.blocked:
                    raise ContextInputLimit(
                        binding.model_ref,
                        estimate_input([list(messages)], {}).total + overhead,
                        limit,
                    )
                if not plan.summarized:
                    return made_progress
                fingerprint = content_digest(
                    {
                        "sources": [
                            source.model_dump(mode="json")
                            for group in plan.summarized
                            for source in sources[group.key]
                        ],
                        "model": binding.model_ref,
                        "limit": limit,
                    }
                )
                if fingerprint in attempted or (fingerprint in failed and not force):
                    return made_progress
                attempted.add(fingerprint)
                width = summary_input_capacity([summary_binding, *summary_fallbacks])
                if width < 1:
                    raise ContextInputLimit(summary_binding.model_ref, 1, max(0, width))
                selected = {group.key for group in plan.summarized}
                projected: list[AnyMessage] = []
                all_sources: list[ContextSource] = []
                new_artifacts: list[str] = []
                index = 0
                while index < len(groups):
                    if str(index) not in selected:
                        projected.extend(groups[index])
                        index += 1
                        continue
                    segment: list[AnyMessage] = []
                    source_sets: list[list[ContextSource]] = []
                    while index < len(groups) and str(index) in selected:
                        segment.extend(groups[index])
                        source_sets.append(sources[str(index)])
                        index += 1
                    references = combine_sources(source_sets)
                    text = canonical_json(
                        [quoted_summary_message(item, references, records) for item in segment]
                    )
                    old_tokens = estimate_input([list(segment)], {}).total
                    try:
                        summary = await self.segments.summarize(
                            text,
                            references,
                            binding=summary_binding,
                            fallbacks=summary_fallbacks,
                            width=width,
                            replacement_tokens=old_tokens,
                        )
                    except SummaryGenerationFailure:
                        failed.append(fingerprint)
                        if estimate_input([list(messages)], {}).total + overhead > limit or force:
                            raise
                        self.observer.context_diagnostics.append(
                            Diagnostic(
                                code="context_compression_deferred",
                                severity="warning",
                                message="Summary unavailable; keep the input that still fits.",
                            )
                        )
                        return made_progress
                    if estimate_input([[summary]], {}).total >= old_tokens:
                        projected.extend(segment)
                        continue
                    await verify_sources(references)
                    self.observer.input_source_groups[summary.id or ""] = references
                    projected.append(summary)
                    new_artifacts.append(summary.additional_kwargs["zeek_summary_artifact"])
                    all_sources.extend(references)
                after = estimate_input([list(projected)], {}).total + overhead
                before = estimate_input([list(messages)], {}).total + overhead
                if after >= before:
                    failed.append(fingerprint)
                    self.observer.context_diagnostics.append(
                        Diagnostic(
                            code="context_compaction_no_gain",
                            severity="warning",
                            message="Summary did not reduce input; retain original evidence.",
                        )
                    )
                    return made_progress
                messages = projected
                made_progress = True
                self.observer.context_diagnostics.append(
                    Diagnostic(
                        code="context_compressed",
                        severity="info",
                        message="Stable source-bound segments replaced complete history groups.",
                        details={
                            "artifact_id": new_artifacts[0] if len(new_artifacts) == 1 else None,
                            "source_message_ids": [source.id for source in all_sources],
                            "input_tokens_before": before,
                            "input_tokens_after": after,
                            "max_input_tokens": limit,
                            "artifact_ids": [
                                message.additional_kwargs["zeek_summary_artifact"]
                                for message in projected
                                if message.additional_kwargs.get("zeek_summary_artifact")
                            ],
                        },
                    )
                )
                if after <= limit:
                    return True
                # Continue only with new eligible sources; no repeated summary-of-summary.
                force = False

        async def dispatch() -> ModelResponse[Any] | ExtendedModelResponse[Any]:
            outgoing = messages
            if harness and harness.compact_sim:
                from .inline_material import (
                    inline_material,
                )

                outgoing, saved_chars = await asyncio.to_thread(inline_material, messages)
                self.observer.context_diagnostics = [
                    item
                    for item in self.observer.context_diagnostics
                    if item.code != "inline_material"
                ]
                if saved_chars:
                    self.observer.context_diagnostics.append(
                        Diagnostic(
                            code="inline_material",
                            severity="info",
                            message="Repeated reads reference exact content in this request.",
                            details={"saved_characters": saved_chars},
                        )
                    )
            measured = estimate_input([list(outgoing)], {}).total + overhead
            if measured > limit:
                raise ContextInputLimit(binding.model_ref, measured, limit)
            active_rows = view.describe(outgoing)
            feedback = bool(harness and harness.enables("resource_feedback") and request.tools)
            managed = feedback and harness is not None and harness.single_agent
            if feedback and due(
                messages,
                len(self.observer.calls),
                measured,
                limit,
                checked_boundary=view.checked_boundary,
            ):
                usage = await self.artifacts.history.resource_usage(
                    self.run, self.observer.invocation_id
                )
                if usage is not None:
                    total, calls, active = usage
                    note = resource_note(
                        ResourceReading(
                            "Run" if active is not None else "Agent",
                            calls,
                            total,
                            active,
                            self.run.created_at,
                        ),
                        utc_now(),
                        measured,
                        limit,
                        view.diagnostics,
                        directory=view.directory(outgoing),
                    )
                    if note is not None:
                        outgoing = [*outgoing, note]
            elif (
                managed
                and limit - measured > 512
                and (
                    group := view.latest_group(outgoing)
                    or view.repeated_groups(outgoing, active_rows, self._exposures)
                )
            ):
                # No history write, usage query, separate inspection call or model invocation.
                hint = runtime_note([group])
                if estimate_input([[hint]], {}).total <= limit - measured:
                    outgoing = [*outgoing, hint]
            actual = request.override(messages=outgoing)
            if (
                harness
                and harness.compact_sim
                and self.configuration.agent_ref == "builtin:zeekagent"
                and not self.configuration.workflow
                and actual.response_format is None
                and messages
                and isinstance(messages[-1], ToolMessage)
                and limit - measured > 512
            ):
                from .project_context import (
                    project_facts_at_tail,
                )

                actual = project_facts_at_tail(actual)
            response = await handler(actual)
            self._exposures = (
                {
                    row.group: self._exposures.get(row.group, 0) + 1
                    for row in active_rows
                    if row.potential >= 1024
                }
                if managed
                else {}
            )
            updates = {
                "zeek_context_failed_plans": list(dict.fromkeys(failed))[-8:],
                "zeek_context_estimation_errors": dict(self.observer.input_estimation_errors),
                "zeek_context_estimation_revisions": dict(self.observer.input_estimation_revisions),
                "zeek_context_image_calibrations": {
                    key: value.model_dump(mode="json")
                    for key, value in self.observer.image_calibrations.items()
                    if key in revisions.values()
                },
            }
            # Projected history is input only. Keep native observations available in the graph.
            return replace_model_context(response, view.checkpoint(messages), updates=updates)

        if self.settings.automatic_compression:
            await compact()
        try:
            return await dispatch()
        except (ContextOverflowError, ContextInputLimit):
            if not self.settings.automatic_compression:
                raise
            before_retry = estimate_input([list(messages)], {}).total + overhead
            if not await compact(force=True):
                raise
            if estimate_input([list(messages)], {}).total + overhead >= before_retry:
                raise
            self.observer.context_diagnostics.append(
                Diagnostic(
                    code="context_overflow_repacked",
                    severity="warning",
                    message="Retrying one model request after source-verified input reduction; "
                    "no completed tools are replayed.",
                    details={"original_input_tokens": estimated_before},
                )
            )
            return await dispatch()
