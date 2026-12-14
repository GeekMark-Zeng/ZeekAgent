"""Overlap first-turn analysis with preparation, leaving admission inside the checkpointed graph."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import JsonValue

from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.pipeline import IntentDecision
from zeekagent.domain.runs import PhaseSummary, RunConfiguration
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.task_constraints import TaskConstraintProposal, TaskConstraintState
from zeekagent.modules.storage.api.run_context import RunContextQueries

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from zeekagent.modules.agent.internal.runtime.intent import IntentStage


def direct_conversation(text: str, config: RunConfiguration) -> bool:
    """Only literal self-questions can bypass analysis in an ordinary first turn."""
    return bool(
        config.harness
        and config.harness.sim
        and config.harness.enables("simplified_execution")
        and not config.execution_limit
        and not config.required_delegations
        and not config.task_binding
        and not config.workflow
        and config.development_epoch == 1
        and (config.verification_policy or {}).get("strategy") != "goal"
        and text.strip().casefold().rstrip("?\uff1f")
        in {
            "who are you",
            "what can you do",
            "\u4f60\u662f\u8c01",
            "\u4f60\u80fd\u505a\u4ec0\u4e48",
        }
    )


def scope_acknowledgements(texts: list[str]) -> bool:
    return bool(texts) and all(
        text.strip().casefold().rstrip(".!\u3002\uff01")
        in {
            "hi",
            "hello",
            "hey",
            "thanks",
            "thank you",
            "continue",
            "\u4f60\u597d",
            "\u8c22\u8c22",
            "\u7ee7\u7eed",
        }
        for text in texts
    )


@dataclass
class PreparedIntent:
    scope: TaskConstraintState
    decision: IntentDecision
    proposal: TaskConstraintProposal
    input_digest: str

    def receipt(self) -> dict[str, Any]:
        return {
            "format": "zeek.intent-preparation/1",
            "input_digest": self.input_digest,
            "proposal": self.proposal.model_dump(mode="json"),
        }


def fingerprint(
    stage: "IntentStage",
    scope: TaskConstraintState,
    texts: list[str],
    sources: list[ContextSource],
) -> str:
    trusted_inputs: list[JsonValue] = list(texts)
    return content_digest(
        {
            "run_id": stage.run.id,
            "turn_id": stage.run.turn_id,
            "config_digest": stage.run.config_digest,
            "scope": scope.model_dump(mode="json"),
            "trusted_inputs": trusted_inputs,
            "sources": [source.model_dump(mode="json") for source in sources],
        }
    )


class IntentPreparation:
    def __init__(self, stage: "IntentStage") -> None:
        self.stage = stage
        self.task: asyncio.Task[dict[str, Any] | PreparedIntent] | None = None

    async def eligible(self) -> tuple[TaskConstraintState, list[str], list[ContextSource]] | None:
        config = self.stage.configuration
        if (
            self.stage.settings.intent == "always"
            or not config.task_scope_required
            or config.workspace_id is None
            or config.workflow is not None
            or config.task_binding is not None
            or config.parent_agent_binding is not None
            or config.replay_preview_id is not None
            or config.required_delegations
        ):
            return None
        inputs = await RunContextQueries(self.stage.driver.runs.database).initial_inputs(
            self.stage.run
        )
        if inputs is None:
            return None
        scope, texts, sources = inputs.scope, inputs.texts, inputs.sources
        if (
            not scope.pending
            or scope.question
            or scope.restrictions
            or scope.processed != 0
            or any(
                item.kind != "turn" or item.id != self.stage.run.turn_id for item in scope.inputs
            )
        ):
            return None
        # Later turns can depend on assistant history or change a previous decision.
        # Keep their analysis in the graph, with the fully restored context.
        # Even with optional intent analysis off, substantive pending scope needs a decision.
        # Keep direct acknowledgements in the graph so their scope is never applied early.
        if scope_acknowledgements(texts) or (
            len(texts) == 1 and direct_conversation(texts[0], config)
        ):
            return None
        return scope, texts, sources

    async def start(self) -> None:
        if self.stage.run.generation == 1 and await self.eligible() is not None:
            self.task = asyncio.create_task(self.run(), name="prepare_intent")

    async def run(self) -> dict[str, Any] | PreparedIntent:
        from contextlib import nullcontext

        with self.stage.startup.step("intent_preparation") if self.stage.startup else nullcontext():
            return await self.stage._analyze({"messages": []}, prepare_only=True)

    async def consume(self) -> PreparedIntent | None:
        eligible = await self.eligible()
        if eligible is None:
            await self.close()
            return None
        scope, texts, sources = eligible
        expected = fingerprint(self.stage, scope, texts, sources)
        if self.task is not None:
            task, self.task = self.task, None
            candidate = await task
            if isinstance(candidate, PreparedIntent):
                current = await self.eligible()
                if (
                    current is not None
                    and fingerprint(self.stage, *current) == candidate.input_digest
                ):
                    return candidate
            return None
        # A completed pure assessment can survive failure of later local preparation.
        # Reuse requires the exact immutable input, configuration and unadmitted scope.
        current_run = await self.stage.driver.runs.get(self.stage.run.id)
        for phase in reversed(current_run.phases):
            receipt = phase.details.get("preparation_receipt")
            if (
                phase.phase == "intent"
                and phase.status == "completed"
                and phase.intent is not None
                and isinstance(receipt, dict)
                and receipt.get("format") == "zeek.intent-preparation/1"
                and receipt.get("input_digest") == expected
            ):
                candidate = PreparedIntent(
                    scope,
                    phase.intent,
                    TaskConstraintProposal.model_validate(receipt["proposal"]),
                    expected,
                )
                await self.stage.record_phase(
                    PhaseSummary(
                        phase="intent",
                        iteration=self.stage.run.generation - 1,
                        status="completed",
                        reason=phase.intent.reason,
                        intent=phase.intent,
                        details={
                            "source": "saved_preparation",
                            "preparation_receipt": candidate.receipt(),
                        },
                    )
                )
                return candidate
        return None

    async def close(self) -> None:
        if self.task is not None:
            task, self.task = self.task, None
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@asynccontextmanager
async def preparing_intent(stage: "IntentStage | None", *, enabled: bool) -> "AsyncIterator[None]":
    try:
        if stage is not None and enabled:
            await stage.preparation.start()
        yield
    finally:
        if stage is not None:
            await stage.preparation.close()
