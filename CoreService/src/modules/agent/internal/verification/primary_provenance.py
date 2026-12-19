"""Scoped initial inventory and journal facts for current verification proposals."""

from typing import TYPE_CHECKING, Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.modules.agent.internal.verification.verification_delta import (
    empty_starting_trees,
    review_start,
)
from zeekagent.modules.storage.api.verification_history import operation_scope_counts

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware
    from zeekagent.modules.agent.internal.verification.verification_graph import VerificationState


async def recorded_scope(parent: "FileToolMiddleware", roots: set[str]) -> dict[str, int] | None:
    copy = await parent.copy()
    if copy is None or copy.workspace_id != parent.configuration.workspace_id:
        return None
    async with parent.journal.database.engine.connect() as connection:
        return await operation_scope_counts(
            connection,
            run_id=parent.run.id,
            generation=parent.run.generation,
            copy=copy,
            roots=roots,
        )


async def primary_start(
    parent: "FileToolMiddleware",
    state: "VerificationState",
    before: FileManifest,
    current: dict[str, Any],
    changed: list[str],
) -> dict[str, Any] | None:
    from zeekagent.modules.agent.internal.runtime.task_scope_guard import current_scope

    known = state.get("empty_starting_trees")
    if (
        not known
        or state["baseline"].get("input_paths") is not None
        or current.get("input_paths") is not None
        or parent.read_view is not None
        or parent.configuration.workflow_parent
        or parent.configuration.replay_preview_id is not None
        or not any(tool.name == "list_directory" for tool in parent.tools)
    ):
        return None
    empty = set(known).intersection(empty_starting_trees(before, changed))
    if not empty:
        return None
    scope = await current_scope(parent)
    if not scope or scope.pending or not scope.restrictions:
        return None
    grants = [
        {"kind": "subtree", "path": root}
        for root in sorted(empty)
        if scope.permits(root, "create", recursive=True, fold_exclusions=True)
    ]
    start = review_start(state["baseline"], current, sorted(empty), grants)
    if not start:
        return None
    return await with_recorded_operations(parent, start, require_listing=True)


async def reviewer_start(
    parent: "FileToolMiddleware", state: "VerificationState", read_paths: list[dict[str, str]]
) -> dict[str, Any] | None:
    start = review_start(
        state["baseline"], state["snapshot"], state.get("empty_starting_trees", []), read_paths
    )
    if (
        not start
        or state["baseline"].get("input_paths") is not None
        or state["snapshot"].get("input_paths") is not None
        or parent.read_view is not None
        or parent.configuration.workflow_parent
        or parent.configuration.replay_preview_id is not None
        or parent.configuration.execution_scope_id not in (None, parent.run.id)
        or not any(tool.name == "list_directory" for tool in parent.tools)
    ):
        return start
    return await with_recorded_operations(parent, start, require_listing=False)


async def with_recorded_operations(
    parent: "FileToolMiddleware", start: dict[str, Any], *, require_listing: bool
) -> dict[str, Any] | None:
    """Only enrich verified roots. Existing reviewer grants can still show the initial tree."""
    for path in start["empty_captured_subtrees"]:
        try:
            await parent.authorize("list_directory", {"path": path})
        except ServiceError as exc:
            if exc.code == ErrorCode.PERMISSION_DENIED:
                return None if require_listing else start
            raise
    counts = await recorded_scope(parent, set(start["empty_captured_subtrees"]))
    if counts:
        start["recorded_operations"] = {
            **counts,
            "scope": "All recorded edit targets and validation inputs of this run are inside "
            "these subtrees. Counts do not establish test success, all reads or acceptance.",
        }
    return start
