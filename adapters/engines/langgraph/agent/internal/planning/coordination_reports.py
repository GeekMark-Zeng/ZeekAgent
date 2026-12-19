"""Register the workspace-owned reporting tool for an eligible main invocation."""

from typing import TYPE_CHECKING, Any

from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.runtime.execution.api.model_selection import UserCoordinatorModels
from zeekagent.adapters.storage.api.hyperagent_reports import publish_workspace_report
from zeekagent.domain.hyper_inquiries import HyperWorkspaceReportInput

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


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
        description="Share a new finding in the user's language. Your summary appears in chat. "
        "Lead with what changed or what you found, then the practical impact or next decision. "
        "Keep requested measurements, caveats and usable file names. Omit internal IDs, "
        "routing updates, repeated assignments and raw logs. Use needs_decision for a blocker "
        "requiring coordination. Say what is blocked and what choice would unblock it. "
        "When findings establish this workspace's ongoing responsibility, include "
        "workspace_purpose and explain the evidence in the summary. "
        "The user decides whether to adopt it. "
        "Approval and formal verification use their own tools.",
    )
