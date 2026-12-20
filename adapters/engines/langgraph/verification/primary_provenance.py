"""Scoped initial inventory and journal facts for current verification proposals."""

from typing import TYPE_CHECKING, Any

from zeekagent.adapters.engines.langgraph.verification.verification_delta import (
    initial_subtrees,
    review_start,
)
from zeekagent.adapters.storage.api.delivery_context import RunDeliveryQueries
from zeekagent.adapters.storage.api.verification_history import operation_scope_counts
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )
    from zeekagent.adapters.engines.langgraph.verification.verification_graph import (
        VerificationState,
    )


async def dispatched_workspace(parent: "FileToolMiddleware") -> dict[str, Any] | None:
    """Expose the same verified dispatch to review and repair, without the host location."""
    limit = getattr(parent.run, "execution_limit", None)
    if not limit or not limit.source_passages_verified:
        return None
    binding = await RunDeliveryQueries(parent.journal.database).registered_workspace(parent.run)
    if not binding or not binding.get("dispatch_receipt"):
        return None
    return {key: binding[key] for key in ("name", "work_item_id", "dispatch_receipt")}


async def recorded_scope(
    parent: "FileToolMiddleware", roots: set[str], current_files: dict[str, str] | None = None
) -> dict[str, int] | None:
    copy = await parent.copy()
    if copy is None or copy.workspace_id != parent.configuration.workspace_id:
        return None
    async with parent.journal.database.engine.connect() as connection:
        return await operation_scope_counts(
            connection,
            run_id=parent.run.id,
            generation=parent.run.generation,
            session_id=parent.run.session_id,
            copy=copy,
            roots=roots,
            current_files=current_files,
        )


async def primary_start(
    parent: "FileToolMiddleware",
    state: "VerificationState",
    before: FileManifest,
    after: FileManifest,
    current: dict[str, Any],
    changed: list[str],
) -> dict[str, Any] | None:
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard import (
        current_scope,
    )

    known = state.get("empty_starting_trees", [])
    missing = state.get("absent_starting_trees", [])
    if (
        not (known or missing)
        or state["baseline"].get("input_paths") is not None
        or current.get("input_paths") is not None
        or parent.read_view is not None
        or parent.configuration.workflow_parent
        or parent.configuration.replay_preview_id is not None
        or not any(tool.name == "list_directory" for tool in parent.tools)
    ):
        return None
    present, absent = initial_subtrees(before, changed)
    empty = set(known).intersection(present)
    unseen = set(missing).intersection(absent)
    if not empty and not unseen:
        return None
    scope = await current_scope(parent)
    if not scope or scope.pending or not scope.restrictions:
        return None
    grants = [
        {"kind": "subtree", "path": root}
        for root in sorted(empty | unseen)
        if scope.permits(root, "create", recursive=True, fold_exclusions=True)
    ]
    start = review_start(state["baseline"], current, sorted(empty), grants, sorted(unseen))
    if not start:
        return None
    return await with_recorded_operations(parent, start, after, require_listing=True)


async def reviewer_start(
    parent: "FileToolMiddleware",
    state: "VerificationState",
    read_paths: list[dict[str, str]],
    after: FileManifest,
) -> dict[str, Any] | None:
    start = review_start(
        state["baseline"],
        state["snapshot"],
        state.get("empty_starting_trees", []),
        read_paths,
        state.get("absent_starting_trees", []),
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
    return await with_recorded_operations(parent, start, after, require_listing=False)


async def with_recorded_operations(
    parent: "FileToolMiddleware",
    start: dict[str, Any],
    after: FileManifest,
    *,
    require_listing: bool,
) -> dict[str, Any] | None:
    """Only enrich verified roots. Existing reviewer grants can still show the initial tree."""
    roots = set(start.get("empty_captured_subtrees", [])) | set(
        start.get("absent_from_capture", [])
    )
    for path in sorted(roots):
        try:
            await parent.authorize("list_directory", {"path": path})
        except ServiceError as exc:
            if exc.code == ErrorCode.PERMISSION_DENIED:
                return None if require_listing else start
            raise
    if workspace := await dispatched_workspace(parent):
        start["registered_workspace"] = workspace
    current_files = (
        {item.path: item.digest for item in after.files if item.path.partition("/")[0] in roots}
        if roots and not start.get("absent_from_capture")
        else None
    )
    counts = await recorded_scope(parent, roots, current_files)
    if counts:
        targets = "edit targets and validation inputs"
        if "file_reads" in counts:
            targets = "edit targets, validation inputs, direct file reads, listings and searches"
        projection = (
            " Some commands started at the root of an isolated read-only snapshot "
            "with only scoped inputs."
            if counts.get("isolated_root_validations")
            else ""
        )
        if counts.get("created_and_traced_files"):
            projection += (
                " Every captured file under the initially empty roots was created directly "
                "from supplied text in this run. Subsequent edits link by digest to the "
                "reviewed bytes. This supports a fresh build within the requested scope. "
                "Evaluate any explicit originality requirement separately."
            )
        start["recorded_operations"] = {
            **counts,
            "scope": f"All recorded {targets} of this run are inside "
            f"these subtrees.{projection} "
            "Counts do not establish test success, all reads or acceptance.",
        }
    return start


def record_start(
    initial: "VerificationState",
    baseline: dict[str, Any],
    snapshot: dict[str, Any],
    before: FileManifest,
    changed: list[str],
) -> None:
    # A resumed cursor cannot supply its own provenance. Reuse the verified inventory.
    full = (
        initial["baseline"] == baseline
        and baseline.get("input_paths") is None
        and snapshot.get("input_paths") is None
    )
    initial["empty_starting_trees"], initial["absent_starting_trees"] = (
        initial_subtrees(before, changed) if full else ([], [])
    )
