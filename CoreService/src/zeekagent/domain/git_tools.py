"""Read-only Git tool inputs; no caller-provided revisions or command options."""

from typing import Annotated, Literal

from pydantic import Field

from zeekagent.domain.file_tools import FilePath
from zeekagent.domain.models import StrictModel

GIT_READ_TOOLS = frozenset({"git_status", "git_diff", "git_log"})
GIT_WRITE_TOOLS = frozenset({"git_commit", "git_push", "git_pull"})


class GitWriteInput(StrictModel):
    branch: Annotated[str, Field(min_length=1, max_length=255)]
    expected_head: Annotated[str, Field(pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")]


class GitCommitInput(GitWriteInput):
    message: Annotated[str, Field(min_length=1, max_length=8192)]


class GitPullInput(GitWriteInput):
    remote: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]


class GitPushInput(GitPullInput):
    force: Annotated[bool, Field(strict=True)] = False


class GitStatusInput(StrictModel):
    path: FilePath = "."
    limit: Annotated[int, Field(strict=True, ge=1, le=1000)] = 200


class GitDiffInput(StrictModel):
    path: FilePath = "."
    comparison: Literal["head", "unstaged", "staged"] = "head"
    context_lines: Annotated[int, Field(strict=True, ge=0, le=20)] = 3


class GitLogInput(StrictModel):
    path: FilePath = "."
    limit: Annotated[int, Field(strict=True, ge=1, le=100)] = 20
    skip: Annotated[int, Field(strict=True, ge=0, le=10000)] = 0
    expected_head: Annotated[str, Field(pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")] | None = None
