"""Register managed snapshot checks without duplicating the file-tool implementation."""

from typing import TYPE_CHECKING, Any

from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.verification.validation_tools import (
    VALIDATION_DESCRIPTION,
    SimValidationInput,
    ValidationInput,
    ValidationTools,
)
from zeekagent.domain.errors import ErrorCode, ServiceError

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def register_snapshot_tools(tools: "FileToolMiddleware") -> None:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.browser_tools import (
        BROWSER_DESCRIPTION,
        execute_browser,
    )
    from zeekagent.domain.browser_revisions import BrowserScenarioInput

    validation = ValidationTools(tools)
    policy = tools.configuration.harness
    command_schema = SimValidationInput if policy and policy.compact_sim else ValidationInput

    async def run_validation(call: FileMutationCall, arguments: dict[str, Any]) -> Any:
        copy = await tools.copy()
        if copy is None or tools.files is None:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Validation requires a prepared workspace.", 403
            )
        options = dict(arguments)
        fresh = options.pop("remeasure", False)
        return await validation.execute(options, copy, tools.files, call, remeasure=fresh)

    async def run_browser(call: FileMutationCall, arguments: dict[str, Any]) -> Any:
        return await execute_browser(tools, arguments)

    for name, description, schema, handler in (
        ("run_validation", VALIDATION_DESCRIPTION, command_schema, run_validation),
        ("run_browser", BROWSER_DESCRIPTION, BrowserScenarioInput, run_browser),
    ):
        tools.catalog.register(
            handler=handler,
            name=name,
            description=description,
            args_schema=schema,
        )
