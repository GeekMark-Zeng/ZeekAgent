"""Compare execution inputs without treating display metadata as configuration."""

from typing import Any

from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.runs import TurnCreate
from zeekagent.persistence.resource_scope import require_workspace


async def preparation_inputs(
    connection: AsyncConnection, session: RowMapping, request: TurnCreate
) -> dict[str, Any]:
    values = {
        name: session[name]
        for name in (
            "workspace_id",
            "working_copy_id",
            "execution_mode",
            "reasoning_effort",
            "permission_level",
            "context_epoch",
        )
    }
    values["mode"] = request.mode or session["default_agent"]
    values["model_ref"] = (
        request.model_ref if "model_ref" in request.model_fields_set else session["model_ref"]
    )
    if session["workspace_id"] is not None:
        workspace = await require_workspace(connection, session["workspace_id"])
        values["workspace"] = {
            name: workspace[name]
            for name in ("canonical_root", "root_identity", "configuration_version")
        }
    return values
