import { record, records, text, type RecordValue } from "../../../packages/client-core/records";

export function contextDiagnostic(context: RecordValue, code: string) {
  return records(context.diagnostics).find((item) => item.code === code);
}

export function contextTools(context: RecordValue): string[] | undefined {
  const details = record(
    contextDiagnostic(context, "context_token_estimate")?.details,
  );
  if (
    details.tools_parameter_present !== true &&
    !(Array.isArray(details.tool_names) && details.tool_names.length > 0)
  )
    return undefined;
  return Array.isArray(details.tool_names)
    ? details.tool_names.filter(
        (value): value is string => typeof value === "string",
      )
    : undefined;
}

export function contextPurpose(context: RecordValue): string {
  if (contextDiagnostic(context, "summary_input_projection"))
    return "History summary";
  if (contextDiagnostic(context, "intent_text_projection"))
    return "Task intent";
  return "Model input";
}

export function contextStatus(context: RecordValue): string {
  const completion = record(
    contextDiagnostic(context, "model_output_completion")?.details,
  );
  if (
    completion.incomplete_reason === "max_output_tokens" ||
    [completion.finish_reason, completion.stop_reason].some((value) =>
      ["length", "max_tokens"].includes(text(value)),
    )
  )
    return "Output limit reached";
  if (contextDiagnostic(context, "context_compression_deferred"))
    return "Compression deferred";
  if (contextDiagnostic(context, "summary_format_retry")) return "Format retry";
  return "";
}

export function contextPreview(
  context: RecordValue,
  translate: (value: string) => string,
): string {
  const parts = [translate(contextPurpose(context))];
  if (Array.isArray(context.message_ids))
    parts.push(`${context.message_ids.length} ${translate("messages")}`);
  if (typeof context.estimated_input_tokens === "number")
    parts.push(
      `≈${context.estimated_input_tokens.toLocaleString("en-US")} ${translate("input tokens")}`,
    );
  const tools = contextTools(context);
  if (tools) parts.push(`${tools.length} ${translate("tools")}`);
  const skills = Array.isArray(context.skill_names)
    ? context.skill_names.filter((value) => typeof value === "string")
    : [];
  if (skills.length) parts.push(`${translate("Skills")}: ${skills.join(", ")}`);
  return parts.join(" · ");
}
