"""Retain an admitted goal when only its execution strategy changes."""

from typing import Any

from zeekagent.domain.pipeline import IntentDecision
from zeekagent.domain.runs import PhaseSummary
from zeekagent.runtime.intent import IntentStage


class HandoffIntentStage(IntentStage):
    async def analyze(self, state: dict[str, Any]) -> dict[str, Any]:
        from zeekagent.runtime.task_constraint_intent import pending_scope

        if await pending_scope(self) is not None:
            return await super().analyze(state)
        saved = self.configuration.handoff_context.get("intent")
        if not isinstance(saved, dict):
            return await super().analyze(state)
        decision = IntentDecision.model_validate(saved)
        await self.driver.journal.phase(
            self.run.id,
            self.run.generation,
            PhaseSummary(
                phase="intent",
                status="skipped",
                intent=decision,
                reason="The accepted goal continues after a strategy handoff.",
                details={"source": "mode_handoff"},
            ),
        )
        return {"intent": decision.model_dump(mode="json")}
