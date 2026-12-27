export interface BuiltinPreset {
  label: string;
  protocol: string;
  baseUrl?: string;
}

// Connection presets do not select models or grant capabilities.
export const builtinPresets: Record<string, BuiltinPreset> = {
  chatopenai: { label: "OpenAI", protocol: "openai_responses" },
  chatanthropic: { label: "Anthropic", protocol: "anthropic_messages" },
  chatanthropictools: {
    label: "Anthropic Tools (alias)",
    protocol: "anthropic_messages",
  },
  chatdeepseek: {
    label: "DeepSeek",
    protocol: "openai_chat",
    baseUrl: "https://api.deepseek.com",
  },
  chatgooglegenerativeai: { label: "Google Gemini", protocol: "google_genai" },
  chatgroq: { label: "Groq", protocol: "openai_chat" },
  chatopenrouter: { label: "OpenRouter", protocol: "openai_chat" },
  chatqwen: { label: "Qwen", protocol: "openai_chat" },
  chatmoonshot: { label: "Moonshot", protocol: "openai_chat" },
};
