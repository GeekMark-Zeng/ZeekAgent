"""Structured task failures returned without crossing an execution boundary."""

from typing import Any

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.failure_diagnostics import (
    StructuredStageFailure,
)
from zeekagent.domain.models import Diagnostic


class TaskModelFailure(StructuredStageFailure):
    def __init__(self, diagnostic: Diagnostic, result: dict[str, Any] | None = None) -> None:
        super().__init__(diagnostic)
        self.result = result or {}
        self.invocation_id = self.result.get("invocation_id")
