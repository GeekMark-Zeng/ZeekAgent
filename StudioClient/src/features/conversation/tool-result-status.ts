import { record, text, type RecordValue } from "../../state/records";

/** Refine display status without changing tool receipts or execution policy. */
export function toolResultStatus(block: RecordValue): string {
  const status = text(record(block.data).status);
  if (
    block.type !== "tool_result" ||
    !["run_shell", "run_validation", "run_browser"].includes(text(block.tool_name)) ||
    !["success", "succeeded", "completed"].includes(status)
  )
    return status;
  try {
    const process = record(JSON.parse(text(block.text)));
    if (process.status === "exited") {
      if (
        typeof process.exit_code !== "number" ||
        !Number.isInteger(process.exit_code)
      )
        return "";
      if (process.exit_code !== 0) return "failed";
    }
  } catch {
    // Plain text and partial previews do not prove a command's exit status.
  }
  return status;
}
