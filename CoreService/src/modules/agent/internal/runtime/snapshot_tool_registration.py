"""Register managed snapshot checks without duplicating the file-tool implementation."""

from typing import TYPE_CHECKING, Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.agent.internal.runtime.validation_tools import (
    VALIDATION_DESCRIPTION,
    ValidationInput,
    ValidationTools,
)
from zeekagent.modules.execution.api.file_mutations import FileMutationCall

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware


def register_snapshot_tools(tools: "FileToolMiddleware") -> None:
    from zeekagent.domain.browser_revisions import BrowserScenarioInput
    from zeekagent.modules.agent.internal.runtime.browser_tools import (
        BROWSER_DESCRIPTION,
        execute_browser,
    )

    validation = ValidationTools(tools)

    async def run_validation(call: FileMutationCall, arguments: dict[str, Any]) -> Any:
        copy = await tools.copy()
        if copy is None or tools.files is None:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Validation requires a prepared workspace.", 403
            )
        return await validation.execute(arguments, copy, tools.files, call)

    async def run_browser(call: FileMutationCall, arguments: dict[str, Any]) -> Any:
        return await execute_browser(tools, arguments)

    for name, description, schema, handler in (
        ("run_validation", VALIDATION_DESCRIPTION, ValidationInput, run_validation),
        ("run_browser", BROWSER_DESCRIPTION, BrowserScenarioInput, run_browser),
    ):
        tools.catalog.register(
            handler=handler,
            name=name,
            description=description,
            args_schema=schema,
        )
