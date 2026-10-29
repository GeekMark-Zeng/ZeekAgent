"""Resolve unique existing file references only within an already restricted task."""

import os
import re
from pathlib import Path, PurePosixPath

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.task_constraints import ScopeAllow, TaskConstraintState
from zeekagent.modules.capabilities.files.api.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl


def mentioned_path(path: str, text: str) -> bool:
    normalized = text.replace("\\", "/")
    # Reject a parent guessed from a longer path, including prefix-similar directories.
    pattern = r"(?<![\w./:\-])" + re.escape(path) + r"(?:/)?(?:\.(?=$|\s))?(?![\w./:\-])"
    return re.search(pattern, normalized) is not None


def reference_labels(rule: ScopeAllow, texts: list[str]) -> set[str]:
    path = PurePosixPath(rule.path)
    labels = {path.name, path.stem} - {""}
    return {
        label
        for label in labels
        if any(
            re.search(
                r"(?<![A-Za-z0-9_./:\-])" + re.escape(label) + r"(?![A-Za-z0-9_./:\-])",
                text,
            )
            for text in texts
        )
    }


def narrowed_file_references(
    root: Path, state: TaskConstraintState, rules: list[ScopeAllow], texts: list[str]
) -> set[str]:
    if not state.restrictions:
        return set()
    candidates = {
        rule.path: reference_labels(rule, texts)
        for rule in rules
        if rule.kind == "file" and set(rule.operations) == {"write"}
    }
    candidates = {path: labels for path, labels in candidates.items() if labels}
    if not candidates:
        return set()
    try:
        files = ReadOnlyFiles(root)
        control = CaptureControl(5)
        # Any one existing restriction bounds discovery; all restrictions still filter matches.
        anchor = min(state.restrictions, key=lambda item: len(item.write_scope.allow))
        stack: list[tuple[str, str]] = [(rule.path, rule.kind) for rule in anchor.write_scope.allow]
        seen: set[str] = set()
        matches: dict[str, set[str]] = {path: set() for path in candidates}
        while stack:
            control.check()
            path, kind = stack.pop()
            if path in seen:
                continue
            seen.add(path)
            if len(seen) > files.max_entries or len(PurePosixPath(path).parts) > 64:
                return set()
            target = files.target(path)
            if not target.exists():
                continue
            if kind in {"subtree", "directory"}:
                stack.extend(files.entries(path, control))
                continue
            if kind != "file" or not target.is_file() or target.stat().st_nlink != 1:
                continue
            if not all(
                item.write_scope.permits(path, "write", fold_exclusions=os.name == "nt")
                for item in state.restrictions
            ):
                continue
            name = PurePosixPath(path)
            for proposed, labels in candidates.items():
                if labels & {name.name, name.stem}:
                    matches[proposed].add(path)
        return {path for path, found in matches.items() if found == {path}}
    except (OSError, ServiceError, TimeoutError, ValueError):
        # Uncertain discovery cannot supply path evidence or change execution authority.
        return set()


def ambiguous_question(texts: list[str]) -> str:
    if any(re.search(r"[\u3400-\u9fff]", text) for text in texts):
        return (
            "\u8bf7\u786e\u8ba4\u5141\u8bb8\u4fee\u6539\u7684\u6587\u4ef6\u6216\u76ee\u5f55"
            "\u7684\u5de5\u4f5c\u533a\u76f8\u5bf9\u8def\u5f84\uff0c\u4ee5\u53ca\u9700\u8981"
            "\u6392\u9664\u7684\u8def\u5f84\u3002\u5f53\u524d\u76ee\u6807\u65e0\u6cd5"
            "\u552f\u4e00\u786e\u5b9a\u3002"
        )
    return (
        "Please specify the exact workspace-relative files or directories that may change, "
        "and any exclusions. The proposed scope was ambiguous."
    )
