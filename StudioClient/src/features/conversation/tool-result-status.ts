import { record, text, type RecordValue } from "../../../packages/client-core/records";

/** Project a recorded process receipt into the status and reason shown to the user. */
export function toolResultPresentation(block: RecordValue) {
  const data = record(block.data);
  const status = text(data.status);
  const presentation = { status, reason: "" };
  const tool = text(block.tool_name);
  const nativeBrowser = tool === "run_browser" && data.native_tool_result === true;
  const succeeded = ["success", "succeeded", "completed"].includes(status);
  if (
    block.type !== "tool_result" ||
    !["run_shell", "run_validation", "run_browser"].includes(tool) ||
    (!succeeded && !(nativeBrowser && ["error", "failed"].includes(status)))
  ) return presentation;

  try {
    const receipt = record(JSON.parse(text(block.text)));
    if (receipt.status !== "exited") return presentation;
    if (typeof receipt.exit_code !== "number" || !Number.isInteger(receipt.exit_code)) {
      if (succeeded) presentation.status = "";
    } else if (receipt.exit_code !== 0) {
      if (succeeded) presentation.status = "failed";
      if (nativeBrowser) presentation.reason = text(receipt.browser_error) || text(record(receipt.browser).error);
    }
  } catch {
    // Plain text and partial receipts do not establish an exit code or browser failure reason.
  }
  return presentation;
}
