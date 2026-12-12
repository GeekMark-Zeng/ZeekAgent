"""Register the workspace-owned reporting tool for an eligible main invocation."""

from typing import TYPE_CHECKING, Any

from zeekagent.domain.hyper_inquiries import HyperWorkspaceReportInput
from zeekagent.modules.execution.api.file_mutations import FileMutationCall
from zeekagent.modules.execution.api.model_selection import UserCoordinatorModels
from zeekagent.modules.storage.api.hyperagent_reports import publish_workspace_report

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware


def register_report_tool(host: "FileToolMiddleware") -> None:
    name = "report_to_coordinator"

    async def report(call: FileMutationCall, arguments: dict[str, Any]) -> Any:
        body = HyperWorkspaceReportInput.model_validate(arguments)
        lookup = (
            await UserCoordinatorModels(host.resolver).load()
            if body.kind == "needs_decision"
            else None
        )
        return await publish_workspace_report(
            host.journal.database,
            host.run,
            host.observer.invocation_id,
            call.logical_key,
            body,
            lookup,
            shared_limit=host.settings.limits.concurrent_runs,
        )

    host.catalog.register(
        handler=report,
        name=name,
        args_schema=HyperWorkspaceReportInput,
        description="Send a concise shareable finding from this work item to its coordinator. "
        "Use needs_decision when a finding requires coordination. "
        "When findings establish this workspace's ongoing responsibility, include "
        "workspace_purpose and explain the evidence in the summary. "
        "The user decides whether to adopt it. "
        "Approval and formal verification use their own tools.",
    )
