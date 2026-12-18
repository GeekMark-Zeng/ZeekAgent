"""Short help for built-in tools. Execution and detailed lookup use the original catalog."""

from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.tools import BaseTool

from zeekagent.modules.execution.api.task_read_scope import single_admitted_file

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware


# Keep rules that cannot be inferred from the parameter schema. Never replace a
# runtime-specific contract (MCP, a workflow, scoped verification or a specialist).
HELP = {
    "search_tools": (
        "Find permitted tools (e.g. run_shell, read_artifact). "
        "Use an exact name with load=true before calling "
        "it on the next turn. include_schema=true retrieves full help and examples, also "
        "for a nested action such as run_browser.browser_press_key. No grants or execution."
    ),
    "manage_context": (
        "Call alone. Inspect or use current group IDs and revision from runtime data. "
        "Archive/summarize settled results, pin needed sources, unpin or restore originals. "
        "Summaries are not evidence."
    ),
    "read_file": (
        "Read UTF-8 by 1-based lines. Omit max_lines for small files. "
        "Only for base64 use offset/max_bytes and pass expected_digest on subsequent pages."
    ),
    "list_directory": "List direct children of a directory.",
    "search_files": "Find files by one positive gitwildmatch pattern under path.",
    "search_content": "Search file contents under path. Literal by default; regex requires rg.",
    "write_file": (
        "Create with content or copy source_path with source_digest. For overwrite supply "
        "the latest whole-file expected_digest from read/write/edit. Omission means create only."
    ),
    "edit_file": (
        "Apply exact UTF-8 edits in order, atomically. Use the latest whole-file digest and "
        "one edits array per file. Each old_text must match once unless replace_all=true."
    ),
    "delete_file": "Delete one authorized regular file with its current whole-file digest.",
    "read_artifact": (
        "Read owned text by offset (follow next_offset) or an original image with a vision "
        "model. Inspect saved output instead of rerunning work."
    ),
    "ask_user": "Ask a necessary question and wait for the user's answer.",
    "run_validation": (
        "Test a read-only snapshot, offline with no host fallback. Use program + argv "
        "(arguments only) OR command for shell syntax. Declare all imported files, tests, "
        "fixtures and config in scoped input_paths. Write only to ZEEK_VALIDATION_SCRATCH. "
        "Reuse valid receipts; changed inputs invalidate them."
    ),
    "run_shell": (
        "Run program + argv (arguments only) OR command for shell syntax. Prefer run_validation "
        "for tests. On Windows write_paths=[] discards effects; listed owned files publish on "
        "success. Scoped commands are foreground, offline, no escalation. TEMP lasts one command. "
        "Omission requests exclusive workspace use. Host access needs "
        "sandbox_permissions=require_escalated with an exact command and reason. "
        "Containers use network_targets and cannot escalate."
    ),
    "get_process": "Read an owned process and its output; optionally wait up to 30 seconds.",
    "stop_process": "Stop an owned process tree and retain its final status and output.",
    "run_browser": (
        "Check the real local entry in a fresh isolated snapshot. Include dependencies in "
        "input_paths. No host or external network. calls=[] inspects; otherwise batch "
        "{tool,arguments,requirement} steps. Use search_tools for exact action parameters. "
        "Use observed targets, browser_select_option labels and accessible names. Resize "
        "before viewport actions; browser_tap is native Chromium touch. Check overflow with "
        "browser_check_viewport. Use native interactions and tagged business assertions, "
        "including after reload for persistence. Screenshots/evaluate alone cannot pass. "
        "Cite matching assertion_references. A promised file:// launch needs entry_mode=file."
    ),
}


def concise_tools(source: "FileToolMiddleware", request: ModelRequest[Any]) -> ModelRequest[Any]:
    config = source.configuration
    policy = config.harness
    if not policy or not policy.compact_sim or config.workflow:
        return request
    tools = list(request.tools)
    lookup = any(isinstance(t, BaseTool) and t.name == "search_tools" for t in tools)
    for index, tool in enumerate(tools):
        if not isinstance(tool, BaseTool) or tool.name in source.mcp_bindings:
            continue
        entry = source.catalog.get(tool.name)
        if entry is None or entry.tool is not tool:
            continue
        # A read scope with one file carries that file's exact path as its example.
        if tool.name == "read_file" and single_admitted_file(config.task_binding):
            continue
        if not lookup and tool.name not in {"read_file", "list_directory", "search_content"}:
            continue
        description = HELP.get(tool.name)
        if description is None:
            continue
        if tool.name in {"read_file", "list_directory", "search_files", "search_content"}:
            if source.files is None:
                continue
            if source.read_view is not None:
                description += " Use snapshot-relative paths without the workspace name."
        tools[index] = tool.model_copy(update={"description": description})
    return request.override(tools=tools)
