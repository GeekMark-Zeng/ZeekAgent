import { describe, expect, it } from "vitest";
import { modelDefaults } from "../../packages/client-core/providers/model-defaults";
import { discoveredProfile } from "../../packages/client-core/providers/discovered-profile";
import { modelProfileIssues } from "../../packages/client-core/settings/model-rules";
import providers from "../../packages/client-sdk/generated/provider-support.json";
import catalog from "../../packages/client-core/providers/reference/catalog.json";

const openai = { protocol: "openai_responses", base_url: "https://api.openai.com/v1" };
const terra = "gpt-6.1-terra";

describe("model defaults", () => {
  it("preserves explicit provider facts for every integration, including false", () => {
    for (const [integration_id, route] of Object.entries(providers)) {
      const candidate = {
        name: terra,
        context_window_tokens: 16000,
        max_output_tokens: 4096,
        vision: false,
        structured_output: false,
        tool_calling: false,
        reasoning: false,
      };
      const value = modelDefaults({ integration_id, protocol: route.protocols[0] }, candidate);
      expect(discoveredProfile(value), integration_id).toMatchObject({
        ...candidate,
        reasoning_effort_levels: [],
        image_media_types: [],
      });
      expect(value.reasoning_effort_default).toBeUndefined();
    }
  });
  it("fills documented image types and missing reasoning on an older saved discovery", () => {
    const model = modelDefaults(openai, {
      name: terra,
      reasoning: true,
      vision: true,
      image_media_types: null,
      metadata_sources: [{ kind: "sdk", label: "langchain-openai", fields: ["reasoning", "vision"] }],
    });
    expect(discoveredProfile(model)).toMatchObject({
      vision: true,
      image_media_types: ["image/png", "image/jpeg", "image/webp", "image/gif"],
      reasoning_effort: "medium",
      reasoning_effort_levels: ["none", "low", "medium", "high", "xhigh", "max"],
    });
    expect(model.metadata_sources).toContainEqual(expect.objectContaining({ kind: "official" }));
  });
  it("respects endpoint-specific media and effort restrictions", () => {
    const result = discoveredProfile(
      modelDefaults(openai, {
        name: terra,
        image_media_types: ["image/png"],
        reasoning_effort_levels: ["low", "high"],
      }),
    );
    expect(result.image_media_types).toEqual(["image/png"]);
    expect(result.reasoning_effort).toBeUndefined();
  });
  it("preserves independent input limits when only output is absent", () => {
    const result = discoveredProfile(modelDefaults(openai, { name: terra, max_input_tokens: 10000 }));
    expect(result).toMatchObject({
      context_window_tokens: 10000,
      context_window_kind: "input",
      max_output_tokens: 128000,
    });
  });
  it("does not constrain a provider's own default to an offline effort list", () => {
    const result = discoveredProfile(modelDefaults(openai, { name: terra, reasoning_effort_default: "auto" }));
    expect(result.reasoning_effort).toBe("auto");
    expect(result.reasoning_effort_levels).toEqual([]);
  });
  it("keeps the snapshot ID and does not guess unlisted dates", () => {
    expect(discoveredProfile(modelDefaults(openai, { name: "gpt-5.4-mini-2026-03-17" }))).toMatchObject({
      name: "gpt-5.4-mini-2026-03-17",
      context_window_tokens: 400000,
      reasoning_effort: "none",
    });
    expect(modelDefaults(openai, { name: "gpt-5.4-mini-2099-01-01" }).metadata_sources).toEqual([]);
  });
  it.each([
    ["chatgooglegenerativeai", "models/gemini-2.5-pro", 1048576, 65536],
    ["chatdeepseek", "deepseek-v4-pro", 1048576, 393216],
    ["chatanthropic", "claude-opus-5-6", 1000000, 128000],
    ["chatopenrouter", "openai/gpt-5.4", 1050000, 128000],
  ])("uses the correct family and original identifier for %s", (integration_id, name, context, output) => {
    const model = discoveredProfile(modelDefaults({ integration_id }, { name }));
    expect(model).toMatchObject({
      name,
      context_window_tokens: context,
      max_output_tokens: output,
      tool_calling: true,
    });
  });
  it("distinguishes APIs with different tool support", () => {
    expect(modelDefaults({ ...openai, protocol: "openai_chat" }, { name: terra }).tool_calling).toBe(false);
    expect(modelDefaults(openai, { name: terra }).tool_calling).toBe(true);
  });
  it("does not identify a private deployment from an OpenAI-like name", () => {
    const def = { protocol: "openai_chat", base_url: "https://api.openai.com.example.org/v1" };
    expect(modelDefaults(def, { name: terra }).metadata_sources).toEqual([]);
    expect(
      modelDefaults({ ...openai, integration_id: "azurechatopenai" }, { name: terra }).metadata_sources,
    ).toEqual([]);
    expect(modelDefaults(openai, { name: "__proto__" }).metadata_sources).toEqual([]);
  });
  it("keeps the offline table valid for shared capacity and effort constraints", () => {
    for (const [context, output, vision, tools, structured, reasoning, levels] of catalog.profiles) {
      const candidate = {
        name: "offline",
        context_window_tokens: context,
        max_output_tokens: output,
        vision,
        tool_calling: tools,
        structured_output: structured,
        reasoning,
        reasoning_effort_levels: levels,
      };
      expect(modelProfileIssues(discoveredProfile(candidate))).toEqual([]);
    }
  });
});
