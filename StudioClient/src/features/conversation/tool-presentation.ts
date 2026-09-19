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
  read_artifact: ["Read artifact", "files"],
  use_skill: ["Use skill", "book"],
  delegate_task: ["Delegate task", "users"],
  web_search: ["Web search", "search"],
  web_fetch: ["Read web page", "plug"],
};

export function toolPresentation(name: string): [string, IconName] {
  return tools[name] || [name, "plug"];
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
