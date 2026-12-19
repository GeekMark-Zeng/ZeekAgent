"""Describe only validation backends that enforce the frozen execution boundary."""

from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import SystemMessage
from langchain_core.tools import BaseTool

from zeekagent.domain.models import Diagnostic

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def apply_validation_capability(
    source: "FileToolMiddleware", request: ModelRequest[Any], platform: str
) -> ModelRequest[Any]:
    source.observer.context_diagnostics = [
        item
        for item in source.observer.context_diagnostics
        if item.code != "validation_unavailable"
    ]
    configuration = source.configuration
    if not any(
        isinstance(tool, BaseTool) and tool.name in {"run_validation", "run_browser"}
        for tool in request.tools
    ):
        return request
    if platform == "win32" and configuration.execution_mode == "trusted_local":
        return request
    message = (
        "Snapshot validation is unavailable on this execution backend. Do not call run_validation "
        "or retry it through an expert. The main agent may run authorized workspace checks using "
        "run_shell after all active writers settle, if that tool is available. Child agents must "
        "report the missing capability to the main agent. Keep verification requirements intact; "
        "if the required check cannot run, report it as blocked. This does not grant host access."
    )
    source.observer.context_diagnostics.append(
        Diagnostic(code="validation_unavailable", severity="warning", message=message)
    )
    original = request.system_message
    blocks: list[Any] = list(original.content_blocks) if original is not None else []
    blocks.append({"type": "text", "text": message})
    return request.override(
        tools=[
            tool
            for tool in request.tools
            if not isinstance(tool, BaseTool) or tool.name not in {"run_validation", "run_browser"}
        ],
        system_message=SystemMessage(
            content=blocks, additional_kwargs=dict(original.additional_kwargs) if original else {}
        ),
    )
