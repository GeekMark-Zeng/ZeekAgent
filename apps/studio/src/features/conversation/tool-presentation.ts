import type { ServiceEvent } from "../../../../../packages/client-sdk/protocol";
import type { IconName } from "../../../../../packages/design-system/ui";
import { record, records, text, type RecordValue } from "../../../../../packages/client-core/records";

const tools: Record<string, [string, IconName]> = {
  model_request: ["Model request", "cpu"],
  run: ["Run command", "terminal"],
  run_command: ["Run command", "terminal"],
  read: ["Read", "file"],
  edit: ["Edit file", "edit"],
  write: ["Write file", "edit"],
  search_tools: ["Search tools", "search"],
  manage_context: ["Manage context", "files"],
  delete_directory: ["Delete directory", "trash"],
  get_process: ["Process details", "terminal"],
  stop_process: ["Stop process", "close"],
  report_to_coordinator: ["Report to coordinator", "chat"],
  read_handoff: ["Read handoff", "file"],
  list_handoffs: ["List handoffs", "files"],
  remember_memory: ["Save memory", "book"],
  report_missing_evidence: ["Report missing evidence", "warning"],
  git_status: ["Check Git status", "graph"],
  git_diff: ["View Git diff", "files"],
  git_log: ["View Git history", "history"],
  git_commit: ["Propose Git commit", "graph"],
  git_pull: ["Propose Git pull", "graph"],
  git_push: ["Propose Git push", "graph"],
  ask_user: ["Ask a question", "chat"],
  read_file: ["Read file", "file"],
  write_file: ["Write file", "edit"],
  edit_file: ["Edit file", "edit"],
  delete_file: ["Delete file", "trash"],
  list_directory: ["List directory", "folder"],
  search_files: ["Search files", "search"],
  search_content: ["Search content", "search"],
  run_shell: ["Run shell", "terminal"],
  run_validation: ["Validate fixed snapshot", "terminal"],
  run_browser: ["Verify in browser", "layout"],
  submit_verification: ["Submit verification evidence", "checklist"],
  read_artifact: ["Read artifact", "files"],
  use_skill: ["Use skill", "book"],
  start_agent_task: ["Start agent task", "users"],
  get_agent_tasks: ["Inspect agent tasks", "users"],
  wait_agent_tasks: ["Wait for agent progress", "clock"],
  reply_agent_task: ["Coordinate agent task", "users"],
  send_agent_task_message: ["Send task message", "chat"],
  cancel_agent_task: ["Cancel agent task", "close"],
  report_agent_blocked: ["Report task blocker", "warning"],
  configure_module_pipeline: ["Configure module collaboration", "graph"],
  get_module_pipeline: ["Inspect module progress", "checklist"],
  publish_module_delivery: ["Submit module delivery", "files"],
  accept_module_delivery: ["Accept module delivery", "check"],
  repair_module_deliveries: ["Schedule module repairs", "edit"],
  web_search: ["Web search", "search"],
  web_fetch: ["Read web page", "plug"],
};

export function toolPresentation(name: string, block?: RecordValue): [string, IconName] {
  if (name === "read" && block?.type === "tool_call") {
    // Native calls store arguments as JSON text. Never parse a result or an unbounded payload for a label.
    let args = record(block.data);
    if (block.data == null && typeof block.text === "string" && block.text.length <= 8192) {
      try {
        args = record(JSON.parse(block.text));
      } catch {
        // A streaming call may not yet contain a complete object.
      }
    }
    if (text(args.directory)) return tools.list_directory;
    if (text(args.artifact_id)) return tools.read_artifact;
    if (text(args.path)) return tools.read_file;
  }
  return Object.hasOwn(tools, name) ? tools[name] : [name, "plug"];
}

export function commandPresentation(
  args: RecordValue,
  resolvedArgv?: unknown,
): { code: string; preview: string; language: string } | undefined {
  const command = text(args.command);
  if (command)
    return {
      code: command,
      preview: command,
      language: text(args.shell, "shell"),
    };
  const program = text(args.program);
  if (!program) return undefined;
  const resolved =
    Array.isArray(resolvedArgv) &&
    resolvedArgv.length > 0 &&
    resolvedArgv.every((value) => typeof value === "string")
      ? resolvedArgv
      : undefined;
  const invocation = {
    program: resolved?.[0] ?? program,
    argv: resolved?.slice(1) ?? args.argv ?? [],
  };
  return {
    code: JSON.stringify(invocation, null, 2),
    preview: JSON.stringify(invocation),
    language: "json",
  };
}

export function currentTools(
  run: RecordValue,
  tools: ServiceEvent[],
  streamState?: string,
) {
  if (
    run.status !== "running" ||
    [
      "disconnected",
      "failed",
      "reconnecting",
      "recovering",
      "reset_required",
    ].includes(streamState || "")
  )
    return [];
  return tools.filter(
    (event) =>
      event.run_id === run.id &&
      event.generation === run.generation &&
      event.payload.status === "running",
  );
}

export function messageToolIsRunning(
  message: RecordValue,
  block: RecordValue,
  tools: ServiceEvent[],
) {
  return (
    !!text(block.tool_call_id) &&
    tools.some(
      (event) =>
        event.invocation_id === message.invocation_id &&
        event.payload.tool_call_id === block.tool_call_id,
    )
  );
}

export function messageActivityPending(
  message: RecordValue,
  run: RecordValue = {},
  invocation: RecordValue = {},
  streamState?: string,
  activeTools: ServiceEvent[] = [],
) {
  if (
    ["failed", "superseded"].includes(text(message.status)) ||
    [
      "failed",
      "disconnected",
      "recovering",
      "reconnecting",
      "reset_required",
    ].includes(streamState || "")
  )
    return false;
  if (
    invocation.status &&
    ![
      "queued",
      "running",
      "cancelling",
      "waiting_approval",
      "waiting_input",
    ].includes(text(invocation.status))
  )
    return false;
  if (
    run.status &&
    ![
      "queued",
      "running",
      "cancelling",
      "waiting_approval",
      "waiting_input",
    ].includes(text(run.status))
  )
    return false;
  if (message.status === "streaming") return true;
  return (
    (!!invocation.status && invocation.id === message.invocation_id) ||
    (!!run.id &&
      (invocation.run_id === run.id ||
        (!!run.turn_id && message.turn_id === run.turn_id))) ||
    records(message.content_blocks).some(
      (block) =>
        block.type === "tool_call" &&
        messageToolIsRunning(message, block, activeTools),
    )
  );
}
