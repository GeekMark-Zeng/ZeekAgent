import { record } from "../../packages/client-core/records";

export const effortPattern = "^[a-z][a-z0-9_-]{0,31}$";
const validEffort = (value: unknown) =>
  typeof value === "string" && new RegExp(effortPattern).test(value);
const positive = (value: unknown) =>
  typeof value === "number" && Number.isSafeInteger(value) && value > 0;

// Semantic constraints enforced by CoreService in addition to its JSON schema.
export function modelProfileIssues(value: unknown): string[] {
  const model = record(value);
  const issues: string[] = [];
  if (
    !positive(model.context_window_tokens) ||
    !positive(model.max_output_tokens)
  )
    issues.push(
      "Context and output token limits must be positive whole numbers.",
    );
  if (
    positive(model.context_window_tokens) &&
    positive(model.max_output_tokens) &&
    model.context_window_kind !== "input" &&
    Number(model.context_window_tokens) <= Number(model.max_output_tokens)
  )
    issues.push(
      "The context window must be larger than the output token limit.",
    );
  const levels = Array.isArray(model.reasoning_effort_levels)
    ? model.reasoning_effort_levels
    : [];
  const effort = model.reasoning_effort;
  if ((effort != null || levels.length > 0) && model.reasoning !== true)
    issues.push("Enable reasoning before configuring effort levels.");
  if (
    levels.some((level) => !validEffort(level)) ||
    (effort != null && !validEffort(effort))
  )
    issues.push(
      "Effort levels must start with a lowercase letter and contain up to 32 lowercase letters, digits, underscores or hyphens.",
    );
  if (new Set(levels).size !== levels.length)
    issues.push("Reasoning effort levels must be unique.");
  if (effort != null && levels.length && !levels.includes(effort))
    issues.push(
      "Choose an effort from the declared levels, or use the provider default.",
    );
  return issues;
}
