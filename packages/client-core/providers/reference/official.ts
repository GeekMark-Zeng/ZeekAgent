import type { RecordValue } from "../../records";

// Only documented snapshot IDs are aliases. Arbitrary date suffixes, provider
// prefixes and deployment names are not evidence of model identity.
export const openaiSnapshots: Record<string, string> = {
  "gpt-4.1-2025-04-14": "gpt-4.1",
  "gpt-4.1-mini-2025-04-14": "gpt-4.1-mini",
  "gpt-4o-mini-2024-07-18": "gpt-4o-mini",
  "gpt-5.1-2025-11-13": "gpt-5.1",
  "gpt-5.2-2025-12-11": "gpt-5.2",
  "gpt-5.2-pro-2025-12-11": "gpt-5.2-pro",
  "gpt-5.4-2026-03-05": "gpt-5.4",
  "gpt-5.4-mini-2026-03-17": "gpt-5.4-mini",
  "gpt-5.4-nano-2026-03-17": "gpt-5.4-nano",
  "gpt-5.4-pro-2026-03-05": "gpt-5.4-pro",
  "gpt-5.5-2026-04-23": "gpt-5.5",
  "gpt-5.5-pro-2026-04-23": "gpt-5.5-pro",
};

const vision = ["image/png", "image/jpeg", "image/webp", "image/gif"];
const fixed = ["low", "medium", "high", "xhigh", "max"];
const flexible = ["none", ...fixed];
const earlier = flexible.slice(0, -1);
const pro = ["medium", "high", "xhigh"];

// https://developers.openai.com/api/docs/models and /api/docs/guides/reasoning
// Never send an invented effort if an endpoint leaves its default unspecified.
const gpt = new Map<string, RecordValue>();
function register(
  names: string[],
  context: number,
  levels?: string[],
  effort?: string,
  structured = true,
  output = 128000,
) {
  for (const name of names)
    gpt.set(name, {
      context_window_tokens: context,
      context_window_kind: "shared",
      max_output_tokens: output,
      vision: true,
      tool_calling: true,
      structured_output: structured,
      reasoning: !!levels,
      ...(levels && { reasoning_effort_levels: levels, reasoning_effort_default: effort }),
    });
}
register(["gpt-6.3-astra", "gpt-6.1-sol"], 1050000, fixed, "medium");
register(["gpt-6.2-astra", "gpt-6.2-sol", "gpt-6-astra"], 1050000, fixed);
register(
  ["gpt-6.1-terra", "gpt-6-luna", "gpt-6-sol", "gpt-5.6", "gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna"],
  1050000,
  flexible,
  "medium",
);
register(["gpt-5.5"], 1050000, earlier, "medium");
register(["gpt-5.5-pro"], 1050000, pro, "high");
register(["gpt-5.4"], 1050000, earlier, "none");
register(["gpt-5.4-pro"], 1050000, pro, "medium", false);
register(["gpt-5.4-mini", "gpt-5.4-nano", "gpt-5.2"], 400000, earlier, "none");
register(["gpt-5.2-pro"], 400000, pro, undefined, false);
register(["gpt-5.1"], 400000, earlier.slice(0, -1), "none");
register(["gpt-4.1", "gpt-4.1-mini"], 1047576, undefined, undefined, true, 32768);
register(["gpt-4o-mini"], 128000, undefined, undefined, true, 16384);

export function official(vendor: string, id: string, protocol: string): RecordValue {
  if (vendor === "openai") {
    const fields = { ...gpt.get(id) };
    if (
      protocol === "openai_chat" &&
      ["gpt-6-astra", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-luna", "gpt-6-sol"].includes(id)
    )
      fields.tool_calling = false;
    return fields;
  }
  // https://platform.claude.com/docs/en/about-claude/models/overview
  if (
    vendor === "anthropic" &&
    [
      "claude-fable-5-2",
      "claude-opus-5-6",
      "claude-sonnet-5-6",
      "claude-haiku-5-5",
      "claude-opus-5-5",
    ].includes(id)
  ) {
    return {
      reasoning: true,
      reasoning_effort_default: id === "claude-fable-5-2" ? "high" : "medium",
      vision: true,
      context_window_tokens: 1000000,
      max_output_tokens: 128000,
    };
  }
  // https://api-docs.deepseek.com/quick_start/pricing and /guides/thinking_mode
  if (vendor === "deepseek" && ["deepseek-flash", "deepseek-v4-pro"].includes(id)) {
    return {
      context_window_tokens: 1048576,
      max_output_tokens: 393216,
      tool_calling: true,
      reasoning: true,
      reasoning_effort_default: "high",
      reasoning_effort_levels: ["low", "high", "max"],
      vision: id === "deepseek-flash",
    };
  }
  if (
    vendor === "anthropic" &&
    [
      "claude-opus-4-6",
      "claude-sonnet-4-6",
      "claude-opus-4-7",
      "claude-opus-4-8",
      "claude-opus-5",
      "claude-sonnet-5",
      "claude-sonnet-5-5",
    ].includes(id)
  )
    return { reasoning_effort_default: "high" };
  if (vendor === "xai" && /^(?:grok-4\.[567](?:-latest)?|grok-build-latest)$/.test(id))
    return {
      context_window_tokens: 500000,
      vision: true,
      reasoning: true,
      structured_output: true,
      tool_calling: true,
      reasoning_effort_levels: ["low", "medium", "high", "xhigh"],
      reasoning_effort_default: "high",
    };
  // Gemini's inputTokenLimit is independent of outputTokenLimit.
  if (vendor === "google" && ["gemini-2.5-flash", "gemini-2.5-pro"].includes(id)) {
    return {
      context_window_tokens: 1048576,
      context_window_kind: "input",
      max_output_tokens: 65536,
      vision: true,
      tool_calling: true,
      structured_output: true,
      reasoning: true,
    };
  }
  return {};
}

export function imageFormats(vendor: string) {
  if (vendor === "openai" || vendor === "anthropic") return vision;
  if (vendor === "google") return vision.slice(0, 3);
}
