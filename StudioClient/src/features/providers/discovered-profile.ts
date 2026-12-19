import { text, type RecordValue } from "../../../packages/client-core/records";
import { emptyModel, type ModelProfile } from "./model-profiles";

export function discoveredProfile(candidate: RecordValue): ModelProfile {
  const value = { ...emptyModel(), name: text(candidate.name) };
  for (const key of [
    "vision",
    "tool_calling",
    "structured_output",
    "reasoning",
  ] as const)
    if (typeof candidate[key] === "boolean") value[key] = candidate[key];
  if (
    typeof candidate.context_window_tokens === "number" &&
    candidate.context_window_tokens > 0
  ) {
    value.context_window_tokens = candidate.context_window_tokens;
    value.context_window_kind =
      candidate.context_window_kind === "input" ? "input" : "shared";
  } else if (
    typeof candidate.max_input_tokens === "number" &&
    candidate.max_input_tokens > 0
  ) {
    value.context_window_tokens = candidate.max_input_tokens;
    value.context_window_kind = "input";
  }
  if (
    typeof candidate.max_output_tokens === "number" &&
    candidate.max_output_tokens > 0
  )
    value.max_output_tokens = candidate.max_output_tokens;
  if (Array.isArray(candidate.image_media_types))
    value.image_media_types = candidate.image_media_types.filter(
      (item): item is string => typeof item === "string",
    );
  if (value.reasoning) {
    if (Array.isArray(candidate.reasoning_effort_levels))
      value.reasoning_effort_levels = candidate.reasoning_effort_levels.filter(
        (item): item is string => typeof item === "string",
      );
    if (
      typeof candidate.reasoning_effort_default === "string" &&
      (!value.reasoning_effort_levels.length ||
        value.reasoning_effort_levels.includes(
          candidate.reasoning_effort_default,
        ))
    )
      value.reasoning_effort = candidate.reasoning_effort_default;
  }
  return value;
}
