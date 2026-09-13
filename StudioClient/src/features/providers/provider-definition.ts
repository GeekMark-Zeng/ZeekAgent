import { validateBody } from "../../contracts/schema-tools";
import { text, type RecordValue } from "../../state/records";

export const providerProtocols = {
  openai_chat: "OpenAI Chat Completions",
  openai_responses: "OpenAI Responses",
  anthropic_messages: "Anthropic Messages",
  google_genai: "Google Gemini",
  ollama_chat: "Ollama",
};

// The rc.52 worker adapters require an immutable installed environment.
export const sdkIntegrations = new Set([
  "chatdeepseek",
  "chatgroq",
  "chatopenrouter",
  "chatqwen",
  "chatqwq",
  "chatmoonshot",
  "chatgooglegenerativeai",
  "chatollama",
]);

export function providerDefinitionIssues(
  definition: RecordValue,
  allowMissingRuntime = false,
): string[] {
  const issues = validateBody("patchProvider", { definition });
  const integration = text(definition.integration_id);
  const required = {
    google_genai: "chatgooglegenerativeai",
    ollama_chat: "chatollama",
  }[text(definition.protocol)];
  if (required && integration !== required)
    issues.push(
      "This native protocol requires its matching built-in integration.",
    );
  if (
    sdkIntegrations.has(integration) &&
    !text(definition.sdk_runtime_ref) &&
    !allowMissingRuntime
  )
    issues.push(
      "Install or select the SDK runtime before saving this integration.",
    );
  return issues;
}
