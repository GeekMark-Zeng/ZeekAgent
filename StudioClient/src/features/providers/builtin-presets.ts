import type { RecordValue } from "../../state/records";

export interface BuiltinPreset {
  label: string;
  protocol: string;
  baseUrl?: string;
  source: string;
  models: RecordValue[];
}
const model = (
  name: string,
  window: number,
  vision: boolean,
  structured: boolean,
  reasoning = false,
  output = 8192,
): RecordValue => ({
  name,
  context_window_tokens: window,
  max_output_tokens: output,
  vision,
  tool_calling: true,
  structured_output: structured,
  reasoning,
  capability_source: "declared",
});
// Reviewed client defaults, not discovery results or proof of account access.
// Capacity and capability sources are recorded in Docs/guides/providers-and-models.md.
export const builtinPresets: Record<string, BuiltinPreset> = {
  chatopenai: {
    label: "OpenAI",
    protocol: "openai_responses",
    source: "https://developers.openai.com/api/docs/models/gpt-4.1-mini",
    models: [model("gpt-4.1-mini", 1047576, true, true)],
  },
  chatanthropic: {
    label: "Anthropic",
    protocol: "anthropic_messages",
    source: "https://platform.claude.com/docs/en/models/overview",
    models: [model("claude-sonnet-5", 1000000, true, false, true)],
  },
  chatdeepseek: {
    label: "DeepSeek",
    protocol: "openai_chat",
    baseUrl: "https://api.deepseek.com",
    source: "https://api-docs.deepseek.com/quick_start/pricing/",
    models: [
      {
        ...model("deepseek-flash", 1048576, false, false, true, 393216),
        reasoning_effort_levels: ["low", "high", "max"],
      },
      {
        ...model("deepseek-v4-pro", 1048576, false, false, true, 393216),
        reasoning_effort_levels: ["low", "high", "max"],
      },
    ],
  },
  chatgooglegenerativeai: {
    label: "Google Gemini",
    protocol: "google_genai",
    source: "https://ai.google.dev/gemini-api/docs/models/gemini-2.5-flash",
    models: [model("gemini-2.5-flash", 1048576, true, true, true, 16384)],
  },
  chatgroq: {
    label: "Groq",
    protocol: "openai_chat",
    source: "https://console.groq.com/docs/model/llama-3.3-70b-versatile",
    models: [model("llama-3.3-70b-versatile", 131072, false, false)],
  },
  chatopenrouter: {
    label: "OpenRouter",
    protocol: "openai_chat",
    source: "https://openrouter.ai/openai/gpt-4.1-mini",
    models: [model("openai/gpt-4.1-mini", 1047576, true, true)],
  },
  chatqwen: {
    label: "Qwen",
    protocol: "openai_chat",
    source: "https://www.alibabacloud.com/help/en/model-studio/qwen3-8-flash",
    models: [model("qwen3.8-flash", 1000000, true, true, true, 16384)],
  },
  chatmoonshot: {
    label: "Moonshot",
    protocol: "openai_chat",
    source: "https://github.com/MoonshotAI/Kimi-K2.5",
    models: [model("kimi-k2.5", 262144, true, false, true)],
  },
};
builtinPresets.chatanthropictools = {
  ...builtinPresets.chatanthropic,
  label: "Anthropic Tools (alias)",
};
