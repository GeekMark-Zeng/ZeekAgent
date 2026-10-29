"""Record a main-agent proposal in its existing native tool message and checkpoint."""

import json
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.pipeline import PipelineSettings
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.verification_routes import VerificationSubmission
from zeekagent.modules.agent.internal.runtime.pipeline_snapshots import PipelineSnapshots
from zeekagent.modules.agent.internal.runtime.primary_verification import precheck_primary_receipts
from zeekagent.modules.agent.internal.runtime.steering_tasks import acceptance_revision
from zeekagent.modules.agent.internal.runtime.tool_observations import observed_calls
from zeekagent.modules.agent.internal.runtime.verification_routes import PROSE_SUFFIXES
from zeekagent.modules.execution.api.tool_contracts import create_runtime_tool

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware
    from zeekagent.modules.execution.api.file_mutations import FileMutationCall


def verification_ready(messages: list[Any], owner: dict[str, Any] | None = None) -> bool:
    """Keep the report schema out of implementation calls until relevant evidence exists."""
    ready = False
    unverified_runtime = False
    for name, arguments, message in observed_calls(messages, owner):
        if message.status != "success":
            continue
        if name == "submit_verification":
            ready = False
        elif name in {"write_file", "edit_file", "delete_file", "delete_directory"}:
            path = arguments.get("path", "")
            prose = name in {"write_file", "edit_file"} and (
                PurePosixPath(path).suffix.lower() in PROSE_SUFFIXES
            )
            unverified_runtime = unverified_runtime or not prose
            ready = prose and not unverified_runtime
        elif name in {"run_validation", "run_browser"}:
            try:
                result = json.loads(message.text)
            except ValueError:
                continue
            ready = (
                isinstance(result, dict)
                and result.get("exit_code") == 0
                and (result.get("termination_reason") == "completed")
            )
            if ready:
                unverified_runtime = False
    return ready


def advertise_verification_tools(
    request: ModelRequest[Any], source: "FileToolMiddleware"
) -> ModelRequest[Any]:
    owner = {
        "run_id": source.run.id,
        "generation": source.run.generation,
        "invocation_id": source.observer.invocation_id,
    }
    if verification_ready(list(request.messages), owner):
        return request
    return request.override(
        tools=[
            tool
            for tool in request.tools
            if not isinstance(tool, BaseTool) or tool.name != "submit_verification"
        ]
    )


def register_verification_tools(tools: "FileToolMiddleware") -> None:
    settings = PipelineSettings.model_validate(tools.configuration.pipeline)
    if (
        tools.configuration.task_binding is not None
        or not settings.enabled
        or not settings.verification.enabled
        or not settings.verification.automatic
        or settings.verification.checks
        or any(
            limit.allowed_tools is not None and "submit_verification" not in limit.allowed_tools
            for limit in tools.frozen.limits("frozen")
        )
    ):
        return

    async def submit(call: "FileMutationCall", arguments: dict[str, Any]) -> ToolMessage:
        request = VerificationSubmission.model_validate(arguments)
        snapshot = await PipelineSnapshots(tools).capture()
        if snapshot is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Stable verification inputs are unavailable. Settle active or unknown operations; "
                "do not repeat completed work. No delivery authority was issued.",
                409,
            )
        await precheck_primary_receipts(tools, request, snapshot)
        envelope = {
            "run_id": tools.run.id,
            "generation": tools.run.generation,
            "config_digest": tools.run.config_digest,
            "invocation_id": tools.observer.invocation_id,
            "acceptance_revision": await acceptance_revision(tools),
            "snapshot": snapshot,
            "submission": request.model_dump(mode="json"),
        }
        return ToolMessage(
            name="submit_verification",
            tool_call_id=call.tool_call_id,
            content=canonical_json(
                {
                    "status": "recorded",
                    "delivery_allowed": False,
                    "next": "For a bounded result with complete evidence, draft the concise final "
                    "answer now. The workflow rechecks inputs, receipts and review requirements "
                    "before publishing it. Otherwise hand off the exact remaining review scope. "
                    "Do not rerun successful unchanged checks or claim missing evidence passed.",
                }
            ),
            additional_kwargs={"zeek_verification_submission": envelope},
        )

    tools.external["submit_verification"] = submit
    tools.tools.append(
        create_runtime_tool(
            coroutine=tools.executor("submit_verification"),
            name="submit_verification",
            args_schema=VerificationSubmission,
            description="Submit primary-agent outcome evidence for a bounded acceptance unit. "
            "This tool is only for documentation, presentation or localized changes with all "
            "required current outcomes verified; cite successful run_validation/run_browser "
            "receipts for behavior. Rendered UI needs a passing browser assertion "
            "and screenshot in the cited receipt. Judge uncertainty against the requested scope; "
            "unchanged, unrequested platform limits are coverage notes, not new blockers. "
            "For new features, design changes, sensitive behavior, "
            "explicit independent review or uncertain coverage, return a natural handoff instead: "
            "the service already schedules independent review without this reporting call. "
            "This records data, never grants delivery or execution authority. "
            "Do not batch with file mutations or the checks whose receipts it cites; "
            "wait for their actual results first.",
        )
    )
