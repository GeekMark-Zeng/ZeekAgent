"""Run native structured summaries with real attempts, permissions, capacity, and cancellation."""

from typing import Any

from langchain.agents import create_agent
from langchain.agents.structured_output import AutoStrategy
from langchain_core.messages import AnyMessage, BaseMessage, HumanMessage
from langchain_core.output_parsers import PydanticOutputParser

from zeekagent.adapters.engines.langgraph.context.api.summary_environment import SummaryEnvironment
from zeekagent.adapters.engines.langgraph.context.internal.runtime.native_summary import (
    NativeSummary,
    summarize_prefix,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_capacity import (
    SUMMARY_INSTRUCTIONS,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_recovery import (
    SummaryGenerationFailure,
    SummaryOutputFormat,
    summary_failure_reason,
    summary_format_errors,
    validate_summary,
)
from zeekagent.adapters.engines.langgraph.execution.api.agent_policy import AgentDispatchGate
from zeekagent.adapters.engines.langgraph.execution.api.model_fallback import open_run_models
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import ModelObserver
from zeekagent.adapters.engines.langgraph.execution.api.model_scope import ModelCallScope
from zeekagent.adapters.engines.langgraph.execution.api.policy import ModelDispatchGate
from zeekagent.adapters.models.api.models import model_retry_middleware
from zeekagent.domain.context_compression import ConversationSummary
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import new_id
from zeekagent.ports.api.cleanup import complete_cleanup
from zeekagent.ports.api.observations import current_memory


class SummaryRunner:
    def __init__(
        self,
        environment: SummaryEnvironment,
        run: Run,
        configuration: RunConfiguration,
        parent: ModelObserver,
        scope: ModelCallScope,
    ) -> None:
        self.environment, self.run, self.configuration = environment, run, configuration
        self.parent, self.scope = parent, scope

    async def summarize(
        self,
        messages: list[AnyMessage],
        sources: list[ContextSource],
        *,
        binding: ModelBinding,
        fallbacks: list[ModelBinding],
    ) -> NativeSummary:
        bindings = [binding, *fallbacks]
        configuration = self.configuration.model_copy(
            update={"model_binding": bindings[0], "fallback_bindings": bindings[1:]}
        )
        native_format = all(
            candidate.profile.structured_output or candidate.profile.tool_calling
            for candidate in bindings
        )
        parser = PydanticOutputParser(pydantic_object=ConversationSummary)
        observer = ModelObserver(
            self.environment.journal,
            self.parent.invocation_id,
            parent_attempt_id=self.parent.parent_attempt_id,
            stream_outputs=False,
            model_profiles={candidate.model_ref: candidate.profile for candidate in bindings},
        )
        identifier = new_id("summary_input")
        observer.input_source_groups[identifier] = sources
        observer.context_diagnostics = [
            Diagnostic(
                code="summary_input_projection",
                severity="info",
                message="This model call receives a quoted history prefix to produce "
                "a structured summary; it executes no tools.",
            )
        ]
        observer.checkpoint_sources = self.parent.checkpoint_sources
        if self.parent.checkpoint_sources:
            observer.checkpoint_message_ids = {identifier}

        async def authorize(candidate: ModelBinding) -> None:
            await self.environment.authorize_model(candidate)

        async def generate_once(inputs: list[BaseMessage], repair: bool) -> ConversationSummary:
            prepared = [
                message.model_copy(
                    update={"id": identifier if index == 0 else new_id("summary_part")}
                )
                for index, message in enumerate(inputs)
            ]
            async with open_run_models(
                self.environment.factory_builder(authorize),
                configuration,
                [observer],
                purpose="summary",
                retry_incomplete=False,
            ) as (model, fallback):
                agent = create_agent(
                    model,
                    tools=[],
                    response_format=AutoStrategy(ConversationSummary.model_json_schema())
                    if native_format
                    else None,
                    system_prompt=SUMMARY_INSTRUCTIONS
                    + ("\n" + parser.get_format_instructions() if not native_format else ""),
                    middleware=[
                        self.scope,
                        model_retry_middleware(
                            on_retry=observer.retry, on_retry_async=observer.record_retry
                        ),
                        *fallback,
                        AgentDispatchGate(self.environment.agent_policy(self.configuration)),
                        ModelDispatchGate(
                            self.environment.runs,
                            self.run.id,
                            self.run.generation,
                            self.environment.capacity,
                            inline_guidance=self.configuration.inline_workflow_guidance,
                            workflow_guidance=self.configuration.tracks_workflow_guidance,
                        ),
                        *([SummaryOutputFormat(repair=repair)] if native_format else []),
                    ],
                    name="context_summarizer",
                )
                invocation_input: Any = {"messages": prepared}
                result: dict[str, Any] = await agent.ainvoke(
                    invocation_input, {"recursion_limit": 8}
                )
                return (
                    validate_summary(result.get("structured_response"))
                    if native_format
                    else parser.parse(result["messages"][-1].text)
                )

        async def generate(inputs: list[BaseMessage]) -> ConversationSummary:
            for attempt in range(2):
                try:
                    return await generate_once(inputs, repair=attempt > 0)
                except summary_format_errors() as error:
                    if attempt:
                        raise SummaryGenerationFailure(error) from error
                    observer.context_diagnostics.append(
                        Diagnostic(
                            code="summary_format_retry",
                            severity="warning",
                            message="Retrying only the summary format with original source input "
                            "and the model's full output capacity. No execution tools "
                            "are available.",
                            details={"attempt_number": 2, "reason": summary_failure_reason(error)},
                        )
                    )
                    inputs = [
                        *inputs,
                        HumanMessage(
                            content="The previous summary was invalid or truncated. Return one "
                            "concise ConversationSummary with narrative, facts, constraints "
                            "and open_tasks. Do not copy code or repeat analysis. Preserve "
                            "original constraints and supported outcomes; never invent success. "
                            "Use the original source above, not the failed partial output. "
                            "No execution tools are available."
                        ),
                    ]
            raise AssertionError("The bounded summary loop must return or raise.")

        token = current_memory.set(None)
        try:
            return await summarize_prefix(messages, generate)
        finally:
            current_memory.reset(token)
            await complete_cleanup(observer.finalize())
