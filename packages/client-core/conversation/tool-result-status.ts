import { record, text, type RecordValue } from "../records";

/** Project a recorded process receipt into the status and reason shown to the user. */
export function toolResultPresentation(block: RecordValue) {
  const data = record(block.data);
  // Early native receipts stored the outcome as a flag. Never infer a
  // verdict from missing metadata or a model's tool call arguments.
  const recorded = block.type === "tool_result" && typeof data.failed === "boolean" && !!text(data.tool);
  const status = text(data.status) || (recorded ? (data.failed ? "error" : "success") : "");
  const presentation = { status, reason: "" };
  const tool = recorded ? text(data.tool) : text(block.tool_name);
  const nativeBrowser = tool === "run_browser" && data.native_tool_result === true;
  const succeeded = ["success", "succeeded", "completed"].includes(status);
  if (
    block.type !== "tool_result" ||
    !["run_shell", "run_validation", "run_browser"].includes(tool) ||
    (!succeeded && !(nativeBrowser && ["error", "failed"].includes(status)))
  ) return presentation;

  try {
    const receipt = record(JSON.parse(text(block.text)));
    const nativeExit = recorded && receipt.termination === "completed" && !!text(data.operation_id)
      && receipt.operation_id === data.operation_id;
    if (recorded ? !nativeExit : receipt.status !== "exited") return presentation;
    if (typeof receipt.exit_code !== "number" || !Number.isInteger(receipt.exit_code)) {
      if (succeeded) presentation.status = "";
    } else if (receipt.exit_code !== 0) {
      if (succeeded) presentation.status = "failed";
      if (nativeBrowser) {
        presentation.reason = nativeExit ? text(record(receipt.report).error)
          : text(receipt.browser_error) || text(record(receipt.browser).error);
      }
    }
  } catch {
    // Plain text and partial receipts do not establish an exit code or browser failure reason.
  }
  return presentation;
}
