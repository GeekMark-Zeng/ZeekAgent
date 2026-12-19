"""Admit only acceptance trees and observed dependency files to formal workers."""

import re
from collections.abc import Sequence
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.storage.api.verification_inputs import (
    observed_verification_files,
    replay_verification_targets,
)
from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.task_constraints import ScopeTarget

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


ROOT_README = re.compile(
    r"(?<![a-z0-9_./\\-])(?:\./)?(readme(?:\.[a-z0-9]+)*)(?![a-z0-9_/\\-])",
    re.IGNORECASE,
)
README_VARIANTS = {"readme.md", "readme.markdown", "readme.rst", "readme.txt"}


async def verification_read_paths(
    parent: "FileToolMiddleware",
    changed: list[str],
    snapshot: dict[str, Any],
    reusable: dict[str, dict[str, Any]],
    *,
    replay_invocation_ids: list[str] | None = None,
    required_files: frozenset[str] = frozenset(),
    assigned: Sequence[AssignedOutcome] = (),
) -> tuple[list[dict[str, str]], list[str]]:
    """A changed top-level unit stays complete; unrelated units never enter discovery.

    Reads by the owner and its accepted tasks can admit exact shared dependencies.
    A root listing, prose path or broad command snapshot cannot grant the whole workspace.
    Missing dependencies remain a coordination obligation, not an automatic scope expansion.
    """
    manifest = await PipelineSnapshots(parent).manifest(snapshot)
    files = {entry.path for entry in manifest.files}
    directories = set(manifest.directories)
    selected: dict[str, ScopeTarget] = {}
    if (
        parent.configuration.replay_preview_id is not None
        and parent.configuration.execution_scope_id is None
        and replay_invocation_ids
    ):
        # A new verdict still needs current evidence and live authorization. Only the
        # checkpoint's admitted task inputs survive; prose dependencies grant nothing.
        for target in await replay_verification_targets(
            parent.journal.database,
            parent.configuration.replay_preview_id,
            parent.run.session_id,
            replay_invocation_ids,
        ):
            selected[target.path] = target
    for path in changed:
        validate_snapshot_path(path)
        root, separator, _ = path.partition("/")
        selected[root] = ScopeTarget(kind="subtree" if separator else "file", path=root)
    paths = await observed_verification_files(
        parent.journal.database,
        parent.run.session_id,
        parent.run.id,
        parent.run.generation,
        scope_id=parent.configuration.execution_scope_id,
    )
    for receipt in reusable.values():
        arguments = receipt.get("arguments", {})
        declared = arguments.get("input_paths", []) if isinstance(arguments, dict) else []
        paths.update(path for path in declared if isinstance(path, str) and path != ".")
    paths.update(files & required_files)
    limit = parent.run.execution_limit
    if assigned and limit is not None and limit.source_passages_verified:
        # Original assigned passages can explicitly require the project's root README.
        # It remains an exact file input even when unchanged during a verification follow-up.
        readmes = {
            match.group(1).casefold()
            for source in assigned
            for match in ROOT_README.finditer(source.local_text or source.text)
        }
        if "readme" in readmes:
            readmes.update(README_VARIANTS)
        paths.update(path for path in files if path.casefold() in readmes)
    for path in sorted(paths):
        validate_snapshot_path(path)
        if not any(target.matches(path) for target in selected.values()):
            selected[path] = ScopeTarget(
                kind="subtree" if path in directories else "file", path=path
            )
    instructions = {
        (directory / "AGENTS.md").as_posix()
        for target in selected.values()
        for directory in PurePosixPath(target.path).parents
    }
    for path in sorted(instructions & files):
        if not any(target.matches(path) for target in selected.values()):
            selected[path] = ScopeTarget(kind="file", path=path)
    source_paths = sorted(
        set(changed)
        | {path for path in files if any(target.matches(path) for target in selected.values())}
    )
    targets = [
        target.model_dump(mode="json")
        for _, target in sorted(selected.items())
        if any(target.matches(path) for path in files | directories)
    ]
    return targets, source_paths
