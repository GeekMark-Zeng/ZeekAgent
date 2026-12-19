"""Resolve owned scenario recipes without granting input scope or reusing failed evidence."""

from typing import TYPE_CHECKING, Any

from zeekagent.domain.browser_revisions import BrowserScenarioInput
from zeekagent.domain.browser_tools import BrowserScenario
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


async def resolve_browser_scenario(
    tools: "FileToolMiddleware", request: BrowserScenarioInput
) -> BrowserScenario:
    if request.reuse is None:
        return BrowserScenario.model_validate(request.model_dump(mode="json", exclude={"reuse"}))
    service = tools.processes
    call = tools.active_call.get()
    owner = (tools.run.id, tools.run.generation, tools.observer.invocation_id)
    if call is None:
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "A managed browser call is required.", 403)
    saved = await service.operations.find_run_operation(tools.run.id, call.logical_key)
    if saved is not None:
        if (
            saved.run_id,
            saved.generation,
            saved.invocation_id,
        ) != owner or saved.normalized_action.get("browser_request_digest") != content_digest(
            request.model_dump(mode="json")
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The browser call identity changed.", 409
            )
        # A checkpoint replay resolves the already frozen arguments, not a potentially
        # retired source process. ValidationTools still reconciles unknown effects.
        return BrowserScenario.model_validate(saved.normalized_action.get("browser_scenario"))
    process = await service.get(request.reuse.process_id)
    if (process.run_id, process.generation, process.invocation_id) != owner:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "Use a browser recipe owned by this execution.", 403
        )
    operation = await service.operations.get(process.operation_id)
    if (
        (operation.run_id, operation.generation, operation.invocation_id) != owner
        or operation.status != "succeeded"
        or process.status != "exited"
        or process.termination_reason not in {"completed", "error"}
        or operation.normalized_action.get("validation_backend") != "playwright_sdk"
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The browser recipe has no settled execution. Reconcile it before revision.",
            409,
        )
    source = BrowserScenario.model_validate(operation.normalized_action.get("browser_scenario"))
    if content_digest(source.model_dump(mode="json")) != request.reuse.digest:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The browser recipe digest does not match.", 409
        )
    if (
        source.engine,
        source.entry_path,
        source.input_paths,
        source.entry_mode,
        source.service,
    ) != (
        request.engine,
        request.entry_path,
        request.input_paths,
        request.entry_mode,
        request.service,
    ):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "A recipe revision must preserve engine, entry_path, input_paths, entry_mode "
            "and service. Use a new explicit calls list for a different scenario.",
            422,
        )
    value: dict[str, Any] = source.model_dump(mode="json")
    for replacement in request.reuse.replacements:
        if replacement.index >= len(source.calls):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                f"Browser calls index {replacement.index} is outside the original "
                f"{len(source.calls)} steps. Indices exclude automatic navigation.",
                422,
            )
        value["calls"][replacement.index]["arguments"] = replacement.arguments
    value["timeout_seconds"] = request.timeout_seconds
    # A replacement is still wire input. Resolve selectors only against the owned,
    # validated step list and freeze numeric arguments before preparing any action.
    resolved = BrowserScenarioInput.model_validate(value)
    return BrowserScenario.model_validate(resolved.model_dump(mode="json", exclude={"reuse"}))
