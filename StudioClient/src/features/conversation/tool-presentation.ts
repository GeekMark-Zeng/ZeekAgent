import type { ServiceEvent } from "../../bridge/protocol";
import type { IconName } from "../../ui";
import { text, type RecordValue } from "../../state/records";

const tools: Record<string, [string, IconName]> = {
  read_file: ["Read file", "file"],
  write_file: ["Write file", "edit"],
  edit_file: ["Edit file", "edit"],
  delete_file: ["Delete file", "trash"],
  list_directory: ["List directory", "folder"],
  search_files: ["Search files", "search"],
  search_content: ["Search content", "search"],
  run_shell: ["Run shell", "terminal"],
  run_validation: ["Validate fixed snapshot", "terminal"],
  read_artifact: ["Read artifact", "files"],
  use_skill: ["Use skill", "book"],
  delegate_task: ["Delegate task", "users"],
  start_agent_task: ["Start agent task", "users"],
  get_agent_tasks: ["Inspect agent tasks", "users"],
  wait_agent_tasks: ["Wait for agent progress", "clock"],
  reply_agent_task: ["Coordinate agent task", "users"],
  send_agent_task_message: ["Send task message", "chat"],
  cancel_agent_task: ["Cancel agent task", "close"],
  report_agent_blocked: ["Report task blocker", "warning"],
  record_collaboration_route: ["Record collaboration route", "graph"],
  configure_module_pipeline: ["Configure module collaboration", "graph"],
  get_module_pipeline: ["Inspect module progress", "checklist"],
  publish_module_delivery: ["Submit module delivery", "files"],
  accept_module_delivery: ["Accept module delivery", "check"],
  repair_module_deliveries: ["Schedule module repairs", "edit"],
  web_search: ["Web search", "search"],
  web_fetch: ["Read web page", "plug"],
};

export function toolPresentation(name: string): [string, IconName] {
  return tools[name] || [name, "plug"];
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
