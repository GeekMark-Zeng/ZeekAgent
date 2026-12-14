"""Observe native model attempts without replacing provider message conversion."""

import asyncio
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from pydantic import JsonValue

from zeekagent.domain.context_calibration import ImageCalibration, ImageInputs
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.model_budgets import requested_input_capacity, requested_output_tokens
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.output_rates import ModelRetryNotice, RetryReason
from zeekagent.domain.providers import ModelProfile
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import CheckpointRef, Usage
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.capabilities.models.api.provider_failures import provider_failure_diagnostic
from zeekagent.modules.contracts.api.cleanup import complete_cleanup
from zeekagent.modules.contracts.api.context_limits import ContextInputLimit, estimate_input
from zeekagent.modules.contracts.api.message_markers import (
    observed_markers,
    observed_skills,
    observed_sources,
)
from zeekagent.modules.contracts.api.observations import (
    ModelStage,
    current_memory,
    current_model_stage,
    report_correction,
)
from zeekagent.modules.contracts.api.threads import joined_thread
from zeekagent.modules.execution.internal.runtime.model_contract_diagnostics import (
    output_completion_diagnostic,
    output_contract_diagnostic,
)
from zeekagent.modules.execution.internal.runtime.native_tool_errors import (
    record_invalid_output,
    record_native_tool_errors,
)
from zeekagent.modules.execution.internal.runtime.output_measurement import (
    OutputMeasurement,
    output_measurements,
)
from zeekagent.modules.execution.internal.runtime.streamed_arguments import StreamedArguments
from zeekagent.modules.storage.api.contexts import ContextService, ModelRegistration
from zeekagent.modules.storage.api.execution import ExecutionJournal
from zeekagent.modules.storage.api.message_streams import MessageStreams
from zeekagent.modules.storage.api.runtime_notices import RuntimeNotices


def retry_reason(error: Exception) -> RetryReason:
    diagnostic = provider_failure_diagnostic(error)
    code = diagnostic.code if diagnostic is not None else ""
    if code in {"model_timeout", "sdk_worker_timeout"}:
        return "timeout"
    if code in {"model_connection_failed", "sdk_worker_connection_failed"}:
        return "connection"
    if code == "model_service_unavailable":
        return "service_unavailable"
    if code == "model_rate_limited":
        return "rate_limited"
    return "transient_error"


def public_blocks(message: AIMessage) -> list[ContentBlock]:
    blocks = []
    invalid = {call.get("id"): call for call in message.invalid_tool_calls}
    native_blocks = list(message.content_blocks)
    reasoning = message.additional_kwargs.get("reasoning_content")
    if (
        isinstance(reasoning, str)
        and reasoning
        and not any(block.get("type") == "reasoning" for block in native_blocks)
    ):
        # Some native v1 tool streams retain reasoning only in additional_kwargs.
        native_blocks.insert(0, {"type": "reasoning", "reasoning": reasoning})
    for native_block in native_blocks:
        block: dict[str, Any] = dict(native_block)
        kind = block.get("type")
        if kind == "text":
            blocks.append(ContentBlock(type="text", text=block["text"]))
        elif kind == "reasoning":
            blocks.append(ContentBlock(type="reasoning", text=block.get("reasoning", "")))
        elif kind == "tool_call":
            blocks.append(
                ContentBlock(
                    type="tool_call",
                    tool_call_id=block.get("id"),
                    tool_name=block.get("name"),
                    data=invalid[block.get("id")].get("args")
                    if block.get("id") in invalid
                    else block.get("args", {}),
                )
            )
        else:
            # Preserve public provider content without fetching any referenced external resource.
            blocks.append(ContentBlock(type="artifact", data=dict(block)))
    recorded = {block.tool_call_id for block in blocks if block.type == "tool_call"}
    for call in message.invalid_tool_calls:
        if call.get("id") and call["id"] not in recorded:
            blocks.append(
                ContentBlock(
                    type="tool_call",
                    tool_call_id=call["id"],
                    tool_name=call.get("name") or "unknown",
                    data=call.get("args") or "",
                )
            )
    return blocks


def _subcount(details: object, key: str, total: int | None) -> int | None:
    value = details.get(key) if isinstance(details, dict) else None
    return value if type(value) is int and total is not None and 0 <= value <= total else None


def reported_usage(message: AIMessage) -> Usage:
    usage = message.usage_metadata
    if usage is None:
        return Usage()
    inputs = usage.get("input_tokens")
    outputs = usage.get("output_tokens")
    details = usage.get("input_token_details")
    read = _subcount(details, "cache_read", inputs)
    created = _subcount(details, "cache_creation", inputs)
    if inputs is not None and (read or 0) + (created or 0) > inputs:
        read = created = None
    return Usage(
        input_tokens=inputs,
        output_tokens=outputs,
        total_tokens=usage.get("total_tokens"),
        cache_read_tokens=read,
        cache_creation_tokens=created,
        reasoning_tokens=_subcount(usage.get("output_token_details"), "reasoning", outputs),
        source="provider",
    )


@dataclass
class ObservedModelCall:
    attempt_id: str
    model_ref: str | None = None
    estimated_input: int = 0
    image_inputs: ImageInputs = field(default_factory=dict)
    image_adjustment: int = 0
    calibration_revision: str | None = None
    output_budget_tokens: int | None = None
    structured_output: bool = False
    message_id: str | None = None
    output: AIMessage | None = None
    completed: asyncio.Event = field(default_factory=asyncio.Event)
    completion_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    sealed: bool = False
    measurement: OutputMeasurement | None = None
    workflow_stage: ModelStage | None = None
    execution_tools_seen: bool = False
    tool_names: tuple[str, ...] = ()
    tools_parameter_present: bool = False
    deferred_session_writes: frozenset[str] = frozenset()
    discoverable_tools: frozenset[str] = frozenset()
    reduced_tool_view: bool = False
    invalid_feedback_recorded: bool = False
    arguments: StreamedArguments = field(default_factory=StreamedArguments)

    @property
    def holds_terminal_output(self) -> bool:
        if self.workflow_stage is None or self.workflow_stage.delivery_allowed:
            return False
        if self.output is not None:
            return not bool(self.output.tool_calls or self.output.invalid_tool_calls)
        return not self.execution_tools_seen

    def public_output(self) -> list[ContentBlock]:
        if self.output is None:
            return []
        if self.holds_terminal_output:
            # The native result remains in the checkpoint and context audit. It is
            # an execution handoff, not an accepted conversational delivery.
            return [block for block in public_blocks(self.output) if block.type == "reasoning"]
        return public_blocks(self.output)


def visible_diagnostic(
    item: Diagnostic, sources: list[ContextSource], aliases: dict[str, str]
) -> Diagnostic:
    """Store positions in this exact input, never copies of messages or hidden identities."""
    if item.code != "working_context" or "working_markers" not in item.details:
        return item
    details = dict(item.details)
    markers = details.pop("working_markers")
    if isinstance(markers, dict) and markers:
        observed = {aliases.get(key, key): reason for key, reason in markers.items()}
        positions: dict[str, JsonValue] = {}
        counts: dict[str, int] = {}
        for index in reversed(range(len(sources))):
            reason = observed.get(sources[index].id)
            if not isinstance(reason, str):
                continue
            counts[reason] = counts.get(reason, 0) + 1
            if counts[reason] <= 12:
                positions[str(index)] = reason
        if sum(counts.values()) > len(positions):
            details["source_sampled"] = True
        if positions:
            details["source_states"] = positions
    return item.model_copy(update={"details": details})


class ModelObserver(AsyncCallbackHandler):
    run_inline = True
    raise_error = True

    def __init__(
        self,
        journal: ExecutionJournal,
        invocation_id: str,
        *,
        parent_attempt_id: str | None = None,
        source_ids: list[str] | None = None,
        model_profiles: dict[str, ModelProfile] | None = None,
        stream_outputs: bool = True,
        first_request: Callable[[], Diagnostic] | None = None,
    ) -> None:
        self.journal = journal
        self.streams = MessageStreams(journal.database)
        self.invocation_id = invocation_id
        self.parent_attempt_id = parent_attempt_id
        self.source_ids = source_ids
        self.model_profiles = model_profiles or {}
        self.message_sources: list[ContextSource] = []
        self.input_source_groups: dict[str, list[ContextSource]] = {}
        self.source_aliases: dict[str, str] = {}
        self.context_diagnostics: list[Diagnostic] = []
        self.checkpoint_sources: list[CheckpointRef] = []
        self.checkpoint_message_ids: set[str] = set()
        self.contexts = ContextService(journal.database)
        self.calls: dict[str, ObservedModelCall] = {}
        self.session_writes: ContextVar[frozenset[str]] = ContextVar(
            "deferred_session_writes", default=frozenset()
        )
        self.discovery: ContextVar[frozenset[str] | None] = ContextVar(
            "tool_discovery", default=None
        )
        self.input_estimation_errors: dict[str, float] = {}
        self.input_estimation_revisions: dict[str, str] = {}
        self.image_calibrations: dict[str, ImageCalibration] = {}
        self.stream_outputs = stream_outputs
        self.completion_callback: Callable[[str], Awaitable[None]] | None = None
        self.chunk_callback: Callable[[str, AIMessageChunk], Awaitable[None]] | None = None
        self.first_request = first_request

    def retry(self, key: str, attempt: int, maximum: int, error: Exception | None) -> None:
        output_measurements(self.journal.database).retry(
            key, self.invocation_id, attempt, maximum, retry_reason(error) if error else None
        )

    async def record_retry(self, key: str, attempt: int, maximum: int, error: Exception) -> None:
        await RuntimeNotices(self.journal.database).record_retry(
            self.invocation_id,
            ModelRetryNotice(
                request_id=key,
                retry_attempt=attempt,
                max_retries=maximum,
                reason=retry_reason(error),
            ),
        )

    async def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        measurements = output_measurements(self.journal.database)
        started = measurements.clock()
        if self.stream_outputs:
            await record_native_tool_errors(self, messages)
        model_ref = (kwargs.get("metadata") or {}).get("zeek_model_ref")
        parameters = kwargs.get("invocation_params") or {}
        revision = (
            self.input_estimation_revisions.get(model_ref) if isinstance(model_ref, str) else None
        )
        calibration = (
            self.image_calibrations.setdefault(revision, ImageCalibration()) if revision else None
        )
        estimate = await joined_thread(
            estimate_input,
            messages,
            parameters,
            image_calibration=calibration,
            measure_results=True,
        )
        contract = output_contract_diagnostic(parameters, messages)
        profile = self.model_profiles.get(model_ref) if isinstance(model_ref, str) else None
        output_budget = (
            requested_output_tokens(profile, parameters) if profile is not None else None
        )
        limit = requested_input_capacity(profile, parameters) if profile else None
        if self.model_profiles and limit is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The model has no frozen input limit.", 409
            )
        if limit is not None and any(tokens > limit for tokens in estimate.per_request):
            assert isinstance(model_ref, str)
            raise ContextInputLimit(model_ref, max(estimate.per_request), limit)

        injection = current_memory.get()
        memory_sources = injection.sources if injection is not None else []
        native_ids = {
            self.source_aliases.get(message.id, message.id)
            for group in messages
            for message in group
            if message.id is not None
        }
        message_sources = [source for source in self.message_sources if source.id in native_ids]
        grouped = {(source.id, source.version, source.digest): source for source in message_sources}
        for identifier in dict.fromkeys(
            self.source_aliases.get(message.id, message.id)
            for group in messages
            for message in group
            if message.id is not None
        ):
            if identifier is not None:
                grouped.update(
                    {
                        (source.id, source.version, source.digest): source
                        for source in self.input_source_groups.get(identifier, [])
                    }
                )
        message_sources = list(grouped.values())
        source_ids = list(
            dict.fromkeys(source.id for source in [*message_sources, *memory_sources])
        )
        skill_names = observed_skills(messages)
        skill_sources = [
            ContextSource.model_validate(value)
            for value in observed_sources(messages, "zeek_skill_source")
        ]
        instruction_sources = [
            ContextSource.model_validate(value)
            for value in observed_sources(messages, "zeek_instruction_source")
        ]
        checkpoint_sources = (
            self.checkpoint_sources
            if any(
                message.id in self.checkpoint_message_ids for group in messages for message in group
            )
            else []
        )
        input_digest = await joined_thread(
            lambda: content_digest(
                [[message.model_dump(mode="json") for message in group] for group in messages]
            )
        )
        measured = estimate.diagnostic()
        discovery = self.discovery.get()
        if discovery is not None:
            measured.details["discoverable_tools"] = (
                sorted(discovery) if "search_tools" in estimate.tool_names else []
            )
        purpose = (kwargs.get("metadata") or {}).get("zeek_output_purpose", "agent")
        stage = current_model_stage.get()
        measured.details["activity"] = (
            purpose
            if purpose in ("intent", "summary", "job", "probe")
            else "report_correction"
            if report_correction.get()
            else "verification"
            if contract
            and contract.details.get("schema_name")
            in ("VerificationReport", "PrimaryVerificationReport")
            else stage.stage
            if stage
            else "agent"
        )
        diagnostics = [
            *(injection.diagnostics if injection is not None else []),
            measured,
            *(
                [
                    Diagnostic(
                        code="model_output_budget",
                        severity="info",
                        message="The request output allowance differs from model capability; "
                        "input capacity reserves the actual allowance, including reasoning.",
                        details={
                            "model_max_output_tokens": profile.max_output_tokens,
                            "request_output_tokens": output_budget,
                            "max_input_tokens": limit,
                            "purpose": (kwargs.get("metadata") or {}).get(
                                "zeek_output_purpose", "agent"
                            ),
                        },
                    )
                ]
                if profile is not None
                else []
            ),
            *([contract] if contract is not None else []),
            *[
                Diagnostic(
                    code="project_brief",
                    severity="info",
                    message="Bounded project facts included in this actual model input.",
                    details=marker,
                )
                for marker in observed_markers(messages, "zeek_project_brief")
            ],
        ]

        registration = await ModelRegistration.prepare(
            self.journal,
            self.invocation_id,
            "model:" + str(run_id),
            streams=self.streams if self.stream_outputs else None,
            parent_attempt_id=self.parent_attempt_id,
            source_ids=source_ids,
        )
        try:
            initial = self.first_request() if self.first_request is not None else None
            await self.contexts.capture(
                registration,
                output_budget_tokens=output_budget,
                model_profile=profile,
                model_ref=model_ref,
                message_sources=message_sources,
                memory_sources=memory_sources,
                skill_names=skill_names,
                skill_sources=skill_sources,
                instruction_sources=instruction_sources,
                checkpoint_sources=checkpoint_sources,
                input_digest=input_digest,
                estimated_tokens=estimate.total,
                diagnostics=[
                    *(
                        visible_diagnostic(item, message_sources, self.source_aliases)
                        for item in self.context_diagnostics
                    ),
                    *([initial] if initial is not None else []),
                    *diagnostics,
                ],
            )
        except asyncio.CancelledError:
            await registration.cancelled(model_ref)
            raise
        finally:
            # Registration and cancelling the caller may race after the SQLite commit.
            # Only a committed receipt belongs to the stream finalizer.
            if (receipt := registration.receipt) is not None:
                self.first_request = None
                self.calls[str(run_id)] = ObservedModelCall(
                    receipt.attempt_id,
                    model_ref=model_ref,
                    estimated_input=estimate.total,
                    image_inputs=estimate.image_inputs,
                    image_adjustment=estimate.image_adjustment,
                    calibration_revision=revision,
                    output_budget_tokens=output_budget,
                    structured_output=contract is not None,
                    message_id=receipt.message_id,
                    tool_names=estimate.tool_names,
                    tools_parameter_present=estimate.tools_parameter_present,
                    deferred_session_writes=self.session_writes.get(),
                    discoverable_tools=discovery or frozenset(),
                    reduced_tool_view=discovery is not None,
                    sealed=not self.stream_outputs,
                    measurement=measurements.start(receipt.attempt_id, self.invocation_id, started),
                    workflow_stage=current_model_stage.get() if self.stream_outputs else None,
                )

    async def on_stream_event(self, event: Any, *, run_id: UUID, **kwargs: Any) -> None:
        call = self.calls.get(str(run_id))
        if call is not None and call.measurement is not None and isinstance(event, dict):
            call.measurement.event(event)

    async def on_llm_new_token(
        self,
        token: str | list[str | dict[str, Any]],
        *,
        run_id: UUID,
        chunk: Any = None,
        **kwargs: Any,
    ) -> None:
        call = self.calls.get(str(run_id))
        if call is None:
            return
        message = getattr(chunk, "message", None)
        if isinstance(message, AIMessageChunk) and not call.completed.is_set():
            call.arguments.observe(message)
        if isinstance(message, AIMessageChunk) and self.chunk_callback and not call.sealed:
            # Stream-mode message metadata does not carry the model call's run_id.
            # Bind each delta here, while the provider callback still has that identity.
            await self.chunk_callback(str(run_id), message)
        if call.measurement is not None:
            if not isinstance(message, AIMessage) and isinstance(token, list):
                message = AIMessage(content=token)
            call.measurement.chunk(
                message if isinstance(message, AIMessage) else None,
                token if isinstance(token, str) else "",
            )

    async def on_llm_end(
        self,
        response: LLMResult,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        call = self.calls.get(str(run_id))
        if call is None:
            return
        generation = (
            response.generations[0][0] if response.generations and response.generations[0] else None
        )
        if not isinstance(generation, ChatGeneration) or not isinstance(
            generation.message, AIMessage
        ):
            raise ServiceError(
                ErrorCode.INTERNAL_ERROR, "The model returned no assistant message.", 500
            )
        async with call.completion_lock:
            if call.completed.is_set():
                return
            call.arguments.finish(generation.message)
            call.output = generation.message
            output = generation.message
            usage = reported_usage(output)
            measured = usage.input_tokens
            if call.model_ref and measured is not None and call.estimated_input > 0:
                if call.calibration_revision:
                    self.image_calibrations[call.calibration_revision].observe(
                        call.estimated_input - call.image_adjustment, call.image_inputs, measured
                    )
                if not call.image_inputs:
                    self.input_estimation_errors[call.model_ref] = max(
                        self.input_estimation_errors.get(call.model_ref, 0.0),
                        max(0, measured - call.estimated_input) / call.estimated_input,
                    )
            if call.workflow_stage is not None:
                call.output.additional_kwargs["zeek_workflow_output"] = {
                    "run_id": call.workflow_stage.run_id,
                    "attempt_id": call.attempt_id,
                    "message_id": call.message_id,
                    "stage": call.workflow_stage.stage,
                    "delivery_allowed": call.workflow_stage.delivery_allowed,
                }
            diagnostics = [output_completion_diagnostic(output)]
            if call.model_ref is not None and (
                call.model_ref in self.input_estimation_errors or call.calibration_revision
            ):
                details: dict[str, JsonValue] = {
                    "underestimate_ratio": self.input_estimation_errors.get(call.model_ref, 0.03),
                    "calibration_revision": self.input_estimation_revisions.get(
                        call.model_ref, "1"
                    ),
                }
                if call.calibration_revision:
                    details["image_calibration"] = self.image_calibrations[
                        call.calibration_revision
                    ].model_dump(mode="json")
                diagnostics.insert(
                    0,
                    Diagnostic(
                        code="context_estimator_calibration",
                        severity="info",
                        message="Observed input-estimation error for the current model.",
                        details=details,
                    ),
                )
            if call.holds_terminal_output:
                diagnostics.append(
                    Diagnostic(
                        code="workflow_handoff",
                        severity="info",
                        message="Saved execution result awaiting workflow delivery authority.",
                        details={
                            "stage": call.workflow_stage.stage if call.workflow_stage else None,
                            "delivery_allowed": False,
                            "native_message": output.model_dump(mode="json"),
                        },
                    )
                )
            performance = call.measurement.finish(output) if call.measurement else None

            async def register_result() -> None:
                async with self.journal.database.transaction() as transaction:
                    await self.journal.finish_attempt(
                        call.attempt_id,
                        "succeeded",
                        usage=usage,
                        output_performance=performance,
                        transaction=transaction,
                    )
                    await self.contexts.usage(
                        call.attempt_id, usage, diagnostics=diagnostics, transaction=transaction
                    )
                output_measurements(self.journal.database).release(call.attempt_id)
                call.completed.set()

            await complete_cleanup(register_result())
        if self.completion_callback is not None:
            await self.completion_callback(str(run_id))

    async def on_llm_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        call = self.calls.get(str(run_id))
        if call is None or call.completed.is_set():
            return
        call.arguments.clear()
        async with call.completion_lock:
            if call.completed.is_set():
                return
            cancelled = isinstance(error, asyncio.CancelledError)
            await self.journal.finish_attempt(
                call.attempt_id,
                "cancelled" if cancelled else "failed",
                output_performance=call.measurement.finish() if call.measurement else None,
                error=Diagnostic(
                    code="model_cancelled" if cancelled else "model_error",
                    message="Model execution did not complete.",
                    severity="error",
                )
                if cancelled
                else (
                    provider_failure_diagnostic(error)
                    or Diagnostic(
                        code="model_error",
                        message="Model execution did not complete.",
                        severity="error",
                    )
                ),
            )
            output_measurements(self.journal.database).release(call.attempt_id)
            call.completed.set()

    async def finalize(self, *, cancelled: bool = False) -> None:
        errors: list[Exception] = []
        # Settle every model attempt before sealing any output. One damaged message
        # must not leave unrelated requests marked active after their graph exits.
        for call in self.calls.values():
            try:
                async with call.completion_lock:
                    if not call.completed.is_set():
                        await self.journal.finish_attempt(
                            call.attempt_id,
                            "cancelled" if cancelled else "failed",
                            output_performance=call.measurement.finish()
                            if call.measurement
                            else None,
                            error=Diagnostic(
                                code="model_interrupted",
                                severity="error",
                                message="The model stream closed before finalization.",
                            ),
                        )
                        output_measurements(self.journal.database).release(call.attempt_id)
                        call.completed.set()
            except Exception as error:
                errors.append(error)
        for call in self.calls.values():
            if call.completed.is_set() and not call.sealed:
                try:
                    await self.streams.seal(
                        call.attempt_id,
                        call.public_output() if call.output is not None else None,
                    )
                except ServiceError as error:
                    if call.message_id is not None or error.code != ErrorCode.RESOURCE_NOT_FOUND:
                        errors.append(error)
                        continue
                except Exception as error:
                    errors.append(error)
                    continue
                call.sealed = True
            if call.sealed:
                try:
                    await record_invalid_output(self, call)
                except Exception as error:
                    errors.append(error)
        if errors:
            raise errors[0]
