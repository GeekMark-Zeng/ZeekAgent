"""Build one verification path for all development strategies."""

from typing import Any

from langchain_core.language_models import BaseChatModel

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_executor import TaskExecutor
from zeekagent.adapters.engines.langgraph.verification.repair import RepairRunner
from zeekagent.adapters.engines.langgraph.verification.verification_stage import VerificationStage
from zeekagent.domain.pipeline import PipelineSettings


def assemble_verification(
    pipeline: PipelineSettings,
    delegation: TaskExecutor | None,
    model: BaseChatModel,
    middleware: list[Any],
) -> VerificationStage | None:
    verification_stage = None
    if pipeline.enabled and delegation:
        from zeekagent.adapters.engines.langgraph.verification.primary_collection import (
            PrimaryEvidenceCollector,
        )
        from zeekagent.adapters.engines.langgraph.verification.verification_execution import (
            VerificationExecutionRunner,
        )

        verification_stage = VerificationStage(
            delegation,
            pipeline.verification,
            RepairRunner(delegation.parent, model, middleware, delegation.tasks),
            VerificationExecutionRunner(delegation.parent, model, middleware),
            PrimaryEvidenceCollector(delegation.parent, model, middleware),
        )
    return verification_stage
