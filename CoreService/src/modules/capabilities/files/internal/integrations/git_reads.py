"""Bounded status, diff, and log projections for a session's Git copy."""

from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.git_tools import GitDiffInput, GitLogInput, GitStatusInput
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.capabilities.files.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.internal.integrations.git_read_view import (
    isolated_view,
    unavailable,
)


def preview(data: bytes, limit: int = 48 * 1024) -> tuple[str, bool]:
    selected = data[:limit]
    if len(data) > limit:
        selected = selected[: selected.rfind(b"\n") + 1] if b"\n" in selected else b""
    return selected.decode("utf-8", errors="replace"), len(selected) < len(data)


class GitReads:
    def __init__(self, files: ReadOnlyFiles, *, workspace: bool = False) -> None:
        self.files = files
        self.workspace = workspace

    def execute(
        self, name: str, arguments: dict[str, Any], control: CaptureControl
    ) -> dict[str, Any]:
        schemas: dict[str, type[GitStatusInput] | type[GitDiffInput] | type[GitLogInput]] = {
            "git_status": GitStatusInput,
            "git_diff": GitDiffInput,
            "git_log": GitLogInput,
        }
        request = schemas[name].model_validate(arguments)
        self.files.target(request.path)
        scope = ["--", "./" + request.path] if request.path != "." else ["--", "."]
        with isolated_view(self.files, control, workspace=self.workspace) as view:
            result: dict[str, Any] = {
                "path": request.path,
                "head": view.head,
                "scope": "workspace" if self.workspace else "session_copy",
            }
            if self.workspace:
                result["branch"] = view.branch
            if isinstance(request, GitStatusInput):
                raw = view.run(
                    [
                        "status",
                        "--porcelain=v1",
                        "-z",
                        "--untracked-files=all",
                        "--ignored=no",
                        "--no-renames",
                        *scope,
                    ],
                    control,
                )
                entries: list[dict[str, str]] = []
                truncated = False
                size = 0
                for record in raw.split(b"\0"):
                    if not record:
                        continue
                    if len(record) < 4 or record[2:3] != b" ":
                        raise unavailable("Git returned an invalid status record.")
                    try:
                        item = {
                            "status": record[:2].decode("ascii"),
                            "path": record[3:].decode("utf-8"),
                        }
                    except UnicodeDecodeError:
                        raise unavailable("Git status paths must be UTF-8.") from None
                    size += len(canonical_json({**item}).encode("utf-8"))
                    if len(entries) >= request.limit or size > 48 * 1024:
                        truncated = True
                        break
                    entries.append(item)
                result.update(entries=entries, truncated=truncated)
            elif isinstance(request, GitDiffInput):
                comparison = {
                    "head": [view.head],
                    "unstaged": [],
                    "staged": ["--cached", view.head],
                }[request.comparison]
                raw = view.run(
                    [
                        "diff",
                        "--no-ext-diff",
                        "--no-textconv",
                        "--no-color",
                        "--no-renames",
                        "--ignore-submodules=all",
                        "--src-prefix=a/",
                        "--dst-prefix=b/",
                        f"--unified={request.context_lines}",
                        *comparison,
                        *scope,
                    ],
                    control,
                )
                text, truncated = preview(raw)
                result.update(
                    diff=text,
                    truncated=truncated,
                    comparison=request.comparison,
                    includes_untracked=False,
                )
            else:
                if request.expected_head is not None and request.expected_head != view.head:
                    raise ServiceError(
                        ErrorCode.MERGE_CONFLICT,
                        "The history HEAD changed; restart pagination.",
                        409,
                    )
                raw = view.run(
                    [
                        "log",
                        "--no-show-signature",
                        "--no-decorate",
                        "--no-color",
                        f"--max-count={request.limit + 1}",
                        f"--skip={request.skip}",
                        "--format=%H%x00%P%x00%an%x00%aI%x00%s",
                        "-z",
                        view.head,
                        *(scope if request.path != "." else ["--"]),
                    ],
                    control,
                )
                fields = raw.removesuffix(b"\0").split(b"\0") if raw else []
                if len(fields) % 5:
                    raise unavailable("Git returned an invalid history record.")
                commits: list[dict[str, str]] = []
                size = 0
                truncated = False
                for start in range(0, len(fields), 5):
                    values = [
                        value.decode("utf-8", errors="replace")
                        for value in fields[start : start + 5]
                    ]
                    item = dict(
                        zip(
                            ("id", "parents", "author", "authored_at", "subject"),
                            values,
                            strict=True,
                        )
                    )
                    size += len(canonical_json({**item}).encode("utf-8"))
                    if len(commits) >= request.limit or size > 48 * 1024:
                        truncated = True
                        break
                    commits.append(item)
                next_skip = request.skip + len(commits) if truncated and commits else None
                unavailable_reason = "entry_too_large" if truncated and not commits else None
                if next_skip is not None and next_skip > 10000:
                    next_skip = None
                    unavailable_reason = "offset_limit"
                result.update(
                    commits=commits,
                    truncated=truncated,
                    next_skip=next_skip,
                    continuation_unavailable=unavailable_reason,
                )
        return result
