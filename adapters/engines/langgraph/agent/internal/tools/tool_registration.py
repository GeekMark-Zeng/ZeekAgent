"""Advertise native capabilities in deterministic order under the invocation's frozen limits."""

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import Field, field_validator

from zeekagent.adapters.engines.langgraph.agent.internal.planning.coordination_reports import (
    register_report_tool,
)
from zeekagent.adapters.engines.langgraph.agent.internal.planning.skill_context import (
    UseSkillInput,
)
from zeekagent.adapters.engines.langgraph.execution.api.external_reads import READ_NAMES
from zeekagent.adapters.engines.langgraph.execution.api.external_writes import EXTERNAL_WRITE_NAMES
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.human_tools import AskUserInput
from zeekagent.adapters.storage.api.handoff_reads import HandoffReader
from zeekagent.domain.content_search import ContentSearchInput
from zeekagent.domain.encoded_files import EncodedReadFileInput, EncodedWriteFileInput
from zeekagent.domain.file_tools import (
    BatchedEditFileInput,
    DeleteDirectoryInput,
    DeleteFileInput,
)
from zeekagent.domain.git_tools import GitDiffInput, GitLogInput, GitStatusInput
from zeekagent.domain.hyper_handoffs import ListHandoffsInput, ReadHandoffInput
from zeekagent.domain.models import StrictModel
from zeekagent.domain.processes import (
    GetProcessInput,
    ScopedShellInput,
    StopProcessInput,
)
from zeekagent.domain.web_tools import ReadArtifactInput, WebFetchInput, WebSearchInput
from zeekagent.domain.working_copies import WorkingCopy
from zeekagent.security.task_read_scope import single_admitted_file

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )

PathArgument = Annotated[str, Field(min_length=1, max_length=4096)]


class ListDirectoryInput(StrictModel):
    path: PathArgument = "."
    limit: Annotated[int, Field(strict=True, ge=1, le=1000)] = 200


class SearchFilesInput(StrictModel):
    pattern: Annotated[str, Field(min_length=1, max_length=1024)]
    limit: Annotated[int, Field(strict=True, ge=1, le=1000)] = 200

    @field_validator("pattern")
    @classmethod
    def single_positive_pattern(cls, value: str) -> str:
        if value.startswith(("!", "#")) or any(char in value for char in "\r\n\x00"):
            raise ValueError("Use one positive gitwildmatch pattern.")
        return value


class ScopedSearchFilesInput(SearchFilesInput):
    path: PathArgument = "."


async def register_capabilities(host: "FileToolMiddleware") -> None:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.context_tools import (
        register_context_tool,
    )

    host.feedback.register()
    register_context_tool(host)
    if (
        host.run.execution_limit
        and not host.configuration.task_binding
        and not host.configuration.parent_agent_binding
    ):
        handoffs = HandoffReader(host.web.artifacts, host.run, host.observer.invocation_id)
        register_report_tool(host)
        if await handoffs.available():

            async def list_handoffs(call: FileMutationCall, arguments: dict[str, Any]) -> Any:
                return await handoffs.listing(ListHandoffsInput.model_validate(arguments))

            async def read_handoff(call: FileMutationCall, arguments: dict[str, Any]) -> Any:
                return await handoffs.read(ReadHandoffInput.model_validate(arguments))

            for name, handler, handoff_schema, help_text in (
                (
                    "list_handoffs",
                    list_handoffs,
                    ListHandoffsInput,
                    "List immutable files delivered to this work item. "
                    "Pass next_cursor as after to read the next page.",
                ),
                (
                    "read_handoff",
                    read_handoff,
                    ReadHandoffInput,
                    "Read a delivered file by its handoff ID. "
                    "UTF-8 offsets count characters. Base64 offsets count bytes.",
                ),
            ):
                host.catalog.register(
                    handler=handler,
                    name=name,
                    description=help_text,
                    args_schema=handoff_schema,
                )
    if host.mcp is not None:
        for binding in host.configuration.mcp_tools:
            host.catalog.register_mcp(host.mcp, binding)
    if host.skill_context is not None and host.configuration.skills:

        async def load_skill(call: FileMutationCall, arguments: dict[str, Any]) -> Any:
            assert host.skill_context is not None
            return await host.skill_context.load(arguments["name"])

        skills = host.configuration.skills
        names = [
            definition.get("name") if isinstance(definition, dict) else None
            for definition in (skill.get("definition") for skill in skills)
        ]
        first = names[0]
        example = first if isinstance(first, str) and names.count(first) == 1 else skills[0]["id"]
        host.catalog.register(
            handler=load_skill,
            name="use_skill",
            description="Load an available skill's complete instructions and resource "
            "paths. This does not grant tool permissions.",
            args_schema=UseSkillInput,
            examples=[{"name": str(example)}],
        )
    for name, description, web_schema in (
        (
            "read_artifact",
            "Read owned immutable text or an image with a vision-capable model. "
            "Image reads return the original pixels; omit offset and max_chars for images. "
            "Inspect saved screenshots by artifact_id instead of rerunning browser actions. "
            "Without max_chars, return up to 16384 characters. Follow next_offset for the "
            "rest; use explicit offset and max_chars for a smaller selected passage.",
            ReadArtifactInput,
        ),
        (
            "web_fetch",
            "Fetch one HTTP(S) page after target authorization. Redirect targets "
            "are authorized separately. Returns bounded text and a complete artifact. "
            "allow_private requests one-time approval for private network access.",
            WebFetchInput,
        ),
        (
            "web_search",
            "Search the web using configured Tavily or Brave credentials. "
            "Returns bounded results, provider usage, and a complete JSON artifact.",
            WebSearchInput,
        ),
    ):
        host.catalog.register(
            name=name,
            description=description,
            args_schema=web_schema,
        )
    host.catalog.register(
        name="ask_user",
        description="Ask the user a question and durably wait for a textual answer. "
        "Options are suggestions; a free-text answer is allowed.",
        args_schema=AskUserInput,
    )


def register_external_paths(host: "FileToolMiddleware") -> None:
    host.external_writes.register()
    for name, read_schema in (
        ("read_file", EncodedReadFileInput),
        ("list_directory", ListDirectoryInput),
        ("search_files", ScopedSearchFilesInput),
        ("search_content", ContentSearchInput),
    ):
        host.catalog.register(
            name=name,
            description="Read an absolute local path within granted scope."
            " Outside access can require review. "
            "Search patterns use path as root. "
            "read_file also accepts declared skill:// resources.",
            args_schema=read_schema,
            external_paths=True,
        )


def register_workspace_tools(host: "FileToolMiddleware", copy: WorkingCopy) -> None:
    definitions: list[tuple[str, str, type[StrictModel]]] = [
        (
            "read_file",
            (
                "Read UTF-8 text by one-based lines (start_line=1). Without max_lines, "
                "finish a small file within 2000 lines and the output byte limit, otherwise "
                "return up to 200 lines. Explicit max_lines selects a page. "
                "For text, omit offset, max_bytes and expected_digest; these are binary-only. "
                "Use encoding=base64 for raw bytes (offset=0, max_bytes=32768). "
                "Use only the selected pagination mode. Base64 pages return the whole-file "
                "digest; pass it as expected_digest on later pages to detect changed files."
            ),
            (EncodedReadFileInput),
        ),
        (
            "list_directory",
            "List direct children of a session copy directory.",
            ListDirectoryInput,
        ),
        (
            "search_files",
            "Find copy files by gitwildmatch pattern, respecting nested gitignore.",
            (ScopedSearchFilesInput),
        ),
    ]
    definitions.append(
        (
            "search_content",
            "Search text inside the copy and local gitignore scope. Defaults to literal "
            "matching: set regex=true for alternation (a|b), anchors or other regular "
            "expressions; without it, | and other metacharacters are literal text. "
            "Regex and case-insensitive modes require ripgrep. "
            "Results are bounded line previews.",
            ContentSearchInput,
        )
    )
    definitions.append(
        (
            "write_file",
            "Create UTF-8 text (default) or raw bytes using encoding=base64 and "
            "canonical standard Base64 content. Overwrite with the whole-file "
            "expected_digest from read_file; null requires an absent file. "
            "To reuse exact existing bytes, omit content and provide source_path plus "
            "its current source_digest instead; source read permission is required. "
            "Source and destination are relative keys in this invocation's permitted view. "
            "Parents are created. Decoded content is limited to 4 MiB or the "
            "configured lower file limit.",
            EncodedWriteFileInput,
        )
    )
    definitions.append(
        (
            "delete_directory",
            "Recursively delete a child directory in the session copy. "
            "Its complete contents are captured and rechecked before deletion. "
            "Optional expected_digest checks a known directory inventory; "
            "Git metadata, links, special files, and the copy root are rejected.",
            DeleteDirectoryInput,
        )
    )
    definitions.extend(
        [
            (
                "edit_file",
                (
                    "Apply exact UTF-8 edits to one file with one expected_digest. "
                    "Prefer edits=[{old_text,new_text,replace_all?}, ...] for multiple "
                    "changes: edits apply in order in memory, then commit once; any "
                    "failed match rejects the entire batch. Each match must be unique "
                    "unless that edit sets replace_all=true. Use a one-element edits "
                    "array for a single replacement. Use the digest "
                    "from the latest read or successful write/edit receipt. Never send "
                    "separate edits to the same file with the same stale digest. Include "
                    "enough exact surrounding text to make each target unique; a conflict "
                    "reports match positions and leaves the file and digest unchanged."
                ),
                (BatchedEditFileInput),
            ),
            (
                "delete_file",
                "Delete one regular file using its current digest. Directories are not supported.",
                DeleteFileInput,
            ),
        ]
    )
    if copy.kind == "worktree":
        definitions.extend(
            [
                (
                    "git_status",
                    "Read the session copy's Git index/worktree status. Two-character "
                    "status codes use Git porcelain v1. Paths are literal; output is bounded.",
                    GitStatusInput,
                ),
                (
                    "git_diff",
                    "Read a bounded tracked-file diff in the session copy against HEAD "
                    "(default), the index (unstaged), or HEAD versus index (staged). Untracked "
                    "content is excluded. External diff and text converters are disabled.",
                    GitDiffInput,
                ),
                (
                    "git_log",
                    "Read local commit summaries from the session copy's detached HEAD. "
                    "Use a literal path to filter, and limit/skip to page. Pass the returned "
                    "head as expected_head on later pages. No network access.",
                    GitLogInput,
                ),
            ]
        )
    definitions.append(
        (
            "run_shell",
            "Run a noninteractive command in the session's selected execution backend. "
            "Choose exactly one command form: program plus argv for direct execution "
            '(for example {"program":"node","argv":["--check","src/app.js"],'
            '"write_paths":[]}), '
            "or command for "
            "shell text. argv contains arguments only, never the program name; "
            "do not supply argv alone or combine command with program. "
            "program must resolve to an executable, not a shell alias or cmdlet. "
            "Prefer file tools for directory listings and file reads; use command for "
            "actual shell syntax. "
            "On Windows builds, write_paths=[] runs in a disposable input snapshot and "
            "discards file effects, safely alongside developers. A finite write_paths list "
            "publishes only exact main-owned files after successful execution and conflict "
            "checks. Scoped commands are foreground, without network or host escalation. "
            "For project tests prefer run_validation directly when available. A completed "
            "scoped command already has a real process receipt; do not repeat the same "
            "covered check just to obtain another receipt type. The verification pipeline "
            "rechecks its inputs, ownership, environment, permissions and coverage. "
            "Omit write_paths for exclusive whole-workspace execution. "
            + (
                "Native workspace access uses a filesystem boundary and no network. "
                "For necessary host access, use sandbox_permissions=require_escalated "
                "with a concrete justification for exact-command review. Isolated "
                "containers use network_targets and cannot escalate to host execution. "
            )
            + "stdout/stderr are streamed "
            "and saved as artifacts; background returns a managed process ID. "
            "Timeout defaults to the run's tool limit; descendants stop with their owner.",
            (ScopedShellInput),
        )
    )
    definitions.extend(
        [
            (
                "get_process",
                "Inspect a process owned by this run, with bounded output previews. "
                "Optionally wait up to 30 seconds without stopping the process.",
                GetProcessInput,
            ),
            (
                "stop_process",
                "Stop an owned process tree; its output and final status remain available.",
                StopProcessInput,
            ),
        ]
    )
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.git_tools import GitTools

    GitTools(host).register(copy)
    admitted_file = single_admitted_file(host.configuration.task_binding)
    for name, description, schema in definitions:
        if name == "write_file":
            description += (
                " Without expected_digest this is CREATE ONLY and fails if the file exists. "
                "For overwrite, use the digest from the latest read or successful write/edit "
                "receipt; do not reread solely for a digest already returned in a receipt."
            )
        if name in EXTERNAL_WRITE_NAMES:
            description += (
                " Use relative paths for the session copy. Absolute external paths "
                "require full ceilings and may need review; managed originals and "
                "service data are excluded."
            )
        if name in READ_NAMES:
            description += (
                " Paths are relative to this task's snapshot root. Omit the workspace name."
                if host.read_view is not None
                else " Paths can be relative to the copy or explicit absolute local paths."
            )
        host.catalog.register(
            name=name,
            description=description,
            args_schema=schema,
            examples=[{"path": admitted_file}] if name == "read_file" and admitted_file else None,
        )
